"""Search official conference catalogs by edition, independently of arXiv."""

from __future__ import annotations

import re
from dataclasses import dataclass, replace
from html import unescape
from html.parser import HTMLParser
from urllib.parse import urljoin, urlparse
from xml.etree import ElementTree

from .domain import Paper, Window, arxiv_id, compact, doi_id, normalized, web_url
from .sources import Page, SourceError, result_cursor, result_mapping, result_rows


@dataclass(frozen=True)
class Edition:
    key: str
    start: str | None
    end: str | None
    index: str
    schedule: str
    fallback: str | None = None

    @property
    def venue(self):
        return self.key.split()[0]

    @property
    def year(self):
        return self.key.split()[1]

    def needs_review(self, start, end):
        return not self.start and (start > f"{self.year}-01-01" or end < f"{self.year}-12-31")


def matching_editions(source, start, end, selected):
    """Use inclusive conference dates when known, otherwise intersect the calendar year."""
    return [e for e in CATALOGS.values()
            if e.venue.lower() == source
            and (source not in selected or int(e.year) in selected[source])
            and (e.start or f"{e.year}-01-01") <= end
            and (e.end or f"{e.year}-12-31") >= start]


def cvf(venue, year, start, end):
    event = f"https://{venue.lower()}.thecvf.com"
    archive = f"https://openaccess.thecvf.com/{venue}{year}?day=all"
    program = f"{event}/virtual/{year}/papers.html"
    primary, fallback = (program, archive) if year >= 2025 else (archive, program)
    return Edition(f"{venue} {year}", start, end, primary, f"{event}/Conferences/{year}/Dates", fallback)


CATALOGS = {edition.key: edition for edition in (
    cvf("CVPR", 2022, None, None),
    cvf("CVPR", 2023, None, None),
    cvf("ICCV", 2023, None, None),
    Edition("ECCV 2022", None, None, "https://www.ecva.net/papers.php", "https://www.ecva.net/papers.php"),
    cvf("CVPR", 2024, "2024-06-19", "2024-06-21"),
    cvf("CVPR", 2025, "2025-06-13", "2025-06-15"),
    cvf("CVPR", 2026, "2026-06-05", "2026-06-07"),
    cvf("ICCV", 2025, "2025-10-21", "2025-10-23"),
    Edition("ECCV 2024", "2024-10-01", "2024-10-04", "https://www.ecva.net/papers.php",
            "https://eccv.ecva.net/Conferences/2024/Dates"),
    Edition("ECCV 2026", "2026-09-10", "2026-09-12", "https://eccv.ecva.net/virtual/2026/papers.html",
            "https://eccv.ecva.net/Conferences/2026/Dates"),
)}
PROCEEDINGS = ("cvpr", "iccv", "eccv", "aaai", "neurips", "acl", "icml", "ijcai")
PMLR = {2022: 162, 2023: 202, 2024: 235, 2025: 267, 2026: 306}

for year, volume in PMLR.items():
    index = f"https://proceedings.mlr.press/v{volume}/"
    CATALOGS[f"ICML {year}"] = Edition(f"ICML {year}", None, None, index, index)
    index = f"https://raw.githubusercontent.com/acl-org/acl-anthology/master/data/xml/{year}.acl.xml"
    CATALOGS[f"ACL {year}"] = Edition(f"ACL {year}", None, None, index, f"https://aclanthology.org/events/acl-{year}/")
    index = f"https://ijcai.org/proceedings/{year}/"
    CATALOGS[f"IJCAI {year}"] = Edition(
        f"IJCAI {year}", None, None, index, index, f"https://www.ijcai.org/proceedings/{year}/"
    )
    index = f"https://proceedings.neurips.cc/paper_files/paper/{year}"
    if year == 2026:
        index = "https://neurips.cc/virtual/2026/loc/sydney/papers.html"
    CATALOGS[f"NEURIPS {year}"] = Edition(f"NEURIPS {year}", None, None, index, index)
    index = "https://api.crossref.org/journals/2374-3468/works"
    CATALOGS[f"AAAI {year}"] = Edition(f"AAAI {year}", None, None, index, index)


