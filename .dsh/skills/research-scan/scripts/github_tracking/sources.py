"""Official GitHub REST discovery with bounded quota handling and optional enrichment."""
from __future__ import annotations

import json
import time
import zlib
from http.client import IncompleteRead
from dataclasses import dataclass, field
from datetime import datetime
from urllib.parse import urlencode
from zoneinfo import ZoneInfo

from _shared.http import HTTP, SourceError, pace_request
from .domain import Repository, readme_text

API = 'https://api.github.com'


@dataclass
class Page:
    records: list[Repository]
    next_cursor: int | None = None
    split: bool = False
    issue: str | None = None
    upstream_total: int | None = None
    notes: list[str] = field(default_factory=list)
    incomplete_results: bool = False
    capped: bool = False
    enrichment: dict = field(default_factory=lambda: {'success': 0, 'failed': 0, 'skipped': 0})


class GitHubSources:
    def __init__(self, token=None, *, http=None, clock=time.monotonic, wall_clock=time.time, sleep=time.sleep):
        if token and (not isinstance(token, str) or any(c.isspace() for c in token)):
            raise ValueError('GITHUB_TOKEN 格式不正确')
        self.http = http or HTTP()
        self.headers = {'Accept': 'application/vnd.github+json', 'X-GitHub-Api-Version': '2022-11-28'}
        if token:
            self.headers['Authorization'] = 'Bearer ' + token
        self.authenticated = bool(token)
        self.clock, self.wall_clock, self.sleep = clock, wall_clock, sleep
        self.last_search = None
        self.core_budget = None
        self.budget_notes = []

    def _request(self, path, *, search=False, core=False, probe=False, **options):
        headers = {**self.headers, **options.pop('headers', {})}
        for attempt in range(2):
            if search:
                interval = 2 if self.authenticated else 6
                if self.last_search is not None:
                    pace_request(self.http, interval - (self.clock() - self.last_search), self.sleep)
                self.last_search = self.clock()
            if core:
                if self.core_budget <= 0:
                    raise SourceError('core 配额预算已用尽，跳过剩余富化', capacity=True)
                self.core_budget -= 1
            try:
                return self.http.request(API + path, headers=headers, retries=0, **options)
            except (IncompleteRead, EOFError, zlib.error):
                raise SourceError('api.github.com 响应传输中断，请重试', temporary=True) from None
            except SourceError as error:
                if probe or error.status not in (403, 429):
                    raise
                delay = None
                try:
                    if error.retry_after is not None:
                        delay = float(error.retry_after)
                    elif str(error.rate_limit_remaining) == '0' and error.rate_limit_reset is not None:
                        delay = max(0, float(error.rate_limit_reset) - self.wall_clock())
                except (TypeError, ValueError, OverflowError):
                    delay = None
                if delay is None:
                    raise SourceError(f'api.github.com HTTP {error.status}，请求被拒绝，请检查凭据或访问权限',
                                      status=error.status) from None
                if attempt == 0 and 0 <= delay <= 60:
                    if delay:
                        self.sleep(delay)
                    continue
                raise SourceError(f'api.github.com HTTP {error.status} 配额已尽，稍后重试或配置 GITHUB_TOKEN',
                                  status=error.status, capacity=True, rate_limit_reset=error.rate_limit_reset,
                                  retry_after=error.retry_after, rate_limit_remaining=error.rate_limit_remaining) from None

    def _json(self, path, **options):
        try:
            return json.loads(self._request(path, **options))
        except (ValueError, UnicodeError):
            raise SourceError('api.github.com 返回了无效 JSON') from None

    def _budget(self):
        if self.core_budget is not None:
            return
        self.core_budget = 0
        try:
            value = self._json('/rate_limit')
            remaining = value['resources']['core']['remaining']
            if type(remaining) is not int or remaining < 0:
                raise ValueError
            if self.authenticated:
                self.core_budget = max(0, remaining - 5)
        except (SourceError, KeyError, TypeError, ValueError):
            self.budget_notes.append('无法确认 core 配额，跳过 README/release 富化')
        if not self.authenticated:
            self.budget_notes.append('未配置 GITHUB_TOKEN，降级为元数据榜单；README/release 富化已跳过')
        elif self.core_budget < 2:
            self.budget_notes.append('core 配额不足（预留 5 次），README/release 富化已跳过')

    def _enrich(self, repo, scope, notes, stats):
        node = repo.data
        for kind, enabled in (('readme', scope.get('include_readme', True)),
                              ('releases', scope.get('include_releases', True))):
            if not enabled:
                continue
            if self.core_budget <= 0:
                stats['skipped'] += 1
                notes.append(f"{node['full_name']} {kind}: core 配额预算已用尽，跳过富化")
                continue
            path = '/repos/' + node['full_name'] + '/' + kind
            try:
                if kind == 'readme':
                    body = self._request(path, core=True, headers={'Accept': 'application/vnd.github.raw+json'})
                    if not body or len(body) > 1024 * 1024:
                        raise SourceError('README 为空或超过 1 MB')
                    try:
                        excerpt, truncated = readme_text(body)
                    except UnicodeError:
                        raise SourceError('README 不是 UTF-8 文本') from None
                    if not excerpt:
                        raise SourceError('README 无可用文本')
                    node.update(content_excerpt=excerpt, readme_available=True, readme_truncated=truncated)
                    node['field_sources']['content_excerpt'] = {'source': 'github_readme', 'url': API + path}
                else:
                    releases = self._json(path, core=True, params={'per_page': 5})
                    if not isinstance(releases, list) or any(not isinstance(r, dict) for r in releases):
                        raise SourceError('release 响应须为 JSON 数组')
                    if any(type(r.get('draft')) is not bool for r in releases):
                        raise SourceError('release draft 元数据无效')
                    release = next((r for r in releases if r['draft'] is False), None)
                    if release:
                        if (not isinstance(release.get('tag_name'), str) or
                                type(release.get('prerelease')) is not bool or
                                release.get('body') is not None and not isinstance(release['body'], str)):
                            raise SourceError('release 元数据不完整')
                        try:
                            stamp = datetime.fromisoformat(release['published_at'].replace('Z', '+00:00'))
                            if stamp.tzinfo is None:
                                raise ValueError
                        except (KeyError, TypeError, ValueError, AttributeError):
                            raise SourceError('release published_at 日期无效') from None
                        node['latest_release'] = {
                            'tag': release['tag_name'], 'published_at': release.get('published_at'),
                            'prerelease': release['prerelease'],
                            'body_excerpt': (release.get('body') or '')[:4000],
                        }
                stats['success'] += 1
            except SourceError as error:
                stats['failed'] += 1
                notes.append(f"{node['full_name']} {kind}: {error}")
                if error.capacity:
                    self.core_budget = 0

    def fetch(self, job):
        probe = job.get('probe', False)
        if not probe:
            self._budget()
        scope = job['scope']
        cursor = job.get('cursor') or 1
        params = {'q': job['query'], 'sort': scope.get('sort', 'stars'), 'order': 'desc',
                  'per_page': 1 if probe else 100, 'page': cursor}
        value = self._json('/search/repositories', search=True, params=params, probe=probe)
        if (not isinstance(value, dict) or not isinstance(value.get('items'), list) or
                any(not isinstance(item, dict) for item in value['items']) or
                type(value.get('total_count')) is not int or value['total_count'] < 0 or
                type(value.get('incomplete_results')) is not bool):
            raise SourceError('api.github.com 搜索响应须含有效 items/total_count/incomplete_results')
        items, total = value['items'], value['total_count']
        if any(item.get('private') is True or item.get('visibility', 'public') != 'public' for item in items):
            raise SourceError('api.github.com 搜索包含非公开仓库，拒绝保存该页')
        offset = (cursor - 1) * params['per_page']
        if not items and offset < total and not value['incomplete_results']:
            raise SourceError('api.github.com 在结果结束前返回了空页')
        if probe:
            return Page([], upstream_total=total, incomplete_results=value['incomplete_results'])
        cap = min(scope.get('max_results', 100), 1000)
        items = items[:max(0, cap - offset)]
        more = len(items) == 100 and offset + len(items) < min(total, cap)
        notes = list(self.budget_notes)
        capped = total > cap
        if capped:
            notes.append(f'搜索共 {total} 条，本次仅覆盖前 {cap} 条（单查询 API 上限 1000）')
        incomplete = value['incomplete_results']
        issue = 'incomplete_results: GitHub 搜索索引未完成，结果仅部分覆盖' if incomplete else None
        if not more and offset + len(items) < min(total, cap):
            issue = issue or 'GitHub 返回异常短页，搜索结果仅部分覆盖'
        snapshot_at = datetime.now(ZoneInfo(scope['timezone'])).isoformat(timespec='seconds')
        url = API + '/search/repositories?' + urlencode(params)
        records = [Repository.from_search(raw, job, url, snapshot_at) for raw in items]
        stats = {'success': 0, 'failed': 0, 'skipped': 0}
        requested = min(scope.get('enrich_top', 15), len(records)) if cursor == 1 else 0
        budget = min(requested, self.core_budget // 2) if self.authenticated else 0
        if budget < requested and self.authenticated:
            notes.append(f'core 配额预算：请求富化 {requested}，可富化 {budget}')
        eligible = {id(repo) for repo in sorted(records, key=lambda r: r.data.get('stars') or 0, reverse=True)[:budget]}
        for repo in records:
            operations = int(scope.get('include_readme', True)) + int(scope.get('include_releases', True))
            if id(repo) not in eligible or not repo.data['full_name'] or not repo.data['url'] or self.core_budget < 2:
                stats['skipped'] += operations
                continue
            self._enrich(repo, scope, notes, stats)
        return Page(records, cursor + 1 if more else None, issue=issue, upstream_total=total,
                    notes=notes, incomplete_results=incomplete, capped=capped, enrichment=stats)
