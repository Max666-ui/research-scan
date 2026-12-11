from __future__ import annotations

import gzip
import json
import ssl
import sys
import time
import xml.etree.ElementTree as ET
from pathlib import Path
from dataclasses import asdict, dataclass, field
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlencode, urlparse
from urllib.request import HTTPSHandler, HTTPRedirectHandler, Request, build_opener

from .domain import (
    Paper, SearchProfile, Window, arxiv_id, compact, doi_id, domain_matches, official_venue, venue_label,
)


from _shared.http import SourceError, HTTP, NoRedirect, pace_request, result_rows, result_mapping, result_cursor


@dataclass
class Page:
    records: list[Paper]
    next_cursor: str | int | None = None
    split: bool = False
    issue: str | None = None
    excluded_domain: int = 0
    upstream_total: int | None = None
    notes: list[str] = field(default_factory=list)


ARXIV_NS = {
    "a": "http://www.w3.org/2005/Atom",
    "s": "http://a9.com/-/spec/opensearch/1.1/",
    "arxiv": "http://arxiv.org/schemas/atom",
}
ARXIV_LIMIT = 1_000
ARXIV_PAGE_SIZE = 100


def arxiv_page(body: bytes | str, window: Window, cursor: int, profile=None) -> Page:
    try:
        root = ET.fromstring(body)
    except ET.ParseError:
        raise SourceError("arXiv 返回了无效的 Atom 数据") from None
    if root.tag != "{" + ARXIV_NS["a"] + "}feed":
        raise SourceError("arXiv 返回了意外的 Atom 结构")

    def value(node, path):
        return node.findtext(path, namespaces=ARXIV_NS) or ""

    entries = root.findall("a:entry", ARXIV_NS)
    if any(value(entry, "a:title").strip().casefold() == "error" for entry in entries):
        raise SourceError("arXiv 拒绝了查询")
    total = value(root, "s:totalResults")
    if not total.isdigit():
        raise SourceError("arXiv 响应缺少结果总数")
    count = int(total)
    if cursor == 0 and count > ARXIV_LIMIT and window.split():
        return Page([], split=True, upstream_total=count)
    if count > cursor and not entries:
        raise SourceError("arXiv 在结果结束前返回了空页")
    records = []
    excluded = 0
    for entry in entries:
        identifiers = value(entry, "a:id")
        work_id = arxiv_id(identifiers)
        subjects = [category.get("term") for category in entry.findall("a:category", ARXIV_NS)
                    if category.get("term")]
        categories = (profile or SearchProfile()).arxiv_categories
        if categories and subjects and not set(subjects).intersection(categories):
            excluded += 1
            continue
        title = value(entry, "a:title")
        if not work_id:
            # Retain incomplete metadata for the run's audit.
            work_id = ""
        records.append(Paper(
            title=title, authors=[value(author, "a:name") for author in entry.findall("a:author", ARXIV_NS)],
            abstract=compact(value(entry, "a:summary")) or None,
            date=window.day_for_timestamp(value(entry, "a:published")),
            date_basis="arxiv:first_submission", kind="preprint",
            venue=value(entry, "arxiv:journal_ref") or "arXiv",
            url=f"https://arxiv.org/abs/{work_id}" if work_id else None, source="arxiv",
            source_id=work_id, doi=value(entry, "arxiv:doi"), arxiv_id=work_id, subjects=subjects,
        ))
    offset = cursor + len(entries)
    more = offset < min(count, ARXIV_LIMIT)
    issue = "单日查询触达 arXiv 分页上限" if count > ARXIV_LIMIT and not more else None
    return Page(records, offset if more else None, issue=issue, excluded_domain=excluded, upstream_total=count)


def abstract_text(inverted: dict | None) -> str | None:
    if not inverted:
        return None
    tokens = sorted((position, word) for word, positions in inverted.items() for position in positions)
    return " ".join(word for _, word in tokens) or None