# Official main-program dates. The NeurIPS catalog above is the Sydney site.
for key, start, end, schedule in (
    ("AAAI 2026", "2026-01-22", "2026-01-25", "https://aaai.org/wp-content/uploads/2026/01/AAAI-26-Opening-Ceremony.pdf#page=10"),
    ("ACL 2026", "2026-07-05", "2026-07-07", "https://2026.aclweb.org/"),
    ("ICML 2026", "2026-07-07", "2026-07-09", "https://icml.cc/Conferences/2026/Dates"),
    ("IJCAI 2026", "2026-08-18", "2026-08-21", "https://2026.ijcai.org/at-a-glance2/"),
    ("NEURIPS 2026", "2026-12-08", "2026-12-10", "https://neurips.cc/Conferences/2026/Dates"),
):
    CATALOGS[key] = replace(CATALOGS[key], start=start, end=end, schedule=schedule)


def edition_years():
    return {source: sorted(int(edition.year) for edition in CATALOGS.values()
                           if edition.venue.lower() == source) for source in PROCEEDINGS}


def edition_selection(names):
    selected = {}
    for name in names:
        match = re.fullmatch(r"([a-z]+)(20\d{2})", name.casefold())
        if not match or f"{match[1].upper()} {match[2]}" not in CATALOGS:
            raise ValueError(f"会议届次不可用：{name}。请使用如 cvpr2024 的已接入届次")
        years = selected.setdefault(match[1], set())
        years.add(int(match[2]))
    return selected

PAGE_SIZE = 10


def proceedings_jobs(window: Window, config, sources, selected=None):
    jobs, omitted = [], []
    topic_terms = list(dict.fromkeys(
        term for item in config["dimensions"] for term in item["terms"]
    ))
    groups = [topic_terms]
    for source in sources:
        matching = matching_editions(source, window.start, window.end, selected or {})
        if not matching:
            omitted.append(f"{source.upper()} 没有匹配的届次，请检查日期范围")
        for edition in matching:
            jobs.append({
                "id": f"{source}/catalog/{edition.year}", "edition": edition.key, "name": edition.key,
                "source": source, "window": window.__dict__, "groups": groups, "topic_terms": topic_terms,
                "query": edition.index, "by_year": not edition.start,
                "date_uncertain": edition.needs_review(window.start, window.end), "cursor": None, "status": "pending", "pages": 0,
            })
    return jobs, omitted


def has_terms(text, terms):
    return any(f" {value} " in text for term in terms if (value := normalized(term)))


def matches_topic(job, text):
    search = f" {normalized(text)} "
    groups = job["groups"]
    return all(has_terms(search, group) for group in groups) if groups else has_terms(search, job["topic_terms"])


def cvf_paper_url(url, edition):
    parsed = urlparse(url)
    return parsed.hostname == "openaccess.thecvf.com" and bool(re.fullmatch(
        rf"/content(?:_[a-z0-9]+)?/{edition.venue}{edition.year}/html/[^/]+_paper\.html", parsed.path
    ))


