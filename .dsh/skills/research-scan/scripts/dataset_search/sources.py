"""Official public metadata APIs. Dataset files and competitions are never fetched."""
from __future__ import annotations

import json
import time
import zlib
from dataclasses import dataclass, field
from http.client import IncompleteRead
from urllib.parse import quote, urlencode, urlparse

from _shared.http import HTTP, SourceError, pace_request
from .domain import normalize_record, task_record, html_text, merge_nodes, access_blocked

BASES = {'huggingface': 'https://huggingface.co', 'kaggle': 'https://www.kaggle.com', 'openml': 'https://www.openml.org'}


@dataclass
class Page:
    records: list
    next_cursor: int | None = None
    split: bool = False
    issue: str | None = None
    notes: list[str] = field(default_factory=list)
    capped: bool = False
    upstream_total: int | None = None


class DatasetSources:
    def __init__(self, token=None, *, http=None, clock=time.monotonic, sleep=time.sleep):
        if token and (not isinstance(token, str) or any(c.isspace() for c in token)):
            raise ValueError('HF_TOKEN 格式不正确')
        self.http = http or HTTP()
        self.hf_headers = {'Authorization': 'Bearer ' + token} if token else {}
        self.clock, self.sleep = clock, sleep
        self.last_request = {}

    def _request(self, source, path, *, probe=False, **options):
        headers = {'Accept': 'application/json', **(self.hf_headers if source == 'huggingface' else {})}
        headers.update(options.pop('headers', {}))
        for attempt in range(2):
            previous = self.last_request.get(source)
            if previous is not None:
                pace_request(self.http, 1 - (self.clock() - previous), self.sleep)
            self.last_request[source] = self.clock()
            try:
                body = self.http.request(BASES[source] + path, headers=headers, retries=0, **options)
                if len(body) > 8 * 1024 * 1024:
                    raise SourceError(f'{urlparse(BASES[source]).hostname} 响应超过 8 MB')
                return body
            except (IncompleteRead, EOFError, zlib.error):
                raise SourceError(f'{urlparse(BASES[source]).hostname} 响应传输中断', temporary=True) from None
            except SourceError as error:
                if probe:
                    raise
                if source == 'kaggle' and error.status in (401, 403):
                    raise SourceError(f'www.kaggle.com HTTP {error.status}；仅支持公开 Kaggle 数据，该来源暂不可用', status=error.status) from None
                if error.status not in (429, 503):
                    raise
                try:
                    delay = float(error.retry_after) if error.retry_after is not None else 2
                except (TypeError, ValueError, OverflowError):
                    delay = 61
                if attempt == 0 and 0 <= delay <= 60:
                    self.sleep(delay)
                    continue
                raise SourceError(f'{urlparse(BASES[source]).hostname} HTTP {error.status} 配额/服务暂不可用；搜索可稍后 resume，富化缺口请在新 run 重试', status=error.status, capacity=True) from None

    def _json(self, source, path, **options):
        try:
            value = json.loads(self._request(source, path, **options))
        except (ValueError, UnicodeError):
            raise SourceError(f'{urlparse(BASES[source]).hostname} 返回无效 JSON，不能作为空结果') from None
        if isinstance(value, dict) and 'error' in value:
            raise SourceError(f'{urlparse(BASES[source]).hostname} 返回 API error 对象')
        return value

    @staticmethod
    def _rows(value, source, *keys):
        for key in keys:
            if not isinstance(value, dict) or key not in value:
                raise SourceError(f'{source} 响应缺少结果数组')
            value = value[key]
        if not isinstance(value, list) or any(not isinstance(row, dict) for row in value):
            raise SourceError(f'{source} 返回无效结果数组')
        return value

    def fetch(self, job):
        source, scope, term = job['source'], job['scope'], job['term']
        probe = job.get('probe', False)
        cap = scope.get('max_results_per_source', 30)
        notes, next_cursor, capped = [], None, False
        if source == 'huggingface':
            path = '/api/datasets'
            params = {'search': term, 'limit': 1 if probe else min(100, cap * 2),
                      'full': 'true', 'direction': -1}
            sort = {'popular': 'downloads', 'updated': 'lastModified'}.get(scope.get('sort'))
            if sort:
                params['sort'] = sort
            rows = self._rows(self._json(source, path, params=params, probe=probe), source)
            capped = len(rows) >= params['limit']
            if capped:
                notes.append('Hugging Face 单次 limit 可能截断；P1 不做 cursor 分页')
        elif source == 'kaggle':
            path = '/api/v1/datasets/list'
            page = job.get('cursor') or 1
            params = {'search': term, 'page': page, 'sortBy': {'relevance': 'relevance', 'popular': 'hottest', 'updated': 'updated'}[scope.get('sort', 'relevance')]}
            rows = self._rows(self._json(source, path, params=params, probe=probe), source)
            fetched = (page - 1) * 20 + len(rows)
            if len(rows) == 20:
                if fetched < cap and page < 5:
                    next_cursor = page + 1
                else:
                    capped = True
            rows = rows[:max(0, cap - (page - 1) * 20)]
            capped = capped or fetched > cap
            if capped:
                notes.append('Kaggle 达到每词取数上限，可能还有未覆盖分页')
            if scope.get('tasks'):
                notes.append('Kaggle 无可靠结构化 task 字段，tasks 过滤不在此来源硬执行')
        else:
            path = '/api/v1/json/data/list/data_name/' + quote(term, safe='') + '/limit/' + str(cap)
            params = None
            rows = self._rows(self._json(source, path, probe=probe), source, 'data', 'dataset')
            capped = len(rows) >= cap
            if capped:
                notes.append('OpenML 名称检索达到 limit，可能未完整覆盖')
            if scope.get('sort') == 'popular':
                notes.append('OpenML 无热度指标，popular 回退 relevance')
        origin_url = BASES[source] + path + ('?' + urlencode(params) if params else '')
        public_rows = []
        for row in rows:
            if access_blocked(row):
                notes.append('跳过 private/disabled 数据集；本能力仅处理公开元数据')
                continue
            public_rows.append(row)
        records = [normalize_record(source, raw, job, origin_url) for raw in public_rows]
        return Page(records, next_cursor, notes=notes, capped=capped)

    def detail(self, node, scope):
        source, source_id = node['source'], node['source_id']
        result = {'node': node, 'tasks': [], 'notes': [], 'partial': False,
                  'stats': {'success': 0, 'failed': 0, 'skipped': 0, 'readmes': 0}}
        if not source_id:
            return result
        path = ('/api/datasets/' + quote(source_id, safe='/') if source == 'huggingface' else
                '/api/v1/datasets/view/' + quote(source_id, safe='/') if source == 'kaggle' else
                '/api/v1/json/data/' + source_id)
        origin_url = BASES[source] + path
        job = {'source': source, 'id': node['origins'][0]['query_id'], 'scope': scope}
        try:
            raw = self._json(source, path)
            if source == 'openml':
                if not isinstance(raw, dict) or not isinstance(raw.get('data_set_description'), dict):
                    raise SourceError('OpenML 详情缺少 data_set_description')
                raw = raw['data_set_description']
            if not isinstance(raw, dict):
                raise SourceError(f'{source} 详情须为对象')
            updated = normalize_record(source, raw, job, origin_url).node()
            if updated['source_id'] != source_id:
                raise SourceError(f'{source} 详情 ID 与搜索记录不一致')
            if access_blocked(raw):
                result['node'] = {**node, '_access_blocked': True, '_detail_status': 'blocked'}
                result['notes'].append(f'{source}:{source_id} 详情显示 private/disabled/非公开，排除候选并跳过正文')
                result['partial'] = True
                return result
            updated['origins'] = node['origins']
            if updated.get('abstract'):
                updated['field_sources']['abstract'] = {'source': source, 'url': origin_url}
            if source in ('openml', 'kaggle') and updated.get('abstract'):
                updated['content_excerpt'] = updated['abstract']
                updated['field_sources']['content_excerpt'] = {'source': source, 'url': origin_url}
            updated['_detail_status'] = 'ok'
            result['node'] = node = merge_nodes(node, updated)
            result['stats']['success'] += 1
        except SourceError as error:
            result['node'] = {**node, '_detail_status': 'failed'}
            result['stats']['failed'] += 1
            result['notes'].append(f'{source}:{source_id} 详情失败：{error}')
            result['partial'] = True
            return result
        if source == 'huggingface':
            if node.get('gated') and not self.hf_headers:
                result['stats']['skipped'] += 1
                result['notes'].append(f'{source_id} gated 且无 HF_TOKEN，未获取 README')
                return result
            try:
                readme_path = '/datasets/' + quote(source_id, safe='/') + '/raw/main/README.md'
                body = self._request(source, readme_path, headers={'Accept': 'text/plain'})
                if len(body) > 1024 * 1024:
                    raise SourceError('README 超过 1 MB')
                try:
                    content = html_text(body.decode('utf-8'), limit=4001)
                except UnicodeError:
                    raise SourceError('README 非 UTF-8') from None
                if not content:
                    raise SourceError('README 为空')
                node.update(content_excerpt=content[:4000], readme_available=True, readme_truncated=len(content) > 4000)
                node['field_sources']['content_excerpt'] = {'source': 'huggingface_readme', 'url': BASES[source] + readme_path}
                result['stats']['success'] += 1; result['stats']['readmes'] += 1
            except SourceError as error:
                result['stats']['failed'] += 1; result['partial'] = True
                result['notes'].append(f'{source_id} README 未获取：{error}')
        elif source == 'openml' and (scope.get('include_benchmarks', True) or scope.get('tasks')):
            try:
                task_path = '/api/v1/json/task/list/data_id/' + source_id + '/limit/5'
                rows = self._rows(self._json(source, task_path), source, 'tasks', 'task')
                for raw in rows:
                    task = task_record(raw, node, BASES[source] + task_path)
                    if task:
                        result['tasks'].append(task.node())
                    else:
                        result['notes'].append(f'OpenML {source_id} 返回无效任务身份，已跳过')
                        result['partial'] = True
                node['tasks'] = list(dict.fromkeys(t['task_type'] for t in result['tasks'] if t.get('task_type')))
                node['task_ids'] = list(dict.fromkeys(str(t['task_type_id']) for t in result['tasks'] if t.get('task_type_id') is not None))
                node['task_metadata_available'] = True
                if len(rows) >= 5:
                    result['partial'] = True
                    result['notes'].append(f'OpenML {source_id} 任务达到 5 条上限，可能未完整覆盖')
                result['stats']['success'] += 1
            except SourceError as error:
                result['stats']['failed'] += 1; result['partial'] = True
                result['notes'].append(f'OpenML {source_id} 评测任务获取失败：{error}')
        return result
