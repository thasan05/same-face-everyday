"""TDD tests for chronology validation engine and manual override preservation."""

from datetime import date
import pytest

from parsers.caption_parser import parse_caption
from parsers.chronology import (
    ChronologyRecordInput,
    DateOverride,
    validate_chronology,
)


def _record(media_id: str, caption: str | None, published_at: str = "2026-01-01T00:00:00") -> ChronologyRecordInput:
    return ChronologyRecordInput(
        media_id=media_id,
        source_filename=f"media/posts/{media_id}.jpg",
        original_caption=caption,
        published_at_raw=published_at,
        parsed=parse_caption(caption, project_start_date=date(2026, 1, 1)),
    )


def test_verifies_contiguous_chronology_across_year_rollover():
    records = [
        _record("1", "Day 364, December 30."),
        _record("2", "Day 365, December 31."),
        _record("3", "Day 366, January 1."),
        _record("4", "Day 367, January 2."),
    ]
    report = validate_chronology(
        records,
        project_start_date=date(2026, 1, 1),
        min_expected_day=364,
        max_expected_day=367,
    )

    assert report.missing_days == []
    assert report.duplicate_days == {}
    assert report.warnings == []
    assert [r.effective_day_number for r in report.records] == [364, 365, 366, 367]
    assert [r.effective_capture_date for r in report.records] == [
        date(2026, 12, 30),
        date(2026, 12, 31),
        date(2027, 1, 1),
        date(2027, 1, 2),
    ]
    assert all(r.verification_status == "verified" for r in report.records)


def test_detects_day_288_duplicate_conflict_and_missing_day_298_without_silent_renumbering():
    records = [
        _record("287", "Day 287, October 14."),
        _record("288a", "Day 288, October 15."),
        _record("289", "Day 289, October 16."),
        _record("297", "Day 297, October 24."),
        _record("298_typo", "Day 288, October 25."),
        _record("299", "Day 299, October 26."),
    ]
    report = validate_chronology(
        records,
        project_start_date=date(2026, 1, 1),
        min_expected_day=287,
        max_expected_day=299,
    )

    # Both Day 288 photos must be preserved!
    day_288_records = [r for r in report.records if r.effective_day_number == 288]
    assert len(day_288_records) == 2
    assert {r.media_id for r in day_288_records} == {"288a", "298_typo"}
    assert all(r.verification_status == "conflict" for r in day_288_records)

    # Original captions must remain untouched
    typo_rec = next(r for r in report.records if r.media_id == "298_typo")
    assert typo_rec.original_caption == "Day 288, October 25."
    assert typo_rec.effective_day_number == 288  # Never silently renumbered

    warning_types = {w.warning_type for w in report.warnings}
    assert "duplicate_day_number" in warning_types
    assert "conflicting_project_date" in warning_types
    assert "missing_day_number" in warning_types
    assert "possible_incorrect_numbering" in warning_types
    assert 298 in report.missing_days

    suggestion = next(w for w in report.warnings if w.warning_type == "possible_incorrect_numbering")
    assert suggestion.media_id == "298_typo"
    assert suggestion.suggested_day_number == 298


def test_detects_date_typo_and_multiple_photos_same_date():
    records = [
        _record("246", "Day 246, September 03."),
        _record("276", "Day 276, September 03."),
    ]
    report = validate_chronology(
        records,
        project_start_date=date(2026, 1, 1),
        min_expected_day=246,
        max_expected_day=246,
    )

    warning_types = {w.warning_type for w in report.warnings}
    assert "conflicting_project_date" in warning_types
    assert "multiple_photos_same_date" in warning_types

    rec_276 = next(r for r in report.records if r.media_id == "276")
    assert rec_276.verification_status == "conflict"
    assert rec_276.expected_capture_date == date(2026, 10, 3)


def test_manual_override_resolves_conflict_while_preserving_original_caption_and_audit():
    records = [
        _record("288a", "Day 288, October 15."),
        _record("298_typo", "Day 288, October 25."),
    ]
    overrides = {
        "298_typo": DateOverride(
            media_id="298_typo",
            corrected_day_number=298,
            corrected_capture_date=date(2026, 10, 25),
            reason="Caption had typo Day 288 instead of Day 298",
            resolved_by="owner",
        )
    }

    report = validate_chronology(
        records,
        project_start_date=date(2026, 1, 1),
        min_expected_day=288,
        max_expected_day=288,
        overrides=overrides,
    )

    resolved = next(r for r in report.records if r.media_id == "298_typo")
    assert resolved.original_caption == "Day 288, October 25."
    assert resolved.effective_day_number == 298
    assert resolved.effective_capture_date == date(2026, 10, 25)
    assert resolved.verification_status == "verified"
    assert resolved.override_applied is not None
    assert resolved.override_applied.reason == "Caption had typo Day 288 instead of Day 298"
    assert report.duplicate_days == {}


def test_flags_missing_unrecognized_and_invalid_captions():
    records = [
        _record("1", None),
        _record("2", "Just hanging out"),
        _record("3", "Day 60, Feb 30."),
    ]
    report = validate_chronology(
        records,
        project_start_date=date(2026, 1, 1),
        min_expected_day=1,
        max_expected_day=3,
    )

    warning_types = {w.warning_type for w in report.warnings}
    assert "missing_caption" in warning_types
    assert "unrecognized_caption" in warning_types
    assert "invalid_calendar_date" in warning_types
    assert all(r.verification_status == "needs_review" for r in report.records)