class CatalogLinks(HTMLParser):
    """Parse official index title anchors without relying on client-side scripts."""

    def __init__(self, origin, edition):
        super().__init__()
        self.origin = origin
        self.edition = edition
        self.links = {}
        self.current = None
        self.pmlr_title = []
        self.reading_title = False

    def handle_starttag(self, tag, attributes):
        if self.edition.venue == "ICML" and tag == "p" and dict(attributes).get("class") == "title":
            self.pmlr_title = []
            self.reading_title = True
        if tag != "a":
            return
        url = urljoin(self.origin, dict(attributes).get("href") or "")
        parsed = urlparse(url)
        host, path = parsed.hostname, parsed.path
        year, venue = self.edition.year, self.edition.venue
        cvf = cvf_paper_url(url, self.edition)
        ecva = host in {"www.ecva.net", "ecva.net"} and re.fullmatch(
            rf"/papers/eccv_{year}/papers_ECCV/html/[^/]+_paper\.php", path, re.IGNORECASE
        )
        event_host = {"CVPR": "cvpr.thecvf.com", "ICCV": "iccv.thecvf.com",
                      "ECCV": "eccv.ecva.net", "NEURIPS": "neurips.cc"}.get(venue)
        poster = host == event_host and re.fullmatch(rf"/virtual/{year}/(?:loc/[a-z]+/)?poster/\d+", path)
        official_pattern = {
            "icml": ("proceedings.mlr.press", rf"/v{PMLR.get(int(year))}/[^/]+\.html"),
            "ijcai": (urlparse(self.origin).hostname, rf"/proceedings/{year}/\d+/?"),
            "neurips": ("proceedings.neurips.cc", rf"/paper_files/paper/{year}/hash/[\w-]+-Abstract[\w-]*\.html"),
        }.get(venue.lower())
        paper_link = official_pattern and host == official_pattern[0] and re.fullmatch(official_pattern[1], path)
        if cvf or ecva and venue == "ECCV" or poster or paper_link:
            if poster and venue == "NEURIPS" and year == "2026" and "/loc/" not in path:
                path = path.replace("/poster/", "/loc/sydney/poster/")
            self.current = (parsed._replace(path=path, query="", fragment="").geturl(), [])

    def handle_data(self, data):
        if self.current:
            self.current[1].append(data)
        if self.reading_title:
            self.pmlr_title.append(data)

    def handle_endtag(self, tag):
        if tag == "p":
            self.reading_title = False
        if tag == "a" and self.current:
            url, parts = self.current
            title = compact("".join(parts))
            if self.edition.venue == "ICML" and title.casefold() in {"abs", "[abs]", "abstract"}:
                title = compact("".join(self.pmlr_title))
            if title and title.casefold() not in {"poster", "abstract", "pdf", "paper"}:
                self.links.setdefault(url, title)
            self.current = None


class PaperDetails(HTMLParser):
    FIELD_IDS = {"papertitle": "title", "authors": "authors", "abstract": "abstract", "abstractText": "abstract"}
    FIELD_CLASSES = {
        "event-title": "title", "event-organizers": "authors", "abstract-text-inner": "abstract",
        "event-type-badge": "track", "acl-abstract": "abstract", "abstract": "abstract",
        "article__abstract": "abstract", "eyebrow": "label",
        "authors": "authors", "paper-authors": "authors", "paper-abstract": "abstract",
    }
    VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "param", "source", "track", "wbr"}

    def __init__(self):
        super().__init__()
        self.tags = []
        self.fields = {}
        self.metadata = {}
        self.links = []
        self.next_paragraph = None

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "meta":
            name = (attrs.get("name") or attrs.get("property") or "").lower()
            if attrs.get("content"):
                self.metadata.setdefault(name, []).append(attrs["content"])
        if tag == "a" and web_url(attrs.get("href")):
            self.links.append(attrs["href"])
        field = self.FIELD_IDS.get(attrs.get("id")) or next(
            (self.FIELD_CLASSES[name] for name in (attrs.get("class") or "").split() if name in self.FIELD_CLASSES),
            None,
        )
        if tag in {"h2", "h3", "h4"} and not field:
            field = "heading"
            self.fields["heading"] = []
        if tag == "p" and self.next_paragraph:
            field = field or self.next_paragraph
            self.next_paragraph = None
        if tag not in self.VOID:
            self.tags.append((tag, field))
        if tag in {"p", "br", "li"}:
            self.handle_data(" ")

    def handle_endtag(self, tag):
        for index in range(len(self.tags) - 1, -1, -1):
            if self.tags[index][0] == tag:
                if self.tags[index][1] == "heading":
                    heading = self.value("heading").casefold()
                    self.next_paragraph = heading if heading in {"abstract", "authors"} else None
                del self.tags[index:]
                break

    def handle_data(self, data):
        if any(tag in {"script", "style"} for tag, _ in self.tags):
            return
        for _, field in reversed(self.tags):
            if field:
                self.fields.setdefault(field, []).append(data)
                break

    def value(self, key):
        return compact("".join(self.fields.get(key, [])))

    def meta(self, key):
        return self.metadata.get(key, [None])[0]


