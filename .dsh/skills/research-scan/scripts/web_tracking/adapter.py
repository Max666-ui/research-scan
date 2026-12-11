"""Route registered Web sources over one paced, credential-free HTTP transport."""
from __future__ import annotations

from http.client import HTTPException
import time
from urllib.parse import urlsplit

from _shared.capabilities import WEB_ADAPTERS
from _shared.http import HTTP, SourceError, pace_request
from _shared.registry import load_registry, source_by_id
from .sources import WEB_USER_AGENT, RobotsCache, fetch_feed, fetch_sitemap

WEB_HEADERS = {
    'User-Agent': WEB_USER_AGENT,
    'Accept': 'application/rss+xml, application/xml, text/xml, text/html;q=0.9',
}


class WebSources:
    def __init__(self, env=None, *, http=None, clock=time.monotonic, sleep=time.sleep):
        self.registry = load_registry()
        self.http = http if http is not None else HTTP(clock=clock, sleep=sleep)
        self.clock, self.sleep = clock, sleep
        self.last_request = {}
        self.robots = RobotsCache()

    def _request(self, url, *, max_bytes):
        host = urlsplit(url).hostname
        previous = self.last_request.get(host)
        if previous is not None:
            pace_request(self.http, 1 - (self.clock() - previous), self.sleep)
        try:
            body = self.http.request(url, headers=WEB_HEADERS, max_bytes=max_bytes)
        except HTTPException:
            raise SourceError(f'{host} 网络响应不完整', temporary=True) from None
        finally:
            # HTTP may retry before it returns, so pace from the final attempt.
            self.last_request[host] = self.clock()
        if len(body) > max_bytes:
            raise SourceError(f'{host} 响应超过大小限制')
        return body

    def fetch(self, job):
        source_id = job['source']
        source = source_by_id(self.registry, source_id)
        if source is None or source.capability != 'web_tracking':
            raise SourceError(f'{source_id} 不是已注册的 web_tracking 来源')
        if not source.implemented or WEB_ADAPTERS.get(source.access) != source.adapter:
            raise SourceError(f'{source_id} 的 access={source.access} 在 web_tracking 阶段 1 未实现')
        if source.access == 'sitemap':
            return fetch_sitemap(source, job, self._request, self.robots)
        return fetch_feed(source, job, self._request)
