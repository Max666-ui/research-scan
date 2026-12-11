"""Shared credential-safe HTTP transport and response validation."""
import gzip
import io
import json
import ssl
import sys
import time
import zlib
from contextlib import contextmanager
from http.client import HTTPException
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlparse
from urllib.request import HTTPSHandler, HTTPRedirectHandler, Request, build_opener

class SourceError(Exception):
    def __init__(self, message, *, status=None, temporary=False, capacity=False, stale_cursor=False,
                 rate_limit_reset=None, retry_after=None, rate_limit_remaining=None):
        super().__init__(message)
        self.status = status
        self.temporary = temporary
        self.capacity = capacity
        self.stale_cursor = stale_cursor
        self.rate_limit_reset = rate_limit_reset
        self.retry_after = retry_after
        self.rate_limit_remaining = rate_limit_remaining


class ProbeTimeBudgetExceeded(SourceError):
    """The probe deadline prevents starting another request."""


def pace_request(http, delay, sleep):
    if delay > 0:
        check_time = getattr(http, 'check_probe_time', None)
        if check_time is not None:
            check_time(delay)
        sleep(delay)


def result_rows(value, key, label):
    """Never turn an error envelope or malformed response into a successful empty page."""
    if not isinstance(value, dict) or not isinstance(value.get(key), list):
        raise SourceError(f'{label} 返回了无效的结果数组')
    if any(not isinstance(row, dict) for row in value[key]):
        raise SourceError(f'{label} 返回了无效的记录')
    return value[key]


def result_mapping(value, key, label):
    if not isinstance(value, dict) or not isinstance(value.get(key), dict):
        raise SourceError(f'{label} 返回了无效的 {key} 对象')
    return value[key]


def result_cursor(value, label):
    if value is not None and (not isinstance(value, str) or not value):
        raise SourceError(f'{label} 返回了无效的分页游标')
    return value


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, request, fp, code, msg, headers, new_url):
        return None


def _read_response(response, host, max_bytes):
    compressed = response.headers.get("Content-Encoding") == "gzip"
    if max_bytes is None:
        payload = response.read()
        return gzip.decompress(payload) if compressed else payload

    payload = response.read(max_bytes + 1)
    if len(payload) <= max_bytes and compressed:
        try:
            with gzip.GzipFile(fileobj=io.BytesIO(payload)) as stream:
                payload = stream.read(max_bytes + 1)
        except (OSError, EOFError, zlib.error):
            raise SourceError(f"{host} 返回了无效的 gzip 数据") from None
    if len(payload) > max_bytes:
        raise SourceError(f"{host} 响应超出大小限制", capacity=True)
    return payload


