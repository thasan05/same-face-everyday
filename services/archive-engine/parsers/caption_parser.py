"""Robust caption parser for SAME.FACE.EVERYDAY Instagram captions.

Supports both Day-first ("Day 326, November 22.") and Date-first ("March 13, Day 72.")
caption orderings across month abbreviations, punctuation variants, capitalization,
extra trailing commentary, and multi-year rollovers. Never mutates original_caption.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta
import re

PARSER_VERSION = "1.0.0"

MONTH_MAP: dict[str, int] = {
    "jan": 1,
    "january": 1,
    "feb": 2,
    "february": 2,
    "mar": 3,
    "march": 3,
    "apr": 4,
    "april": 4,
    "may": 5,
    "jun": 6,
    "june": 6,
    "jul": 7,
    "july": 7,
    "aug": 8,
    "august": 8,
    "sep": 9,
    "sept": 9,
    "september": 9,
    "oct": 10,
    "october": 10,
    "nov": 11,
    "november": 11,
    "dec": 12,
    "december": 12,
}

_SEP = r"(?:\s*[,—–\-|:;]\s*|\s+)"
_BOUNDARY = r"(?=$|[\s.,—–\-|:;!?)])"

_DAY_FIRST_RE = re.compile(
    rf"^\s*day\s*#?\s*(?P<day>\d+){_SEP}"
    rf"(?P<month>[A-Za-z]+)\.?\s+(?P<dom>\d{{1,2}})(?:st|nd|rd|th)?{_BOUNDARY}"
    rf"(?:\s*,?\s*(?P<year>(?:19|20)\d{{2}}){_BOUNDARY})?"
    rf"(?P<rest>.*)$",
    re.IGNORECASE | re.DOTALL,
)

_DATE_FIRST_RE = re.compile(
    rf"^\s*(?P<month>[A-Za-z]+)\.?\s+(?P<dom>\d{{1,2}})(?:st|nd|rd|th)?{_BOUNDARY}"
    rf"(?:\s*,?\s*(?P<year>(?:19|20)\d{{2}}){_BOUNDARY})?"
    rf"{_SEP}day\s*#?\s*(?P<day>\d+){_BOUNDARY}"
    rf"(?P<rest>.*)$",
    re.IGNORECASE | re.DOTALL,
)

_DAY_ONLY_RE = re.compile(
    rf"^\s*day\s*#?\s*(?P<day>\d+){_BOUNDARY}(?P<rest>.*)$",
    re.IGNORECASE | re.DOTALL,
)

_DATE_ONLY_RE = re.compile(
    rf"^\s*(?P<month>[A-Za-z]+)\.?\s+(?P<dom>\d{{1,2}})(?:st|nd|rd|th)?{_BOUNDARY}"
    rf"(?:\s*,?\s*(?P<year>(?:19|20)\d{{2}}){_BOUNDARY})?"
    rf"(?P<rest>.*)$",
    re.IGNORECASE | re.DOTALL,
)


@dataclass(frozen=True)
class ParsedCaption:
    """Structured result from parsing an Instagram post caption."""

    original_caption: str
    day_number: int | None
    caption_month: int | None
    caption_day: int | None
    caption_year: int | None
    normalized_capture_date: date | None
    parsing_status: str
    parsing_confidence: float
    parser_version: str = PARSER_VERSION
    detected_format: str | None = None
    extra_text: str | None = None


def _clean_extra_text(raw_rest: str) -> str | None:
    cleaned = raw_rest.strip().lstrip(".,—–-|:;!?").strip()
    return cleaned if cleaned else None


def _resolve_date(
    month: int,
    dom: int,
    explicit_year: int | None,
    day_number: int | None,
    project_start_date: date,
) -> date | None:
    if explicit_year is not None:
        try:
            return date(explicit_year, month, dom)
        except ValueError:
            return None

    if day_number is not None and day_number >= 1:
        expected_date = project_start_date + timedelta(days=day_number - 1)
    else:
        expected_date = project_start_date

    # Choose the closest valid calendar year within half a year of expected_date
    # so boundary typos (e.g., Day 365 saying Jan 01) stay semantically accurate
    # while Feb 29 in non-leap years is still caught as invalid.
    candidates: list[date] = []
    for yr in (expected_date.year - 1, expected_date.year, expected_date.year + 1):
        try:
            cand = date(yr, month, dom)
            candidates.append(cand)
        except ValueError:
            continue

    if not candidates:
        return None

    near = [c for c in candidates if abs((c - expected_date).days) <= 183]
    if near:
        return min(near, key=lambda c: abs((c - expected_date).days))

    try:
        return date(expected_date.year, month, dom)
    except ValueError:
        return None


def parse_caption(
    caption: str | None,
    project_start_date: date = date(2026, 1, 1),
) -> ParsedCaption:
    """Parse an Instagram caption without mutating or discarding the original text."""
    if caption is None or not caption.strip():
        return ParsedCaption(
            original_caption="" if caption is None else caption,
            day_number=None,
            caption_month=None,
            caption_day=None,
            caption_year=None,
            normalized_capture_date=None,
            parsing_status="missing_caption",
            parsing_confidence=0.0,
        )

    for fmt, pattern in (("day_first", _DAY_FIRST_RE), ("date_first", _DATE_FIRST_RE)):
        match = pattern.match(caption)
        if not match:
            continue
        month_num = MONTH_MAP.get(match.group("month").lower())
        if month_num is None:
            continue

        day_num = int(match.group("day"))
        dom = int(match.group("dom"))
        explicit_year = int(match.group("year")) if match.group("year") else None
        extra_text = _clean_extra_text(match.group("rest"))

        if day_num < 1:
            return ParsedCaption(
                original_caption=caption,
                day_number=day_num,
                caption_month=month_num,
                caption_day=dom,
                caption_year=explicit_year,
                normalized_capture_date=None,
                parsing_status="invalid_day_number",
                parsing_confidence=0.0,
                detected_format=fmt,
                extra_text=extra_text,
            )

        resolved = _resolve_date(month_num, dom, explicit_year, day_num, project_start_date)
        if resolved is None:
            return ParsedCaption(
                original_caption=caption,
                day_number=day_num,
                caption_month=month_num,
                caption_day=dom,
                caption_year=explicit_year,
                normalized_capture_date=None,
                parsing_status="invalid_date",
                parsing_confidence=0.0,
                detected_format=fmt,
                extra_text=extra_text,
            )

        confidence = 0.95 if extra_text else 1.0
        return ParsedCaption(
            original_caption=caption,
            day_number=day_num,
            caption_month=month_num,
            caption_day=dom,
            caption_year=explicit_year,
            normalized_capture_date=resolved,
            parsing_status="parsed",
            parsing_confidence=confidence,
            detected_format=fmt,
            extra_text=extra_text,
        )

    day_only = _DAY_ONLY_RE.match(caption)
    if day_only:
        day_num = int(day_only.group("day"))
        if day_num >= 1:
            return ParsedCaption(
                original_caption=caption,
                day_number=day_num,
                caption_month=None,
                caption_day=None,
                caption_year=None,
                normalized_capture_date=None,
                parsing_status="partial_day_only",
                parsing_confidence=0.5,
                detected_format="day_only",
                extra_text=_clean_extra_text(day_only.group("rest")),
            )

    date_only = _DATE_ONLY_RE.match(caption)
    if date_only:
        month_num = MONTH_MAP.get(date_only.group("month").lower())
        if month_num is not None:
            dom = int(date_only.group("dom"))
            explicit_year = int(date_only.group("year")) if date_only.group("year") else None
            resolved = _resolve_date(month_num, dom, explicit_year, None, project_start_date)
            status = "partial_date_only" if resolved is not None else "invalid_date"
            conf = 0.5 if resolved is not None else 0.0
            return ParsedCaption(
                original_caption=caption,
                day_number=None,
                caption_month=month_num,
                caption_day=dom,
                caption_year=explicit_year,
                normalized_capture_date=resolved,
                parsing_status=status,
                parsing_confidence=conf,
                detected_format="date_only",
                extra_text=_clean_extra_text(date_only.group("rest")),
            )

    return ParsedCaption(
        original_caption=caption,
        day_number=None,
        caption_month=None,
        caption_day=None,
        caption_year=None,
        normalized_capture_date=None,
        parsing_status="unrecognized",
        parsing_confidence=0.0,
    )