def published_doi(details):
    doi = doi_id(details.meta("citation_doi"))
    if doi:
        return doi
    for url in details.links:
        parsed = urlparse(url)
        if parsed.hostname in {"doi.org", "dx.doi.org"}:
            doi = doi_id(url)
        elif parsed.hostname == "link.springer.com" and parsed.path.startswith("/chapter/"):
            doi = doi_id(parsed.path.removeprefix("/chapter/"))
        elif parsed.hostname == "doi.ieeecomputersociety.org":
            doi = doi_id(parsed.path.lstrip("/"))
        if doi:
            return doi
    return None


def catalog_paper(body, url, fallback_title, edition, by_year=False):
    details = PaperDetails()
    details.feed(body)
    if re.search(r"\b(?:workshops?|findings|tutorials?|companion)\b", details.value("track"), re.I):
        return None
    citation_authors = details.metadata.get("citation_author")
    if citation_authors:
        authors = [compact(" ".join(reversed(author.split(",", 1)))) for author in citation_authors]
    else:
        authors = re.split(r"\s*[⋅·,;]\s*", details.value("authors"))
    authors = [author.strip(" *;,") for author in authors if author.strip(" *;,")]
    preprint = next((arxiv_id(link) for link in details.links if urlparse(link).hostname in {
        "arxiv.org", "www.arxiv.org",
    } and arxiv_id(link)), None)
    proceedings_url = next((link for link in details.links if cvf_paper_url(link, edition)), None)
    from_program = "/virtual/" in urlparse(url).path
    paper = Paper(
        title=details.meta("citation_title") or details.value("title") or fallback_title, authors=authors,
        abstract=details.value("abstract") or details.meta("citation_abstract") or details.meta("dc.description"),
        date=None if by_year else edition.start,
        date_basis="conference:edition_year" if by_year else "conference:main_conference_period",
        edition_year=int(edition.year),
        kind="conference-program" if from_program and not proceedings_url else "proceedings-article",
        venue=edition.key,
        url=url, source=edition.venue.lower(), source_id=url, doi=published_doi(details), arxiv_id=preprint,
        official_url=proceedings_url or url, official_venue=edition.venue, conference_end=edition.end,
        date_source_url=edition.schedule,
    )
    if not paper.authors:
        paper.date_note = "会议页面未能提取作者，待核验"
    return paper


