"""Parse public RSS/Atom and a bounded first layer of Web sitemaps."""
from __future__ import annotations

from dataclasses import dataclass, field
from urllib.parse import urljoin, urlsplit
from urllib.robotparser import RobotFileParser
from xml.etree import ElementTree as ET

from _shared.domain import Window
from _shared.http import SourceError
from .domain import WebItem, article_fields, canonical_url, count_term_hits, html_to_text, language, parse_date

SITEMAP_PREFIXES = {
    'anthropic_sitemap': ('/research', '/engineering', '/news'),
    'bytedance_seed': ('/en/blog', '/en/research', '/blog', '/research'),
}
WEB_USER_AGENT = 'Mozilla/5.0 (compatible; research-assistant/0.1.0)'
ARTICLE_BYTES = 2 * 1024 * 1024
XML_BYTES = 8 * 1024 * 1024
ROBOTS_BYTES = 512 * 1024
XML_LANG = '{http://www.w3.org/XML/1998/namespace}lang'
XML_BASE = '{http://www.w3.org/XML/1998/namespace}base'
CONTENT_ENCODED = '{http://purl.org/rss/1.0/modules/content/}encoded'
DC_CREATOR = '{http://purl.org/dc/elements/1.1/}creator'


@dataclass
class Page:
    records: list[WebItem]
    next_cursor: None = None
    split: bool = False
    issue: str | None = None
    notes: list[str] = field(default_factory=list)
    capped: bool = False
    upstream_total: int | None = None
    saved: bool = True


def local_name(tag):
    return tag.rsplit('}', 1)[-1]


def first(node, name):
    return next((child for child in node if local_name(child.tag) == name), None)


def text(node, name):
    child = first(node, name)
    if child is None:
        return None
    return ''.join(child.itertext()).strip() or None


def rich_text(node):
    if node is None:
        return None
    # Keep embedded XHTML structure and CDATA text for the shared HTML cleaner.
    children = ''.join(ET.tostring(child, encoding='unicode') for child in node)
    return html_to_text((node.text or '') + children)


def xml_root(body, endpoint):
    host = urlsplit(endpoint).hostname
    try:
        return ET.fromstring(body)
    except ET.ParseError:
        raise SourceError(f'{host} 返回了无效 XML') from None


def safe_join(base, value):
    if not value:
        return None
    try:
        return urljoin(base, value.strip(), allow_fragments=True)
    except ValueError:
        return None


def _feed_date(entry, atom, zone):
    for field_name in ('published', 'updated') if atom else ('pubDate', 'date'):
        day, basis = parse_date(text(entry, field_name), field_name, zone=zone)
        if day:
            return day, basis
    return None, None


def _entry_fields(entry, *, base, feed_url, feed_lang, atom, zone):
    base = safe_join(base, entry.attrib.get(XML_BASE)) or base
    lang = language(entry.attrib.get(XML_LANG)) or feed_lang
    if atom:
        link = next((child for child in entry if local_name(child.tag) == 'link' and
                     child.attrib.get('rel', 'alternate') == 'alternate' and child.attrib.get('href')), None)
        locator = None
        if link is not None:
            link_base = safe_join(base, link.attrib.get(XML_BASE)) or base
            locator = canonical_url(safe_join(link_base, link.attrib['href']))
        abstract = rich_text(first(entry, 'summary'))
        excerpt = rich_text(first(entry, 'content'))
        guid = text(entry, 'id')
        author = first(entry, 'author')
        creator = text(author, 'name') if author is not None else None
        categories = [child.attrib['term'] for child in entry if local_name(child.tag) == 'category'
                      and child.attrib.get('term')]
    else:
        locator = canonical_url(safe_join(base, text(entry, 'link')))
        guid = text(entry, 'guid')
        guid_node = first(entry, 'guid')
        if ((not locator or locator == feed_url) and guid_node is not None
                and guid_node.attrib.get('isPermaLink', 'true').lower() == 'true'):
            locator = canonical_url(guid)
        abstract = rich_text(first(entry, 'description'))
        excerpt = rich_text(entry.find(CONTENT_ENCODED))
        creator = entry.findtext(DC_CREATOR) or text(entry, 'author')
        categories = [''.join(child.itertext()).strip() for child in entry
                      if local_name(child.tag) == 'category']
    day, basis = _feed_date(entry, atom, zone)
    return {
        'url': locator if locator != feed_url else None, 'title': rich_text(first(entry, 'title')),
        'abstract': abstract, 'content_excerpt': excerpt, 'date': day, 'date_basis': basis, 'lang': lang,
        'guid': guid, 'creator': creator.strip() if creator else None,
        'categories': [value for value in categories if value],
    }