def openalex_record(record: dict) -> Paper:
    primary = record.get("primary_location") or {}
    venue = (primary.get("source") or {}).get("display_name")
    locations = [primary, *(record.get("locations") or [])]
    landing_pages = [p["landing_page_url"] for p in locations if p.get("landing_page_url")]
    has_publisher_copy = bool(doi_id(record.get("doi"))) or (
        primary.get("version") == "publishedVersion"
        and (primary.get("source") or {}).get("type") in {"journal", "conference", "book series"}
    )
    repository = (primary.get("source") or {}).get("type") == "repository"
    is_preprint = record.get("type") == "preprint" or repository and not has_publisher_copy
    linked_id = next((arxiv_id(url) for url in landing_pages if urlparse(url).hostname in {
        "arxiv.org", "www.arxiv.org", "export.arxiv.org"
    } and arxiv_id(url)), None)
    doi = str(record.get("doi") or "").lower()
    if not linked_id and "10.48550/arxiv." in doi:
        linked_id = arxiv_id(doi.rsplit("10.48550/arxiv.", 1)[-1])
    is_preprint = is_preprint or bool(linked_id and not has_publisher_copy)
    official = next((url for url in landing_pages if official_venue(url)), None)
    precision = record.get("publication_date_precision")
    dated = record.get("publication_date") if precision == "day" and not is_preprint else None
    raw_date = record.get("publication_date")
    return Paper(
        title=record.get("title") or record.get("display_name") or "",
        authors=[(entry.get("author") or {}).get("display_name") or "" for entry in record.get("authorships") or []],
        abstract=abstract_text(record.get("abstract_inverted_index")), date=dated,
        date_basis="openalex:publication_date_day", kind="preprint" if is_preprint else record.get("type") or "paper",
        venue=venue, url=official or primary.get("landing_page_url") or record.get("doi") or record.get("id"),
        source="openalex", source_id=str(record.get("id") or ""), doi=record.get("doi"),
        arxiv_id=linked_id, official_venue=official_venue(official), official_url=official,
        subjects=[part["display_name"] for topic in record.get("topics") or []
                  for group in ("subfield", "field", "domain")
                  if (part := topic.get(group)) and part.get("display_name")],
        date_note=None if dated else f"OpenAlex 日期 {raw_date or '缺失'}（精度 {precision or '未知'}）",
    )


def semantic_record(record: dict) -> Paper:
    ids = record.get("externalIds") or {}
    types = record.get("publicationTypes") or []
    formal_types = {"JournalArticle", "Conference", "Review", "Book", "BookSection"}
    venue = (record.get("publicationVenue") or {}).get("name") or record.get("venue")
    is_preprint = not formal_types.intersection(types) and (
        "Preprint" in types or bool(ids.get("ArXiv") and not doi_id(ids.get("DOI")))
        or bool(venue and venue.casefold() == "arxiv")
    )
    return Paper(
        title=record.get("title") or "", authors=[author.get("name") or "" for author in record.get("authors") or []],
        abstract=record.get("abstract"), date=None if is_preprint else record.get("publicationDate"),
        date_basis="semantic_scholar:publication_date", kind="preprint" if is_preprint else
        "proceedings-article" if "Conference" in types else "paper",
        venue=venue, url=record.get("url"), source="semantic_scholar", source_id=record.get("paperId") or "",
        doi=ids.get("DOI"), arxiv_id=ids.get("ArXiv"),
        subjects=[item["category"] for item in record.get("s2FieldsOfStudy") or [] if item.get("category")],
        date_note=None if record.get("publicationDate") and not is_preprint else "无可核实的日级发表日期",
    )


def crossref_online_day(message: dict) -> str | None:
    parts = ((message.get("published-online") or {}).get("date-parts") or [[]])[0]
    if len(parts) == 3 and all(isinstance(part, int) for part in parts):
        return f"{parts[0]:04d}-{parts[1]:02d}-{parts[2]:02d}"
    return None


