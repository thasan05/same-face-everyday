"""TDD tests for caption_parser.

Each test targets a specific caption format, edge case, or failure mode.
"""

from datetime import date
import pytest

from parsers.caption_parser import PARSER_VERSION, ParsedCaption, parse_caption


@pytest.mark.parametrize(
    "caption,expected_day,expected_month,expected_dom,expected_year,expected_date,expected_format",
    [
        # Format A: Day-first standard variants from real export and spec
        ("Day 01, Jan 01.", 1, 1, 1, None, date(2026, 1, 1), "day_first"),
        ("Day 326, November 22.", 326, 11, 22, None, date(2026, 11, 22), "day_first"),
        ("Day 72 — March 13.", 72, 3, 13, None, date(2026, 3, 13), "day_first"),
        ("Day 72 - Mar 13", 72, 3, 13, None, date(2026, 3, 13), "day_first"),
        ("Day 72 | Sept. 03.", 72, 9, 3, None, date(2026, 9, 3), "day_first"),
        ("  day   15 ,  feb   15  ", 15, 2, 15, None, date(2026, 2, 15), "day_first"),
        ("Day 366, Jan 01.", 366, 1, 1, None, date(2027, 1, 1), "day_first"),
        ("Day 366, January 1, 2027.", 366, 1, 1, 2027, date(2027, 1, 1), "day_first"),
        # Format B: Date-first standard variants from real export and spec
        ("March 13, Day 72.", 72, 3, 13, None, date(2026, 3, 13), "date_first"),
        ("March 13, 2026, Day 72.", 72, 3, 13, 2026, date(2026, 3, 13), "date_first"),
        ("March 13 | Day 72.", 72, 3, 13, None, date(2026, 3, 13), "date_first"),
        ("March 13 — Day 72.", 72, 3, 13, None, date(2026, 3, 13), "date_first"),
        ("Jan 02, Day 02.", 2, 1, 2, None, date(2026, 1, 2), "date_first"),
        ("Jan 12, Day 12", 12, 1, 12, None, date(2026, 1, 12), "date_first"),
        ("Feb 26, Day 57.", 57, 2, 26, None, date(2026, 2, 26), "date_first"),
        ("January 1, 2027 | Day 366.", 366, 1, 1, 2027, date(2027, 1, 1), "date_first"),
    ],
)
def test_parses_day_first_and_date_first_formats(
    caption,
    expected_day,
    expected_month,
    expected_dom,
    expected_year,
    expected_date,
    expected_format,
):
    result = parse_caption(caption, project_start_date=date(2026, 1, 1))

    assert isinstance(result, ParsedCaption)
    assert result.original_caption == caption
    assert result.day_number == expected_day
    assert result.caption_month == expected_month
    assert result.caption_day == expected_dom
    assert result.caption_year == expected_year
    assert result.normalized_capture_date == expected_date
    assert result.parsing_status == "parsed"
    assert result.parsing_confidence == pytest.approx(1.0)
    assert result.detected_format == expected_format
    assert result.parser_version == PARSER_VERSION


def test_preserves_original_caption_and_captures_trailing_note():
    caption = "Day 10, Jan 10, Today is my birthday 😂"
    result = parse_caption(caption, project_start_date=date(2026, 1, 1))

    assert result.original_caption == caption
    assert result.day_number == 10
    assert result.caption_month == 1
    assert result.caption_day == 10
    assert result.normalized_capture_date == date(2026, 1, 10)
    assert result.parsing_status == "parsed"
    assert result.parsing_confidence >= 0.85
    assert result.extra_text == "Today is my birthday 😂"


def test_parses_multiline_caption_with_note():
    caption = "Day 72, March 13, 2026.\nLate evening portrait."
    result = parse_caption(caption, project_start_date=date(2026, 1, 1))

    assert result.original_caption == caption
    assert result.day_number == 72
    assert result.caption_year == 2026
    assert result.normalized_capture_date == date(2026, 3, 13)
    assert result.extra_text == "Late evening portrait."


def test_handles_year_boundary_mismatch_without_silent_rewrite():
    # Day 365 is 2026-12-31, but caption says Jan 01 -> resolves closest Jan 01 (2027-01-01)
    result = parse_caption("Day 365, Jan 01.", project_start_date=date(2026, 1, 1))

    assert result.day_number == 365
    assert result.normalized_capture_date == date(2027, 1, 1)
    assert result.parsing_status == "parsed"


def test_rejects_invalid_calendar_date_like_feb_30():
    result = parse_caption("Day 60, Feb 30.", project_start_date=date(2026, 1, 1))

    assert result.day_number == 60
    assert result.caption_month == 2
    assert result.caption_day == 30
    assert result.normalized_capture_date is None
    assert result.parsing_status == "invalid_date"
    assert result.parsing_confidence == 0.0


def test_rejects_feb_29_in_non_leap_year():
    result = parse_caption("Day 60, Feb 29.", project_start_date=date(2026, 1, 1))

    assert result.day_number == 60
    assert result.normalized_capture_date is None
    assert result.parsing_status == "invalid_date"


def test_accepts_feb_29_in_leap_year_2028():
    # 2026 (365) + 2027 (365) + Jan (31) + Feb 29 (29) = Day 790
    result = parse_caption("Day 790, Feb 29.", project_start_date=date(2026, 1, 1))

    assert result.day_number == 790
    assert result.normalized_capture_date == date(2028, 2, 29)
    assert result.parsing_status == "parsed"


@pytest.mark.parametrize("caption", [None, "", "   \t\n "])
def test_flags_missing_caption(caption):
    result = parse_caption(caption, project_start_date=date(2026, 1, 1))

    assert result.parsing_status == "missing_caption"
    assert result.day_number is None
    assert result.normalized_capture_date is None
    assert result.parsing_confidence == 0.0


def test_flags_unrecognized_caption():
    caption = "So that you can text me 🤷‍♂️"
    result = parse_caption(caption, project_start_date=date(2026, 1, 1))

    assert result.original_caption == caption
    assert result.parsing_status == "unrecognized"
    assert result.day_number is None
    assert result.normalized_capture_date is None
    assert result.parsing_confidence == 0.0


def test_flags_partial_day_only_caption():
    result = parse_caption("Day 42", project_start_date=date(2026, 1, 1))

    assert result.day_number == 42
    assert result.normalized_capture_date is None
    assert result.parsing_status == "partial_day_only"
    assert 0.0 < result.parsing_confidence < 1.0


def test_flags_partial_date_only_caption():
    result = parse_caption("November 22.", project_start_date=date(2026, 1, 1))

    assert result.day_number is None
    assert result.caption_month == 11
    assert result.caption_day == 22
    assert result.parsing_status == "partial_date_only"
    assert 0.0 < result.parsing_confidence < 1.0
