"""Chronology validation engine and non-destructive manual override support.

Supports continuous day numbering across multiple calendar years, detects gaps,
duplicates, conflicting dates, invalid dates, missing/unrecognized captions, and
multiple photos on the same date without ever silently altering original captions.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, timedelta

from parsers.caption_parser import ParsedCaption


@dataclass(frozen=True)
class DateOverride:
    """Manual administrative correction preserved separately from original captions."""

    media_id: str
    corrected_day_number: int | None = None
    corrected_capture_date: date | None = None
    corrected_caption: str | None = None
    reason: str = ""
    resolved_by: str = "admin"
    resolved_at: str | None = None


@dataclass(frozen=True)
class ChronologyRecordInput:
    """Normalized post record supplied to chronology validation."""

    media_id: str
    source_filename: str
    original_caption: str | None
    published_at_raw: str | None
    parsed: ParsedCaption


@dataclass(frozen=True)
class ChronologyWarning:
    """Structured chronology anomaly requiring review or confirmation."""

    warning_type: str
    severity: str
    message: str
    media_id: str | None = None
    day_number: int | None = None
    caption_date: str | None = None
    expected_date: str | None = None
    suggested_day_number: int | None = None


@dataclass
class EvaluatedChronologyRecord:
    """Validation result for a single photograph record."""

    media_id: str
    source_filename: str
    original_caption: str | None
    published_at_raw: str | None
    parsed: ParsedCaption
    effective_day_number: int | None
    effective_capture_date: date | None
    expected_capture_date: date | None
    verification_status: str
    warning_codes: list[str] = field(default_factory=list)
    override_applied: DateOverride | None = None


@dataclass
class ChronologyReport:
    """Aggregate chronology validation output across an archive snapshot."""

    project_start_date: date
    min_day: int | None
    max_day: int | None
    records: list[EvaluatedChronologyRecord]
    missing_days: list[int]
    duplicate_days: dict[int, list[str]]
    multiple_photos_same_date: dict[str, list[str]]
    warnings: list[ChronologyWarning]
    verified_count: int
    conflict_count: int
    needs_review_count: int


def _expected_date_for_day(project_start_date: date, day_number: int) -> date:
    return project_start_date + timedelta(days=day_number - 1)


def _expected_day_for_date(project_start_date: date, target_date: date) -> int:
    return (target_date - project_start_date).days + 1


def validate_chronology(
    records: list[ChronologyRecordInput],
    project_start_date: date = date(2026, 1, 1),
    overrides: dict[str, DateOverride] | None = None,
    min_expected_day: int | None = 1,
    max_expected_day: int | None = None,
) -> ChronologyReport:
    """Validate project chronology without silently renumbering or overwriting captions."""
    override_map = overrides or {}
    evaluated: list[EvaluatedChronologyRecord] = []
    warnings: list[ChronologyWarning] = []

    day_groups: dict[int, list[EvaluatedChronologyRecord]] = defaultdict(list)
    date_groups: dict[date, list[EvaluatedChronologyRecord]] = defaultdict(list)

    for rec in records:
        ov = override_map.get(rec.media_id)
        eff_day = ov.corrected_day_number if (ov and ov.corrected_day_number is not None) else rec.parsed.day_number
        eff_date = (
            ov.corrected_capture_date
            if (ov and ov.corrected_capture_date is not None)
            else rec.parsed.normalized_capture_date
        )
        exp_date = _expected_date_for_day(project_start_date, eff_day) if eff_day and eff_day >= 1 else None

        ev = EvaluatedChronologyRecord(
            media_id=rec.media_id,
            source_filename=rec.source_filename,
            original_caption=rec.original_caption,
            published_at_raw=rec.published_at_raw,
            parsed=rec.parsed,
            effective_day_number=eff_day,
            effective_capture_date=eff_date,
            expected_capture_date=exp_date,
            verification_status="verified",
            override_applied=ov,
        )

        # Parse failures that were not manually resolved by a complete override
        has_complete_override = ov is not None and eff_day is not None and eff_date is not None
        if not has_complete_override:
            status = rec.parsed.parsing_status
            if status == "missing_caption":
                ev.verification_status = "needs_review"
                ev.warning_codes.append("missing_caption")
                warnings.append(
                    ChronologyWarning(
                        warning_type="missing_caption",
                        severity="error",
                        message=f"Missing caption on {rec.source_filename}.",
                        media_id=rec.media_id,
                    )
                )
            elif status in ("unrecognized", "partial_day_only", "partial_date_only"):
                ev.verification_status = "needs_review"
                ev.warning_codes.append("unrecognized_caption")
                warnings.append(
                    ChronologyWarning(
                        warning_type="unrecognized_caption",
                        severity="error",
                        message=f"Caption format not fully recognized ({status}): {rec.original_caption!r}",
                        media_id=rec.media_id,
                        day_number=eff_day,
                    )
                )
            elif status == "invalid_date":
                ev.verification_status = "needs_review"
                ev.warning_codes.append("invalid_calendar_date")
                warnings.append(
                    ChronologyWarning(
                        warning_type="invalid_calendar_date",
                        severity="error",
                        message=f"Invalid calendar date in caption: {rec.original_caption!r}",
                        media_id=rec.media_id,
                        day_number=eff_day,
                    )
                )
            elif status == "invalid_day_number":
                ev.verification_status = "needs_review"
                ev.warning_codes.append("unexpected_sequence_gap")
                warnings.append(
                    ChronologyWarning(
                        warning_type="unexpected_sequence_gap",
                        severity="error",
                        message=f"Invalid day number ({eff_day}) in caption: {rec.original_caption!r}",
                        media_id=rec.media_id,
                        day_number=eff_day,
                    )
                )

        if eff_day is not None and eff_day >= 1:
            day_groups[eff_day].append(ev)
        if eff_date is not None:
            date_groups[eff_date].append(ev)

        if eff_day is not None and eff_date is not None and exp_date is not None and eff_date != exp_date:
            ev.verification_status = "conflict"
            ev.warning_codes.append("conflicting_project_date")
            warnings.append(
                ChronologyWarning(
                    warning_type="conflicting_project_date",
                    severity="warning",
                    message=(
                        f"Day {eff_day} caption date {eff_date.isoformat()} disagrees with "
                        f"expected date {exp_date.isoformat()} (caption: {rec.original_caption!r})."
                    ),
                    media_id=rec.media_id,
                    day_number=eff_day,
                    caption_date=eff_date.isoformat(),
                    expected_date=exp_date.isoformat(),
                )
            )

        evaluated.append(ev)

    # Identify sequence span and missing days
    present_days = sorted(day_groups.keys())
    min_day = present_days[0] if present_days else None
    max_day = present_days[-1] if present_days else None

    span_start = min_expected_day if min_expected_day is not None else min_day
    span_end = max_expected_day if max_expected_day is not None else max_day

    missing_days: list[int] = []
    if span_start is not None and span_end is not None and span_end >= span_start:
        missing_days = [d for d in range(span_start, span_end + 1) if d not in day_groups]

    missing_days_set = set(missing_days)
    for d in missing_days:
        exp = _expected_date_for_day(project_start_date, d)
        warnings.append(
            ChronologyWarning(
                warning_type="missing_day_number",
                severity="warning",
                message=f"Missing photograph for Day {d} (expected {exp.isoformat()}).",
                day_number=d,
                expected_date=exp.isoformat(),
            )
        )

    # Flag possible incorrect numbering where caption date points to a missing day
    for ev in evaluated:
        if (
            "conflicting_project_date" in ev.warning_codes
            and ev.effective_capture_date is not None
            and ev.effective_day_number is not None
        ):
            implied_day = _expected_day_for_date(project_start_date, ev.effective_capture_date)
            if implied_day >= 1 and implied_day in missing_days_set:
                ev.warning_codes.append("possible_incorrect_numbering")
                warnings.append(
                    ChronologyWarning(
                        warning_type="possible_incorrect_numbering",
                        severity="warning",
                        message=(
                            f"Media {ev.media_id} is labeled Day {ev.effective_day_number} with date "
                            f"{ev.effective_capture_date.isoformat()}, which corresponds to missing Day {implied_day}."
                        ),
                        media_id=ev.media_id,
                        day_number=ev.effective_day_number,
                        caption_date=ev.effective_capture_date.isoformat(),
                        expected_date=ev.expected_capture_date.isoformat() if ev.expected_capture_date else None,
                        suggested_day_number=implied_day,
                    )
                )

    # Duplicate day numbers
    duplicate_days: dict[int, list[str]] = {}
    for d, group in sorted(day_groups.items()):
        if len(group) > 1:
            duplicate_days[d] = [g.media_id for g in group]
            for g in group:
                if g.verification_status != "needs_review":
                    g.verification_status = "conflict"
                g.warning_codes.append("duplicate_day_number")
            warnings.append(
                ChronologyWarning(
                    warning_type="duplicate_day_number",
                    severity="error",
                    message=f"Day {d} has {len(group)} photographs: {', '.join(g.media_id for g in group)}.",
                    day_number=d,
                )
            )

    # Multiple photos on the same effective date
    multi_date: dict[str, list[str]] = {}
    for dt, group in sorted(date_groups.items()):
        if len(group) > 1:
            iso = dt.isoformat()
            multi_date[iso] = [g.media_id for g in group]
            for g in group:
                if g.verification_status != "needs_review":
                    g.verification_status = "conflict"
                g.warning_codes.append("multiple_photos_same_date")
            warnings.append(
                ChronologyWarning(
                    warning_type="multiple_photos_same_date",
                    severity="warning",
                    message=f"Multiple photographs ({len(group)}) share capture date {iso}: {', '.join(g.media_id for g in group)}.",
                    caption_date=iso,
                )
            )

    evaluated.sort(
        key=lambda r: (
            r.effective_day_number if r.effective_day_number is not None else 10**9,
            r.effective_capture_date if r.effective_capture_date is not None else date.max,
            r.media_id,
        )
    )

    verified_count = sum(1 for r in evaluated if r.verification_status == "verified")
    conflict_count = sum(1 for r in evaluated if r.verification_status == "conflict")
    needs_review_count = sum(1 for r in evaluated if r.verification_status == "needs_review")

    return ChronologyReport(
        project_start_date=project_start_date,
        min_day=min_day,
        max_day=max_day,
        records=evaluated,
        missing_days=missing_days,
        duplicate_days=duplicate_days,
        multiple_photos_same_date=multi_date,
        warnings=warnings,
        verified_count=verified_count,
        conflict_count=conflict_count,
        needs_review_count=needs_review_count,
    )