class Sources:
    OPENALEX_FIELDS = (
        "id,doi,title,display_name,type,publication_date,publication_date_precision,"
        "authorships,primary_location,locations,topics,abstract_inverted_index,is_retracted"
    )
    SEMANTIC_FIELDS = (
        "paperId,title,authors,abstract,year,publicationDate,publicationTypes,venue,"
        "publicationVenue,externalIds,s2FieldsOfStudy,url"
    )

    def __init__(self, openalex_key=None, s2_key=None, http=None, *, clock=time.monotonic, sleep=time.sleep):
        self.openalex_key = openalex_key
        self.s2_key = s2_key
        self.http = http if http is not None else HTTP(clock=clock, sleep=sleep)
        self._clock, self._sleep = clock, sleep
        self.arxiv_last_request = None
        self._openreview_last_request = None
        self._hf_daily_snapshot = None
        self._hf_daily_error = None
        self._hf_daily_store = None
        self.crossref_cache = {}
        from .proceedings import Proceedings

        self.proceedings = Proceedings(self.http)

    def fetch(self, job) -> Page:
        if "edition" in job:
            return self.proceedings.fetch(job)
        window = Window(**job["window"])
        if job["source"] == "openreview":
            return self.openreview(job, window)
        if job["source"] == "hf_daily_papers":
            return self.hf_daily(job, window)
        if job["source"] == "arxiv":
            page = self.arxiv(job, window)
            if not page.split:
                eligible = self.filter_domain(page.records, job, page.next_cursor, page.upstream_total)
                page.excluded_domain += eligible.excluded_domain
                page.records = eligible.records
        elif job["source"] == "openalex":
            page = self.openalex(job, window)
        elif job["source"] == "semantic_scholar":
            page = self.semantic(job, window)
        else:
            raise SourceError("未接入的论文来源")
        if not page.split and not job.get("probe"):
            for record in page.records:
                self.verify_publisher(record, page.notes)
        return page

    def arxiv(self, job, window):
        cursor = int(job["cursor"] or 0)
        if self.arxiv_last_request is not None:
            pace_request(self.http, 3 - (self._clock() - self.arxiv_last_request), self._sleep)
        self.arxiv_last_request = self._clock()
        parameters = {
            "search_query": job["query"], "start": cursor, "max_results": ARXIV_PAGE_SIZE,
            "sortBy": "submittedDate", "sortOrder": "descending",
        }
        url = "https://export.arxiv.org/api/query"
        try:
            try:
                xml = self.http.request(url, params=parameters, timeout=45)
            except SourceError as error:
                if error.status != 414 or job.get("probe"):
                    raise
                xml = self.http.request(url, form=parameters, timeout=45)
        except SourceError as error:
            if error.status in {502, 504} and not job.get("probe") and window.split():
                return Page([], split=True, notes=["arXiv 请求超出服务能力，拆分日期后重试"])
            raise
        return arxiv_page(xml, window, cursor, SearchProfile(**job.get("profile", {})))

    def openalex(self, job, window):
        if not self.openalex_key and not job.get("probe"):
            raise SourceError("OpenAlex 需要配置 OPENALEX_API_KEY 才能完整分页")
        params = {
            "search": job["query"],
            "filter": f"from_publication_date:{window.start},to_publication_date:{window.end}",
            "select": self.OPENALEX_FIELDS, "sort": "publication_date:desc",
            "cursor": job["cursor"] or "*", "per_page": 100,
        }
        if self.openalex_key:
            params["api_key"] = self.openalex_key
        result = self.http.json("https://api.openalex.org/works", params=params)
        rows = result_rows(result, 'results', 'OpenAlex')
        meta = result_mapping(result, 'meta', 'OpenAlex')
        cursor = result_cursor(meta.get('next_cursor'), 'OpenAlex')
        try:
            records = [openalex_record(record) for record in rows if not record.get('is_retracted')]
        except (TypeError, ValueError, KeyError, AttributeError):
            raise SourceError('OpenAlex 记录字段结构错误') from None
        return self.filter_domain(records, job, cursor if rows else None, meta.get('count'))

    def semantic(self, job, window):
        if not self.s2_key and not job.get("probe"):
            raise SourceError("Semantic Scholar 需要配置 S2_API_KEY")
        params = {
            "query": job["query"], "fields": self.SEMANTIC_FIELDS,
            "publicationDateOrYear": f"{window.start}:{window.end}",
        }
        if job["cursor"]:
            params["token"] = job["cursor"]
        result = self.http.json("https://api.semanticscholar.org/graph/v1/paper/search/bulk",
                                params=params, headers={"x-api-key": self.s2_key} if self.s2_key else None)
        rows = result_rows(result, 'data', 'Semantic Scholar')
        cursor = result_cursor(result.get('token'), 'Semantic Scholar')
        try:
            records = [semantic_record(record) for record in rows]
        except (TypeError, ValueError, KeyError, AttributeError):
            raise SourceError('Semantic Scholar 记录字段结构错误') from None
        return self.filter_domain(records, job, cursor, result.get('total'))

    def openreview(self, job, window):
        from .openreview import OPENREVIEW_API, OPENREVIEW_PAGE_SIZE, openreview_notes_page

        offset = int(job["cursor"] or 0)
        if self._openreview_last_request is not None:
            pace_request(self.http, 1 - (self._clock() - self._openreview_last_request), self._sleep)
        try:
            body = self.http.json(OPENREVIEW_API, params={
                "term": job["query"], "source": "forum", "limit": OPENREVIEW_PAGE_SIZE,
                "offset": offset, "count": "true",
            })
        finally:
            self._openreview_last_request = self._clock()
        return openreview_notes_page(body, window, offset, job.get("venues"), job.get("max_pages", 2),
                                     pages=job.get("pages"))

    def bind_hf_daily_snapshot(self, library, run_id):
        from .hf_daily import DailySnapshot

        self._hf_daily_store = library, run_id
        stored = library.hf_daily_snapshot(run_id)
        self._hf_daily_snapshot = DailySnapshot.from_payload(stored) if stored is not None else None
        self._hf_daily_error = None

    def _fetch_hf_daily_snapshot(self, window):
        from .hf_daily import DailySnapshot

        body = self.http.request("https://huggingface.co/api/daily_papers", params={"limit": 100}, retries=0)
        try:
            items = json.loads(body)
        except (ValueError, UnicodeError):
            raise SourceError("huggingface.co Daily Papers 返回了无效 JSON") from None
        return DailySnapshot.from_response(items, window.zone)

    def hf_daily(self, job, window):
        from .hf_daily import hf_daily_page

        limit = job.get("limit", 50)
        if job.get("probe"):
            return hf_daily_page(self._fetch_hf_daily_snapshot(window), window, job["groups"], limit)
        if self._hf_daily_error is not None:
            raise self._hf_daily_error.with_traceback(None) from None
        if self._hf_daily_snapshot is None:
            try:
                snapshot = self._fetch_hf_daily_snapshot(window)
            except SourceError as error:
                # Other dimensions share the same failure, just as they share a successful feed.
                self._hf_daily_error = error
                raise
            if self._hf_daily_store is not None:
                library, run_id = self._hf_daily_store
                library.save_hf_daily_snapshot(run_id, asdict(snapshot))
            self._hf_daily_snapshot = snapshot
        return hf_daily_page(self._hf_daily_snapshot, window, job["groups"], limit)

    @staticmethod
    def filter_domain(records, job, cursor, total):
        eligible = [record for record in records
                    if domain_matches(record.subjects, record.title, record.abstract, job["groups"],
                                      SearchProfile(**job.get("profile", {})))]
        return Page(eligible, cursor, excluded_domain=len(records) - len(eligible), upstream_total=total)

    def verify_publisher(self, paper, notes):
        conference = venue_label(paper.venue)
        if not paper.doi or (paper.kind == "preprint" and not conference):
            return
        if paper.date and (not conference or paper.official_venue):
            return
        if paper.doi not in self.crossref_cache:
            try:
                response = self.http.json(f"https://api.crossref.org/works/{quote(paper.doi, safe='/')}",
                                          timeout=12, retries=0)
                self.crossref_cache[paper.doi] = result_mapping(response, "message", "Crossref")
            except SourceError as error:
                notes.append(f"Crossref 无法核查 DOI {paper.doi}（{error}）")
                self.crossref_cache[paper.doi] = {}
        message = self.crossref_cache[paper.doi]
        day = crossref_online_day(message)
        if day and paper.kind != "preprint":
            if paper.date and paper.date != day:
                paper.date_note = f"索引日期 {paper.date} 与出版商在线日期 {day} 不一致"
                paper.date = None
                paper.date_basis = "conflict"
            else:
                paper.date = day
                paper.date_basis = "crossref:published-online"
                paper.date_note = None
        if conference and message.get("type") == "proceedings-article":
            event = (message.get("event") or {}).get("name") or ""
            catalog = " ".join(message.get("container-title") or [])
            if venue_label(f"{event} {catalog}") == conference:
                paper.official_venue = conference
                paper.official_url = f"https://doi.org/{paper.doi}"