class Proceedings:
    def __init__(self, http):
        self.http = http
        self.index_cache = {}

    def _catalog_links(self, edition, url):
        body = self.http.request(url, timeout=26, retries=0).decode("utf-8", errors="replace")
        parser = CatalogLinks(url, edition)
        parser.feed(body)
        if not parser.links:
            raise SourceError("目录没有可读的论文链接")
        return parser.links

    def _index(self, edition):
        if edition.key in self.index_cache:
            return self.index_cache[edition.key]
        notes = []
        for url in filter(None, (edition.index, edition.fallback)):
            try:
                links = self._catalog_links(edition, url)
            except SourceError as error:
                notes.append(f"{edition.key} 目录 {url} 无法使用（{error}）")
                continue
            notes.append(f"{edition.key} 官方目录 {url}，解析到 {len(links)} 个论文条目")
            self.index_cache[edition.key] = (sorted(links.items()), notes)
            return self.index_cache[edition.key]
        raise SourceError("；".join(notes))

    def fetch(self, job):
        edition = CATALOGS[job["edition"]]
        if edition.venue == "AAAI":
            return self.aaai(job, edition)
        if edition.venue == "ACL":
            return self.acl(job, edition)
        if job.get("probe"):
            links = self._catalog_links(edition, edition.index)
            return Page([], upstream_total=sum(matches_topic(job, title) for title in links.values()))
        links, notes = self._index(edition)
        relevant = [(url, title) for url, title in links if matches_topic(job, title)]
        offset = job["cursor"] or 0
        records = []
        for url, title in relevant[offset:offset + PAGE_SIZE]:
            body = self.http.request(url, timeout=20, retries=1).decode("utf-8", errors="replace")
            paper = catalog_paper(body, url, title, edition, job.get("by_year", False))
            if paper and (not job["groups"] or matches_topic(job, paper.title + " " + (paper.abstract or ""))):
                records.append(paper)
        next_page = offset + PAGE_SIZE
        return Page(
            records, next_page if next_page < len(relevant) else None,
            upstream_total=len(relevant),
            notes=[*notes, f"题名预筛后核查 {len(relevant)} 条；使用本次所选维度的检索词"] if not offset else [],
        )

    def acl(self, job, edition):
        body = self.http.request(edition.index, timeout=40, retries=1)
        try:
            collection = ElementTree.fromstring(body)
        except ElementTree.ParseError as error:
            raise SourceError("ACL Anthology 无法解析会议 XML") from error
        items = [
            (volume.get("id"), item) for volume in collection.findall("volume")
            if volume.get("id") in {"long", "short"} for item in volume.findall("paper")
        ]
        if not items:
            raise SourceError("ACL Anthology 未发布该届主会长文或短文目录")
        records = []
        for volume, item in items:
            title_node = item.find("title")
            if title_node is None:
                continue
            title = compact("".join(title_node.itertext()))
            abstract_node = item.find("abstract")
            abstract = compact("".join(abstract_node.itertext())) if abstract_node is not None else ""
            if not matches_topic(job, title + " " + abstract):
                continue
            source_id = f"{edition.year}.acl-{volume}.{item.get('id')}"
            url = f"https://aclanthology.org/{source_id}/"
            records.append(Paper(
                title=title, authors=[compact(author.findtext("first", "") + " " + author.findtext("last", ""))
                                      for author in item.findall("author")],
                abstract=abstract or None, date=edition.start, conference_end=edition.end, edition_year=int(edition.year),
                date_basis="conference:main_conference_period" if edition.start else "conference:edition_year",
                kind="proceedings-article", venue=edition.key,
                url=url, source="acl", source_id=source_id, doi=doi_id(item.findtext("doi")),
                official_url=url, official_venue="ACL", date_source_url=edition.schedule,
            ))
        return Page(records, None, upstream_total=len(items))

    def aaai(self, job, edition):
        year = int(edition.year)
        params = {
            "filter": f"from-pub-date:{year}-01-01,until-pub-date:{year}-12-31",
            "rows": 300, "cursor": job["cursor"] or "*",
        }
        response = self.http.json(edition.index, params=params)
        message = result_mapping(response, 'message', 'AAAI/Crossref')
        items = result_rows(message, 'items', 'AAAI/Crossref')
        next_cursor = result_cursor(message.get('next-cursor'), 'AAAI/Crossref')
        records = []
        for item in items:
            if str(item.get("volume")) != str(year - 1986):
                continue
            title = (item.get("title") or [""])[0]
            abstract = compact(unescape(re.sub(r"<[^>]+>", " ", item.get("abstract") or "")))
            if not matches_topic(job, title + " " + abstract):
                continue
            doi = doi_id(item.get("DOI"))
            if not doi:
                continue
            url = "https://doi.org/" + doi
            records.append(Paper(
                title=title, authors=[compact(f"{author.get('given', '')} {author.get('family', '')}")
                                      for author in item.get("author", [])],
                abstract=abstract or None, date=edition.start, conference_end=edition.end, edition_year=year,
                date_basis="conference:main_conference_period" if edition.start else "conference:edition_year",
                kind="proceedings-article", venue=edition.key,
                url=url, source="aaai", source_id=doi, doi=doi, official_url=url, official_venue="AAAI",
                date_source_url=edition.schedule,
            ))
        cursor = next_cursor if len(items) == params["rows"] else None
        return Page(records, cursor, upstream_total=message.get("total-results"))
