from __future__ import annotations
import hashlib
import json
import re
import unicodedata
from dataclasses import asdict, dataclass, field
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path
from urllib.parse import unquote, urlparse
from zoneinfo import ZoneInfo

from _shared.domain import compact, normalized, web_url, Window, stable_id, encode, dimensions, validate_dimensions, select_dimensions

@dataclass(frozen=True)
class SearchProfile:
    """Explicit scope only; empty lists impose no subject/category restriction."""
    arxiv_categories: list[str] = field(default_factory=list)
    domain_words: list[str] = field(default_factory=list)


def doi_id(value: str | None) -> str | None:
    if not value:
        return None
    text = unquote(value.strip()).lower()
    text = re.sub(r"^(?:https?://(?:dx\.)?doi\.org/|doi:\s*)", "", text)
    if re.fullmatch(r"10\.\d{4,}/\S+", text) and not text.startswith("10.48550/arxiv."):
        return text
    return None


def arxiv_id(value: str | None) -> str | None:
    if not value:
        return None
    text = re.sub(r"^(?:(?:https?://[^/]+/(?:abs|pdf)/)|arxiv:)", "", value.strip().lower())
    text = re.sub(r"\.pdf$", "", text)
    text = re.sub(r"v\d+$", "", text)
    if re.fullmatch(r"(?:\d{4}\.\d{4,5}|[a-z.\-]+/\d{7})", text):
        return text
    return None


def official_venue(url: str | None) -> str | None:
    if not url:
        return None
    parsed = urlparse(url)
    match = re.search(r"/(?:content/)?(CVPR|ICCV)\d{4}/", parsed.path, re.IGNORECASE)
    if parsed.hostname == "openaccess.thecvf.com" and match and "/papers/" in parsed.path:
        return match.group(1).upper()
    if parsed.hostname in {"ecva.net", "www.ecva.net"} and "/papers/eccv_" in parsed.path.lower():
        return "ECCV"
    return None


def venue_label(value: str | None) -> str | None:
    name = (value or "").casefold()
    if re.search(r"\b(workshops?|cvprw|iccvw|eccvw|companion|adjunct|findings|tutorials?)\b", name):
        return None
    for label, long_name in (
        ("CVPR", "conference on computer vision and pattern recognition"),
        ("ICCV", "international conference on computer vision"),
        ("ECCV", "european conference on computer vision"),
    ):
        if re.search(rf"\b{label.casefold()}\b", name) or long_name in name:
            return label
    return None


def arxiv_bounds(window) -> tuple[str, str]:
    zone = ZoneInfo(window.zone)
    start = datetime.combine(date.fromisoformat(window.start), time.min, zone)
    end = datetime.combine(date.fromisoformat(window.end), time(23, 59), zone)
    try:
        return tuple(day.astimezone(timezone.utc).strftime("%Y%m%d%H%M") for day in (start, end))
    except OverflowError:
        raise ValueError("scope.from/to：日期与时区转换超出支持范围") from None

@dataclass
class Paper:
    title: str
    authors: list[str]
    abstract: str | None
    date: str | None
    date_basis: str
    kind: str
    venue: str | None
    url: str | None
    source: str
    source_id: str
    doi: str | None = None
    arxiv_id: str | None = None
    official_venue: str | None = None
    official_url: str | None = None
    subjects: list[str] = field(default_factory=list)
    date_note: str | None = None
    conference_end: str | None = None
    date_source_url: str | None = None
    edition_year: int | None = None
    venueid: str | None = None
    pdf_url: str | None = None
    upvotes: int | None = None

    def __post_init__(self):
        self.title = compact(self.title)
        self.authors = [compact(author) for author in self.authors if compact(author)]
        self.url = web_url(self.url)
        self.official_url = web_url(self.official_url)
        self.doi = doi_id(self.doi)
        self.arxiv_id = arxiv_id(self.arxiv_id)

    def node(self) -> dict:
        data = asdict(self)
        data["year"] = int(self.date[:4]) if self.date else self.edition_year
        return data


def render_query(source: str, groups: list[list[str]], window: Window, profile=None) -> str:
    join_and, join_or = (" + ", " | ") if source == "semantic_scholar" else (" AND ", " OR ")
    clauses = []
    for group in groups:
        phrases = []
        for term in group:
            cleaned = re.sub(r'["\\<>\r\n]', " ", term).strip()
            if source == "arxiv":
                phrases.append(f'(ti:"{cleaned}" OR abs:"{cleaned}")')
            else:
                phrases.append(f'"{cleaned}"')
        clauses.append("(" + join_or.join(phrases) + ")")
    if source == "arxiv":
        categories = (profile or SearchProfile()).arxiv_categories
        if categories:
            clauses.append("(" + " OR ".join(f"cat:{category}" for category in categories) + ")")
        start, end = arxiv_bounds(window)
        clauses.append(f"submittedDate:[{start} TO {end}]")
    return join_and.join(clauses)


def query_plan(window: Window, config: dict, sources, profile=None) -> list[dict]:
    return [
        new_job(source, f"dimension.{item['id']}", [item["terms"]], window, profile)
        for item in config["dimensions"]
        for source in sources
    ]


def new_job(source: str, name: str, groups: list[list[str]], window: Window, profile=None) -> dict:
    identifier = f"{source}/{name}/{window.start}/{window.end}"
    return {
        "id": identifier, "name": name, "source": source, "groups": groups,
        "window": asdict(window), "query": render_query(source, groups, window, profile),
        "profile": asdict(profile or SearchProfile()),
        "cursor": None, "status": "pending", "pages": 0,
    }


def domain_matches(subjects, title, abstract, groups, profile=None) -> bool:
    content = " " + normalized(f"{title} {abstract or ''}") + " "
    terms_match = all(any(f" {normalized(term)} " in content for term in group) for group in groups)
    words = (profile or SearchProfile()).domain_words
    domain = " ".join([*subjects, title, abstract or ""]).casefold()
    return terms_match and (not words or any(word.casefold() in domain for word in words))


