"""Map public OpenReview search notes to papers and page over raw search hits."""

from __future__ import annotations

import json
import re
from datetime import datetime
from urllib.parse import urlencode, urljoin, urlparse
from zoneinfo import ZoneInfo

from _shared.http import SourceError, result_rows

from .domain import Paper, Window, compact, web_url
from .sources import Page


OPENREVIEW_API = "https://api2.openreview.net/notes/search"
OPENREVIEW_PAGE_SIZE = 100
OPENREVIEW_BASE = "https://openreview.net/"
_VENUE_EXCLUSIONS = ("submitted", "rejected", "withdrawn")
_INVITATION_EXCLUSIONS = {"review", "decision", "comment", "rejected", "withdrawal", "withdrawn"}


def value(content: dict, key: str):
    """Read both API v2 wrapped values and older direct values."""
    entry = content.get(key)
    return entry.get("value") if isinstance(entry, dict) else entry


def _text(entry):
    return compact(entry) if isinstance(entry, str) else ""


def _strings(entry):
    values = entry if isinstance(entry, list) else [entry]
    return [text for value in values if (text := _text(value))]


def _is_submission(note):
    if note.get("replyto"):
        return False
    invitations = _strings(note.get("invitations")) + _strings(note.get("invitation"))
    # Review invitations may live below a Submission path. Only the leaf
    # identifies the note type.
    leaves = [invitation.rstrip("/").rsplit("/", 1)[-1].casefold() for invitation in invitations]
    return any("submission" in leaf for leaf in leaves) and not any(
        _INVITATION_EXCLUSIONS.intersection(re.findall(r"[a-z]+", leaf)) for leaf in leaves
    )


def _date(note, zone):
    for field in ("cdate", "pdate", "mdate"):
        stamp = note.get(field)
        if type(stamp) not in (int, float):
            continue
        try:
            return datetime.fromtimestamp(stamp / 1000, tz=zone).date().isoformat(), f"openreview:{field}"
        except (OverflowError, OSError, ValueError):
            continue
    return None, "openreview:unknown"


def _pdf_url(pdf):
    if not pdf:
        return None
    try:
        url = web_url(urljoin(OPENREVIEW_BASE, pdf))
    except ValueError:
        return None
    if url and urlparse(url).username is None:
        return url
    return None


def openreview_record(note: dict, *, zone: str = "Asia/Shanghai") -> Paper | None:
    if not isinstance(note, dict) or not _is_submission(note):
        return None
    content = note.get("content")
    if not isinstance(content, dict):
        return None
    venue, venueid = (_text(value(content, key)) for key in ("venue", "venueid"))
    if any(status in text.casefold() for text in (venue, venueid) for status in _VENUE_EXCLUSIONS):
        return None
    title = _text(value(content, "title"))
    forum_id = next(
        (identifier for key in ("forum", "id")
         if (identifier := _text(note.get(key))) and re.fullmatch(r"[A-Za-z0-9_.~-]+", identifier)),
        None,
    )
    if not title or not forum_id:
        return None

    day, basis = _date(note, ZoneInfo(zone))
    venue = venue or venueid or "OpenReview"
    return Paper(
        title=title, authors=_strings(value(content, "authors")),
        abstract=_text(value(content, "abstract")) or None, date=day, date_basis=basis,
        kind="conference" if "conference" in venue.casefold() else "paper", venue=venue,
        url=OPENREVIEW_BASE + "forum?" + urlencode({"id": forum_id}),
        source="openreview", source_id=forum_id, doi=_text(value(content, "doi")) or None,
        arxiv_id=_text(value(content, "arxiv")) or _text(value(content, "arxiv_id")) or None,
        subjects=_strings(value(content, "keywords")), venueid=venueid or None,
        pdf_url=_pdf_url(_text(value(content, "pdf"))),
    )


def openreview_notes_page(body, window: Window, offset, venues, max_pages, *, pages=None) -> Page:
    """Use raw result counts for the cursor even when every note is filtered."""
    if isinstance(body, (str, bytes, bytearray)):
        try:
            body = json.loads(body)
        except (ValueError, UnicodeError):
            raise SourceError("api2.openreview.net 返回了无效 JSON") from None
    notes = result_rows(body, "notes", "api2.openreview.net")
    count = body.get("count")
    if type(count) is not int or count < 0:
        raise SourceError("api2.openreview.net 响应缺少有效的结果总数")
    if not notes and offset < count:
        raise SourceError("api2.openreview.net 在结果结束前返回了空页")

    prefixes = tuple(venue.casefold() for venue in venues or ())
    records = []
    for note in notes:
        paper = openreview_record(note, zone=window.zone)
        if not paper or window.contains(paper.date) is False:
            continue
        if prefixes and not any(
            candidate and candidate.casefold().startswith(prefixes) for candidate in (paper.venue, paper.venueid)
        ):
            continue
        records.append(paper)

    next_offset = offset + len(notes)
    pages = offset // OPENREVIEW_PAGE_SIZE if pages is None else pages
    remaining = next_offset < count
    capped = remaining and pages + 1 >= max_pages
    return Page(
        records, next_offset if remaining and not capped else None,
        issue="OpenReview 单查询分页上限" if capped else None,
        excluded_domain=len(notes) - len(records), upstream_total=count,
    )