def parse_feed(body: bytes, endpoint: str, *, zone: str = 'Asia/Shanghai') -> list[dict]:
    root = xml_root(body, endpoint)
    kind = local_name(root.tag)
    if kind == 'rss':
        entries = first(root, 'channel')
        entry_type = 'item'
    elif kind == 'feed':
        entries = root
        entry_type = 'entry'
    else:
        entries = None
        entry_type = ''
    if entries is None:
        raise SourceError(f'{urlsplit(endpoint).hostname} 未返回 RSS 2.0 或 Atom feed')
    root_base = safe_join(endpoint, root.attrib.get(XML_BASE)) or endpoint
    base = (safe_join(root_base, entries.attrib.get(XML_BASE)) or root_base) if kind == 'rss' else root_base
    lang = language(entries.attrib.get(XML_LANG) or root.attrib.get(XML_LANG) or text(entries, 'language'))
    feed_url = canonical_url(endpoint)
    return [_entry_fields(entry, base=base, feed_url=feed_url, feed_lang=lang, atom=kind == 'feed', zone=zone)
            for entry in entries if local_name(entry.tag) == entry_type]


def parse_sitemap(body: bytes, endpoint: str) -> tuple[str, list[tuple[str | None, str | None]]]:
    root = xml_root(body, endpoint)
    kind = local_name(root.tag)
    if kind == 'urlset':
        entry_type = 'url'
    elif kind == 'sitemapindex':
        entry_type = 'sitemap'
    else:
        raise SourceError(f'{urlsplit(endpoint).hostname} 未返回有效 sitemap')
    return kind, [(text(entry, 'loc'), text(entry, 'lastmod')) for entry in root
                  if local_name(entry.tag) == entry_type]


def parse_article(body: bytes) -> dict:
    return article_fields(body)


def web_item(source, job, fields) -> WebItem:
    url = fields['url']
    origin = {'source': source.id, 'source_id': url, 'url': url, 'query_id': job['id']}
    for field_name in ('guid', 'creator', 'categories'):
        if fields.get(field_name):
            origin[field_name] = fields[field_name]
    evidence = ('title', 'abstract', 'content_excerpt')
    return WebItem(
        source=source.id, source_id=url, url=url, title=fields['title'], abstract=fields['abstract'],
        content_excerpt=fields['content_excerpt'], date=fields['date'], date_basis=fields['date_basis'],
        lang=fields['lang'], material_type=source.materials[0], org=source.label,
        term_hits=count_term_hits(job['terms'], *(fields[name] for name in evidence)), origins=[origin],
        field_sources={name: {'source': source.id, 'url': url} for name in evidence if url and fields[name]},
    )


def fetch_feed(source, job, request) -> Page:
    body = request(source.endpoint, max_bytes=XML_BYTES)
    try:
        parsed = parse_feed(body, source.endpoint, zone=job['window']['zone'])
        if job.get('probe'):
            return Page([], upstream_total=len(parsed))
        records = [web_item(source, job, fields) for fields in parsed]
    except (AssertionError, ValueError):
        raise SourceError(f'{urlsplit(source.endpoint).hostname} feed 文本无法解析') from None
    limit = job['scope'].get('max_items_per_source', 20)
    capped = len(records) > limit
    notes = [f'Feed 共 {len(records)} 条；筛选后每来源最多保留 {limit} 条'] if capped else []
    return Page(records, notes=notes, capped=capped, upstream_total=len(records))


def origin(url):
    parts = urlsplit(url)
    return parts.scheme, parts.hostname, parts.port or (443 if parts.scheme == 'https' else 80)


def same_origin_url(endpoint, locator):
    joined = safe_join(endpoint, locator)
    canonical = canonical_url(joined)
    if canonical and origin(canonical) == origin(endpoint):
        return joined.partition('#')[0], canonical
    return None, None


