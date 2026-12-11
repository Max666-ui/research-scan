"""Parse the public HF Daily Papers feed as a paper-discovery source."""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime
from zoneinfo import ZoneInfo

from _shared.http import SourceError

from .domain import Paper, Window, arxiv_id, compact, normalized
from .sources import Page


@dataclass
class DailySnapshot:
    """Run-local bibliographic metadata without the upstream response envelope."""

    records: list[Paper]
    upstream_total: int
    malformed: int

    @classmethod
    def from_response(cls, body, zone):
        if not isinstance(body, list):
            raise SourceError("huggingface.co 返回了无效的 Daily Papers 数组")
        records = [record for item in body if (record := hf_daily_record(item, zone=zone)) is not None]
        return cls(records, len(body), len(body) - len(records))

    @classmethod
    def from_payload(cls, value):
        return cls([Paper(**record) for record in value["records"]], value["upstream_total"], value["malformed"])


def _publication_day(item: dict, paper: dict, zone: str) -> tuple[str | None, str]:
    dates = (
        ("publishedAt", paper.get("publishedAt")),
        ("publishedAt", item.get("publishedAt")),
        ("submittedOnDailyAt", paper.get("submittedOnDailyAt")),
        ("submittedOnDailyAt", item.get("submittedOnDailyAt")),
    )
    for field, value in dates:
        if not isinstance(value, str):
            continue
        try:
            timestamp = datetime.fromisoformat(value.strip())
            if timestamp.tzinfo is not None:
                timestamp = timestamp.astimezone(ZoneInfo(zone))
        except (ValueError, OverflowError):
            continue
        return timestamp.date().isoformat(), f"hf_daily:{field}"
    return None, "hf_daily:unknown"


def hf_daily_record(item: object, *, zone: str = "Asia/Shanghai") -> Paper | None:
    if not isinstance(item, dict):
        return None
    nested = item.get("paper")
    paper = nested if isinstance(nested, dict) else {}
    title = paper.get("title") or item.get("title")
    raw_id = paper.get("id") or item.get("id")
    if not isinstance(title, str) or not title.strip() or not isinstance(raw_id, str):
        return None
    identifier = arxiv_id(raw_id)
    # Daily Papers supplies an ID, so a URL or other identifier form is not a feed identity.
    if not identifier or re.sub(r"v[1-9]\d*$", "", raw_id.strip().lower()) != identifier:
        return None

    authors = paper.get("authors") or item.get("authors")
    names = [author.get("name") if isinstance(author, dict) else author
             for author in authors] if isinstance(authors, list) else []
    summary = paper.get("summary") or item.get("summary")
    date, date_basis = _publication_day(item, paper, zone)
    votes = item.get("upvotes")
    if type(votes) is not int:
        votes = paper.get("upvotes")
    return Paper(
        title=title, authors=[name for name in names if isinstance(name, str)],
        abstract=(compact(summary) or None) if isinstance(summary, str) else None,
        date=date, date_basis=date_basis, kind="preprint", venue="Hugging Face Daily Papers",
        url=f"https://huggingface.co/papers/{identifier}", source="hf_daily_papers",
        source_id=identifier, arxiv_id=identifier, upvotes=votes if type(votes) is int else None,
    )


def hf_daily_page(snapshot: DailySnapshot, window: Window, groups: list[list[str]], limit: int) -> Page:
    records = [record for record in snapshot.records if window.contains(record.date) is not False]
    terms = {normalized(term) for group in groups for term in group}
    terms.discard("")

    def term_hits(record):
        fields = (normalized(record.title), normalized(record.abstract or ""))
        return sum(any(term in field for field in fields) for term in terms)

    records.sort(key=term_hits, reverse=True)
    issue = "HF Daily 结果被截断" if len(records) > limit else None
    notes = ([f"HF Daily 跳过 {snapshot.malformed} 条缺少有效 arXiv ID 或题名的记录"]
             if snapshot.malformed else [])
    return Page(records[:limit], issue=issue, upstream_total=snapshot.upstream_total, notes=notes)
