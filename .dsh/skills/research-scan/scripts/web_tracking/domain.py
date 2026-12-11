"""Normalized Web records and bounded, plain-text evidence extraction."""
from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import datetime, timezone, tzinfo
from email.utils import parsedate_to_datetime
from hashlib import sha256
from html.parser import HTMLParser
from urllib.parse import unquote_plus, urlsplit, urlunsplit
from zoneinfo import ZoneInfo

from _shared.domain import compact, normalized, web_url

EXCERPT_LIMIT = 4000
SKIP_TAGS = frozenset({'script', 'style', 'nav', 'header', 'footer', 'aside', 'form', 'template'})
BLOCK_TAGS = frozenset({
    'article', 'blockquote', 'body', 'br', 'dd', 'div', 'dl', 'dt', 'figure', 'figcaption', 'li', 'main', 'ol',
    'p', 'pre', 'section', 'table', 'td', 'th', 'tr', 'ul', *(f'h{n}' for n in range(1, 7)),
})


def canonical_url(url: str | None) -> str | None:
    if not url or not web_url(url):
        return None
    parts = urlsplit(url)
    if parts.username is not None or parts.password is not None:
        return None
    query = []
    for arg in parts.query.split('&'):
        key = unquote_plus(arg.partition('=')[0]).casefold()
        if not key.startswith('utm_') and key not in {'ref', 'source', 'spm'}:
            query.append(arg)
    return urlunsplit((parts.scheme.lower(), parts.netloc.lower(), parts.path.rstrip('/') or '/',
                       '&'.join(query), ''))


def web_id(canonical: str) -> str:
    return 'web:' + sha256(canonical.encode('utf-8')).hexdigest()[:20]


def parse_date(value: str | None, basis: str | None = None, *,
               zone: str = 'Asia/Shanghai') -> tuple[str | None, str | None]:
    if not value:
        return None, None
    target_zone = ZoneInfo(zone)
    try:
        stamp = datetime.fromisoformat(value.strip())
    except ValueError:
        try:
            stamp = parsedate_to_datetime(value)
        except (TypeError, ValueError, OverflowError):
            return None, None
        date_format = 'rfc822'
        default_zone: tzinfo = timezone.utc
    else:
        date_format = 'iso'
        default_zone = target_zone
    try:
        if stamp.tzinfo is None:
            stamp = stamp.replace(tzinfo=default_zone)
        return stamp.astimezone(target_zone).date().isoformat(), basis or date_format
    except (ValueError, OverflowError):
        return None, None


def language(value: str | None) -> str | None:
    if not value:
        return None
    return value.strip().replace('_', '-').casefold() or None


class _TextParser(HTMLParser):
    """Extract text while preserving inline punctuation and block boundaries."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self.sections: dict[str, list[str]] = {tag: [] for tag in ('title', 'article', 'main', 'body')}
        self.active: list[str] = []
        self.skipped: list[str] = []
        self.meta: dict[str, str] = {}
        self.lang: str | None = None

    def handle_starttag(self, tag, attrs):
        tag = tag.rsplit(':', 1)[-1]
        if tag in SKIP_TAGS:
            self.skipped.append(tag)
        if self.skipped:
            return
        if tag == 'html':
            values = dict(attrs)
            self.lang = language(values.get('lang') or values.get('xml:lang'))
        elif tag == 'meta':
            values = dict(attrs)
            name = values.get('property') or values.get('name')
            if name and values.get('content'):
                self.meta.setdefault(name.casefold(), compact(values['content']))
        if tag in self.sections or tag == 'head':
            self.active.append(tag)
        if tag in BLOCK_TAGS:
            self.handle_data(' ')

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        self.handle_endtag(tag)

    def handle_endtag(self, tag):
        tag = tag.rsplit(':', 1)[-1]
        if self.skipped:
            if tag in self.skipped:
                while self.skipped.pop() != tag:
                    pass
            return
        if tag in BLOCK_TAGS:
            self.handle_data(' ')
        if tag in self.active:
            while self.active.pop() != tag:
                pass

    def handle_data(self, data):
        if self.skipped:
            return
        if 'title' in self.active:
            self.sections['title'].append(data)
        elif 'head' not in self.active:
            self.parts.append(data)
            for tag in ('article', 'main', 'body'):
                if tag in self.active:
                    self.sections[tag].append(data)

    def section(self, tag):
        return compact(''.join(self.sections[tag]))


def html_to_text(value: str | None) -> str | None:
    if not value:
        return None
    parser = _TextParser()
    parser.feed(value)
    parser.close()
    return compact(''.join(parser.parts))[:EXCERPT_LIMIT] or None


def article_fields(body: bytes) -> dict:
    parser = _TextParser()
    parser.feed(body.decode('utf-8-sig', errors='replace'))
    parser.close()
    title = parser.meta.get('og:title') or parser.section('title')
    abstract = parser.meta.get('og:description') or parser.meta.get('description')
    content = (parser.section('article') or parser.section('main') or parser.section('body')
               or compact(''.join(parser.parts)))
    return {
        'title': title[:EXCERPT_LIMIT] or None,
        'abstract': abstract[:EXCERPT_LIMIT] if abstract else None,
        'content_excerpt': content[:EXCERPT_LIMIT] or None,
        'lang': parser.lang or language(parser.meta.get('og:locale')),
    }


def count_term_hits(terms, *fields) -> int:
    normalized_terms = {normalized(term) for term in terms}
    haystack = [normalized(value) for value in fields if value]
    return sum(any(term in field for field in haystack) for term in normalized_terms if term)


@dataclass
class WebItem:
    source: str
    source_id: str | None
    title: str | None
    abstract: str | None
    content_excerpt: str | None
    url: str | None
    date: str | None
    date_basis: str | None
    lang: str | None
    material_type: str
    org: str
    term_hits: int
    origins: list[dict]
    field_sources: dict[str, dict]

    def node(self) -> dict:
        return asdict(self)