def _sitemap_rows(source, request, notes, *, probe=False):
    host = urlsplit(source.endpoint).hostname
    kind, rows = parse_sitemap(request(source.endpoint, max_bytes=XML_BYTES), source.endpoint)
    if kind == 'urlset':
        return rows, False, None
    if probe:
        return [], bool(rows), None

    children = []
    seen = set()
    failed = 0
    for locator, _ in rows:
        child, canonical = same_origin_url(source.endpoint, locator)
        if not child:
            failed += 1
        elif canonical not in seen:
            children.append(child)
            seen.add(canonical)
    if failed:
        notes.append(f'{host} sitemap {failed} 个子清单地址缺失或非同源，已跳过')
    capped = len(children) > 3
    if capped:
        notes.append(f'Sitemap 子清单共 {len(children)} 个，只展开前 3 个')
    entries = []
    loaded = 0
    for child in children[:3]:
        try:
            child_kind, child_rows = parse_sitemap(request(child, max_bytes=XML_BYTES), child)
            if child_kind != 'urlset':
                raise SourceError(f'{host} sitemap 子清单不是 urlset，已跳过')
            entries.extend(child_rows)
            loaded += 1
        except SourceError as error:
            notes.append(str(error))
            failed += 1
    if rows and not loaded:
        return None, capped, 'sitemap 有效子清单全部读取失败'
    return entries, capped, 'sitemap 部分子清单未覆盖' if failed else None


class RobotsCache:
    """Check public article URLs with the same transport as their enclosing sitemap."""

    def __init__(self):
        self.parsers = {}

    def allows(self, url, request, notes):
        key = origin(url)
        if key not in self.parsers:
            target = urljoin(url, '/robots.txt')
            try:
                body = request(target, max_bytes=ROBOTS_BYTES)
                parser = RobotFileParser(target)
                parser.parse(body.decode('utf-8-sig').splitlines())
            except (SourceError, UnicodeError):
                parser = None
            self.parsers[key] = parser
        parser = self.parsers[key]
        if parser is None:
            note = f'{urlsplit(url).hostname} robots 未验证'
            if note not in notes:
                notes.append(note)
            return True
        return parser.can_fetch('research-assistant', url)


def fetch_sitemap(source, job, request, robots: RobotsCache) -> Page:
    prefixes = SITEMAP_PREFIXES.get(source.id)
    if not prefixes:
        raise SourceError(f'{source.id} 缺少 sitemap 允许的路径前缀')
    notes = []
    rows, capped, issue = _sitemap_rows(source, request, notes, probe=job.get('probe', False))
    if rows is None:
        return Page([], issue=issue, notes=notes, capped=capped, saved=False)
    host = urlsplit(source.endpoint).hostname
    window = Window(**job['window'])
    selected = {}
    for locator, lastmod in rows:
        article_url, canonical = same_origin_url(source.endpoint, locator)
        if not article_url:
            note = f'{host} sitemap 文章地址缺失或非同源，已跳过'
            if note not in notes:
                notes.append(note)
            continue
        path = urlsplit(canonical).path
        if not any(path == prefix or path.startswith(prefix + '/') for prefix in prefixes):
            continue
        day, basis = parse_date(lastmod, 'lastmod', zone=window.zone)
        if window.contains(day) is False:
            continue
        if canonical not in selected or (day or '') > (selected[canonical][0] or ''):
            selected[canonical] = (day, basis, article_url)
    limit = job['scope'].get('max_items_per_source', 20)
    upstream_total = len(selected)
    if job.get('probe'):
        return Page([], notes=notes, capped=capped, upstream_total=upstream_total)
    ordered = sorted(selected.items(), key=lambda item: item[1][0] or '', reverse=True)
    if upstream_total > limit:
        capped = True
        notes.append(f'Sitemap 可选文章共 {upstream_total} 条，只抓取最近的 {limit} 条')
    records = []
    for canonical, (day, basis, article_url) in ordered[:limit]:
        if not robots.allows(article_url, request, notes):
            notes.append(f'{host} robots 拒绝文章抓取，已跳过')
            continue
        try:
            body = request(article_url, max_bytes=ARTICLE_BYTES)
        except SourceError as error:
            notes.append(str(error))
            continue
        try:
            article = parse_article(body)
            if not any(article[name] for name in ('title', 'abstract', 'content_excerpt')):
                notes.append(f'{host} 文章没有可用的标题、摘要或正文')
                continue
        except (AssertionError, ValueError):
            notes.append(f'{host} 文章 HTML 无法解析')
            continue
        records.append(web_item(source, job, {**article, 'url': canonical, 'date': day, 'date_basis': basis}))
    failed = bool(ordered) and not records
    if failed:
        issue = 'sitemap 文章抓取全部失败'
    return Page(records, issue=issue, notes=notes, capped=capped,
                upstream_total=upstream_total, saved=not failed)