class HTTP:
    """Keep credentials out of exceptions, diagnostics, and redirected requests."""

    _COOLDOWN_STEPS = (3, 6, 12, 30)

    def __init__(self, *, clock=time.monotonic, sleep=time.sleep, max_cooldown=30.0, cooldown_statuses=(429,)):
        self._clock = clock
        self._sleep = sleep
        self._max_cooldown = max_cooldown
        self._cooldown_statuses = frozenset(cooldown_statuses)
        self._cooldown_until: dict[str, float] = {}
        self._rate_hits: dict[str, int] = {}
        self._probe_deadline = None
        self._probe_attempted = False
        context = ssl.create_default_context()
        system_ca = Path("/etc/ssl/cert.pem")
        if (sys.platform == "darwin" and not context.cert_store_stats()["x509_ca"] and system_ca.is_file()):
            context.load_verify_locations(str(system_ca))
        self.opener = build_opener(HTTPSHandler(context=context), NoRedirect())

    @contextmanager
    def probe_request(self, remaining_seconds):
        """Allow a single opener attempt while fetching one probe cell."""
        if self._probe_deadline is not None:
            raise RuntimeError('probe_request 上下文不能嵌套')
        self._probe_deadline = self._clock() + remaining_seconds
        self._probe_attempted = False
        try:
            yield
        finally:
            self._probe_deadline = None
            self._probe_attempted = False

    def check_probe_time(self, wait=0):
        if self._probe_deadline is None:
            return None
        remaining = self._probe_deadline - self._clock()
        if remaining <= wait:
            raise ProbeTimeBudgetExceeded('探测时间预算用尽')
        return remaining

    def _wait(self, host):
        until = self._cooldown_until.get(host)
        if until is not None:
            pace_request(self, until - self._clock(), self._sleep)

    def _record_rate_limit(self, host):
        hits = self._rate_hits.get(host, 0)
        step = self._COOLDOWN_STEPS[min(hits, len(self._COOLDOWN_STEPS) - 1)]
        self._cooldown_until[host] = self._clock() + min(step, self._max_cooldown)
        self._rate_hits[host] = hits + 1

    def request(self, url, *, params=None, headers=None, payload=None, form=None, timeout=30, retries=2,
                max_bytes=None):
        probing = self._probe_deadline is not None
        if probing:
            if self._probe_attempted:
                raise SourceError('探测单格只允许一个 HTTP 请求')
            retries = 0
        if params:
            url += "?" + urlencode(params)
        host = urlparse(url).hostname
        request_headers = {"User-Agent": "research-assistant/0.1.0 (bibliographic search)", "Accept-Encoding": "gzip"}
        request_headers.update(headers or {})
        body = None
        if payload is not None:
            body = json.dumps(payload, ensure_ascii=False).encode()
            request_headers["Content-Type"] = "application/json"
        elif form is not None:
            body = urlencode(form).encode()
            request_headers["Content-Type"] = "application/x-www-form-urlencoded"
        request = Request(url, data=body, headers=request_headers)
        for attempt in range(retries + 1):
            delay = 2 ** attempt
            self._wait(host)
            if probing:
                timeout = min(timeout, self.check_probe_time())
                self._probe_attempted = True
            try:
                with self.opener.open(request, timeout=timeout) as response:
                    self._rate_hits.pop(host, None)
                    self._cooldown_until.pop(host, None)
                    return _read_response(response, host, max_bytes)
            except HTTPError as error:
                try:
                    try:
                        details = error.read(8192).decode(errors="replace").casefold()
                    except (HTTPException, OSError, EOFError):
                        details = ""
                    status = error.code
                    transient = status == 429 or 500 <= status < 600
                    limit = status == 413 or status == 400 and any(
                        phrase in details for phrase in (
                            "context length", "context window", "maximum context", "too many tokens",
                            "max_tokens exceeds", "max_tokens must", "maximum output",
                        )
                    )
                    stale = status in {400, 404, 410, 422} and any(
                        word in details for word in ("cursor", "pagination", "expired token", "page token")
                    )
                    failure = SourceError(f"{host} HTTP {status}", status=status, temporary=transient,
                                          capacity=limit, stale_cursor=stale,
                                          rate_limit_reset=error.headers.get("X-RateLimit-Reset"),
                                          retry_after=error.headers.get("Retry-After"),
                                          rate_limit_remaining=error.headers.get("X-RateLimit-Remaining"))
                    header = error.headers.get("Retry-After", "")
                    if header.isdigit():
                        delay = max(delay, min(int(header), 45))
                finally:
                    error.close()
            except (URLError, OSError, HTTPException, EOFError, zlib.error) as error:
                detail = getattr(error, "reason", error)
                # Only emit type and known diagnostic codes, never exception text containing URLs.
                category = type(detail).__name__
                category += f" ({detail.errno})" if isinstance(detail, OSError) and detail.errno else ""
                failure = SourceError(f"{host} 网络连接失败 [{category}]", temporary=True)
            if not failure.temporary or attempt == retries:
                if failure.status in self._cooldown_statuses:
                    self._record_rate_limit(host)
                raise failure from None
            self._sleep(delay)

    def json(self, url, **options):
        try:
            data = json.loads(self.request(url, **options))
        except (ValueError, UnicodeError):
            raise SourceError(f"{urlparse(url).hostname} 返回了无效 JSON") from None
        if not isinstance(data, dict):
            raise SourceError(f"{urlparse(url).hostname} 返回了意外的 JSON 结构")
        return data


