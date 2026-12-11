"""Fetch public competition metadata from the two platform list APIs."""

from __future__ import annotations

import base64
import json
import time
from dataclasses import dataclass, field
from urllib.parse import urlsplit

from _shared.http import HTTP, ProbeTimeBudgetExceeded, SourceError, pace_request
from .domain import normalize_record


KAGGLE = 'kaggle_competitions'
AICROWD = 'aicrowd'
ENDPOINTS = {
    KAGGLE: 'https://www.kaggle.com/api/v1/competitions/list',
    AICROWD: 'https://api.aicrowd.com/challenges',
}
PAGE_SIZES = {KAGGLE: 20, AICROWD: 50}
CREDENTIALS = {KAGGLE: ('KAGGLE_USERNAME', 'KAGGLE_KEY'), AICROWD: ('AICROWD_TOKEN',)}
AUTH_ERRORS = {
    KAGGLE: 'Kaggle 需要 KAGGLE_USERNAME/KAGGLE_KEY 或凭据无效',
    AICROWD: 'AIcrowd 需要 AICROWD_TOKEN 或 token 无效',
}


@dataclass
class Page:
    records: list[dict]
    next_cursor: dict[str, int] | None = None
    issue: str | None = None
    notes: list[str] = field(default_factory=list)
    upstream_total: int | None = None
    capped: bool = False
    split: bool = False
    raw_count: int | None = None


class CompetitionSources:
    def __init__(self, env, *, http=None, clock=time.monotonic, sleep=time.sleep):
        self.http = http if http is not None else HTTP(clock=clock, sleep=sleep, cooldown_statuses=(429, 503))
        self.clock, self.sleep = clock, sleep
        self._credentials = {name: env.get(name) for names in CREDENTIALS.values() for name in names}
        self._last_aicrowd_request = None

    def _authorization(self, source):
        names = CREDENTIALS[source]
        missing = [name for name in names if not self._credentials[name]]
        if missing:
            raise SourceError(f'{source} 缺少凭据：{", ".join(missing)}')
        if source == KAGGLE:
            credentials = ':'.join(self._credentials[name] for name in names).encode('utf-8')
            return 'Basic ' + base64.b64encode(credentials).decode('ascii')
        token = self._credentials[names[0]]
        if any(not '!' <= character <= '~' for character in token):
            raise SourceError('AICROWD_TOKEN 格式不正确')
        return 'Token ' + token

    def _request_json(self, source, params, *, probe):
        url = ENDPOINTS[source]
        host = urlsplit(url).hostname
        headers = {'Accept': 'application/json', 'Authorization': self._authorization(source)}
        if source == AICROWD and self._last_aicrowd_request is not None:
            pace_request(self.http, 1 - (self.clock() - self._last_aicrowd_request), self.sleep)
        try:
            body = self.http.request(url, params=params, headers=headers, retries=0 if probe else 1,
                                     max_bytes=8 * 1024 * 1024)
        except ProbeTimeBudgetExceeded:
            raise
        except SourceError as error:
            status = error.status if type(error.status) is int else None
            message = f'{host} HTTP {status}' if status is not None else f'{host} 请求失败'
            if status in (401, 403):
                message += f'；{AUTH_ERRORS[source]}'
            raise SourceError(message, status=status, temporary=error.temporary, capacity=error.capacity) from None
        finally:
            # Measure from completion so pacing also covers the final shared HTTP retry.
            if source == AICROWD:
                self._last_aicrowd_request = self.clock()
        try:
            return json.loads(body)
        except (ValueError, RecursionError):
            raise SourceError(f'{host} 返回无效 JSON') from None

    def _list_page(self, job, source, size_parameter, *, max_pages=None):
        probe = job.get('probe', False)
        cursor = None if probe else job.get('cursor')
        page_number = cursor['page'] if cursor else 1
        previous_received = cursor['received'] if cursor else 0
        previous_accepted = cursor['accepted'] if cursor else 0
        page_size = PAGE_SIZES[source]
        params = {'page': page_number, size_parameter: page_size}
        rows = self._request_json(source, params, probe=probe)

        declared_total = None
        next_advertised = None
        if source == AICROWD and isinstance(rows, dict):
            for key in ('total', 'count', 'total_count'):
                value = rows.get(key)
                if type(value) is int and value >= 0:
                    declared_total = value
                    break
            if 'next' in rows or 'next_page' in rows:
                next_advertised = bool(rows.get('next') or rows.get('next_page'))
            rows = rows.get('results', rows.get('challenges'))
        if not isinstance(rows, list) or any(not isinstance(row, dict) for row in rows):
            raise SourceError(f'{urlsplit(ENDPOINTS[source]).hostname} 返回无效结果数组')

        records = [record for raw in rows if (record := normalize_record(source, raw, job)) is not None]
        received = previous_received + len(rows)
        total = max(received, declared_total or 0)
        more = bool(next_advertised) or total > received
        if next_advertised is None and declared_total is None:
            more = len(rows) >= page_size
        cap = 1 if probe else job['scope'].get('max_results_per_source', 20)
        accepted = previous_accepted + len(records)
        page_limit = max_pages is not None and page_number >= max_pages
        capped = accepted > cap or more and (probe or page_limit or accepted >= cap)
        next_cursor = None
        if more and not capped:
            next_cursor = {'page': page_number + 1, 'received': received, 'accepted': accepted}

        total_text = f'总数 {total}' if declared_total is not None or not more else f'已观察至少 {total} 条'
        notes = [f'{source} 第 {page_number} 页：{total_text}，本页 {len(rows)} 条，capped={str(capped).lower()}']
        if skipped := len(rows) - len(records):
            notes.append(f'{source} 第 {page_number} 页跳过 {skipped} 条缺少 ID/标题或非公开的记录')
        # Freeze ranks eligible records before applying the candidate limit.
        return Page(records[:1] if probe else records, next_cursor=next_cursor, notes=notes, upstream_total=total,
                    capped=capped, raw_count=len(rows))

    def fetch_kaggle(self, job):
        return self._list_page(job, KAGGLE, 'pageSize', max_pages=5)

    def fetch_aicrowd(self, job):
        return self._list_page(job, AICROWD, 'per_page')

    def fetch(self, job):
        source = job['source']
        if source == KAGGLE:
            return self.fetch_kaggle(job)
        if source == AICROWD:
            return self.fetch_aicrowd(job)
        raise SourceError('竞赛来源未接入')
