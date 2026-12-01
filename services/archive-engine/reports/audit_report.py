"""Audit and chronology report builder for Instagram exports."""

from __future__ import annotations

from collections import Counter
from dataclasses import asdict, dataclass
from datetime import date, timedelta
import json
from pathlib import Path

from importers.instagram_export import LoadedInstagramExport
from parsers.caption_parser import parse_caption
from parsers.chronology import (
    ChronologyRecordInput,
    ChronologyReport,
    DateOverride,
    validate_chronology,
)


@dataclass
class ExportAuditReport:
    """Comprehensive Milestone 1 import audit and chronology validation report."""

    source_path: str
    source_type: str
    source_sha256: str | None
    account_root_prefix: str
    export_metadata_text: str | None
    zip_file_count: int
    total_jpg_count: int
    unique_post_count: int
    unique_post_image_count: int
    posts_1_html_card_count: int
    posts_html_card_count: int
    duplicate_html_references_count: int
    non_post_media: dict[str, list[str]]
    unreferenced_images: list[str]
    parsed_day_count: int
    format_counts: dict[str, int]
    date_coverage: dict[str, object]
    unrecognized_captions: list[dict[str, str]]
    conflicting_dates: list[dict[str, object]]
    html_camera_metadata_post_count: int
    binary_exif_jpg_count: int
    sha256_duplicate_images: dict[str, list[str]]
    dimensions_summary: list[dict[str, object]]
    chronology: ChronologyReport

    def to_dict(self) -> dict[str, object]:
        """Serialize report into JSON-friendly primitives."""
        payload = asdict(self)
        # Convert date objects inside chronology records
        payload["chronology"]["project_start_date"] = self.chronology.project_start_date.isoformat()
        for rec in payload["chronology"]["records"]:
            if rec["effective_capture_date"] is not None:
                rec["effective_capture_date"] = rec["effective_capture_date"].isoformat()
            if rec["expected_capture_date"] is not None:
                rec["expected_capture_date"] = rec["expected_capture_date"].isoformat()
            if rec["parsed"]["normalized_capture_date"] is not None:
                rec["parsed"]["normalized_capture_date"] = rec["parsed"]["normalized_capture_date"].isoformat()
            if rec["override_applied"] and rec["override_applied"]["corrected_capture_date"] is not None:
                rec["override_applied"]["corrected_capture_date"] = (
                    rec["override_applied"]["corrected_capture_date"].isoformat()
                )
        return payload

    def to_markdown(self) -> str:
        """Render a clear human-readable Milestone 1 audit & chronology report."""
        lines = [
            "# SAME.FACE.EVERYDAY — Instagram Export Audit & Chronology Report",
            "",
            "## 1. Export Overview",
            f"- **Source:** `{Path(self.source_path).name}` ({self.source_type})",
            f"- **Source SHA-256:** `{self.source_sha256 or 'N/A (directory)'}`",
            f"- **Account Root:** `{self.account_root_prefix}`",
            f"- **Export Metadata:** {self.export_metadata_text or 'N/A'}",
            f"- **Total Archive Files:** {self.zip_file_count}",
            f"- **Total JPG Files:** {self.total_jpg_count}",
            f"- **Unique Posts Extracted:** {self.unique_post_count}",
            f"- **Unique Post Images:** {self.unique_post_image_count}",
            f"- **HTML Cards (`posts_1.html` / `posts.html`):** {self.posts_1_html_card_count} / {self.posts_html_card_count}",
            f"- **Deduplicated HTML Media References:** {self.duplicate_html_references_count}",
            f"- **Unreferenced Media Files:** {len(self.unreferenced_images)}",
            "",
            "## 2. Non-Post Media Classification",
        ]
        if self.non_post_media:
            for path, sources in sorted(self.non_post_media.items()):
                lines.append(f"- `{path}` — referenced in {', '.join(sources)}")
        else:
            lines.append("- None")

        lines.extend(["", "### Unreferenced Media Files"])
        if self.unreferenced_images:
            for path in self.unreferenced_images:
                lines.append(f"- `{path}`")
        else:
            lines.append("- None")

        lines.extend(
            [
                "",
                "## 3. Caption Parsing Breakdown",
                f"- **Successfully Parsed:** {self.parsed_day_count} / {self.unique_post_count}",
                f"- **Format A (Day-first):** {self.format_counts.get('day_first', 0)}",
                f"- **Format B (Date-first):** {self.format_counts.get('date_first', 0)}",
                f"- **Unrecognized Captions:** {len(self.unrecognized_captions)}",
                "",
                "## 4. Date Coverage & Camera Metadata",
                f"- **Start Date:** {self.date_coverage['start_date']}",
                f"- **End Date:** {self.date_coverage['end_date']}",
                f"- **Expected Days in Span:** {self.date_coverage['expected_days_in_span']}",
                f"- **Covered Unique Dates:** {self.date_coverage['covered_unique_dates']}",
                f"- **Missing Calendar Dates:** {', '.join(self.date_coverage['missing_calendar_dates']) or 'None'}",
                f"- **Binary JPEG EXIF Headers:** {self.binary_exif_jpg_count} / {self.total_jpg_count} (Instagram stripped binary EXIF)",
                f"- **HTML Camera Metadata Tables:** {self.html_camera_metadata_post_count} / {self.unique_post_count} posts",
                f"- **Exact SHA-256 Duplicate Images:** {len(self.sha256_duplicate_images)}",
                "",
                "## 5. Chronology Validation Findings",
                f"- **Verified Records:** {self.chronology.verified_count}",
                f"- **Conflict Records:** {self.chronology.conflict_count}",
                f"- **Needs Review Records:** {self.chronology.needs_review_count}",
                f"- **Missing Day Numbers:** {self.chronology.missing_days or 'None'}",
                f"- **Duplicate Day Numbers:** {self.chronology.duplicate_days or 'None'}",
                "",
                "### Warnings & Conflicts",
            ]
        )

        if self.chronology.warnings:
            for w in self.chronology.warnings:
                lines.append(f"- **[{w.severity.upper()}] `{w.warning_type}`**: {w.message}")
        else:
            lines.append("- None")

        lines.extend(
            [
                "",
                "### Top Image Dimensions",
            ]
        )
        for item in self.dimensions_summary[:10]:
            lines.append(f"- `{item['dimensions']}`: {item['count']} files")

        return "\n".join(lines) + "\n"


def generate_audit_report(
    loaded: LoadedInstagramExport,
    project_start_date: date = date(2026, 1, 1),
    overrides: dict[str, DateOverride] | None = None,
) -> ExportAuditReport:
    """Parse captions, validate chronology, and build a complete export audit report."""
    chron_inputs: list[ChronologyRecordInput] = []
    format_counts: Counter[str] = Counter()
    unrecognized: list[dict[str, str]] = []
    parsed_day_count = 0

    for post in loaded.posts:
        parsed = parse_caption(post.caption, project_start_date=project_start_date)
        if parsed.detected_format:
            format_counts[parsed.detected_format] += 1
        if parsed.parsing_status == "parsed":
            parsed_day_count += 1
        else:
            unrecognized.append(
                {
                    "media_id": post.instagram_media_id,
                    "media_path": post.media_path,
                    "caption": post.caption,
                    "status": parsed.parsing_status,
                }
            )
        chron_inputs.append(
            ChronologyRecordInput(
                media_id=post.instagram_media_id,
                source_filename=post.media_path,
                original_caption=post.caption,
                published_at_raw=post.published_at_raw,
                parsed=parsed,
            )
        )

    chronology = validate_chronology(
        chron_inputs,
        project_start_date=project_start_date,
        overrides=overrides,
        min_expected_day=1,
    )

    conflicting_dates = [
        {
            "media_id": r.media_id,
            "source_filename": r.source_filename,
            "day_number": r.effective_day_number,
            "caption_date": r.effective_capture_date.isoformat() if r.effective_capture_date else None,
            "expected_date": r.expected_capture_date.isoformat() if r.expected_capture_date else None,
            "original_caption": r.original_caption,
        }
        for r in chronology.records
        if "conflicting_project_date" in r.warning_codes
    ]

    # Date coverage across project_start_date .. max expected date
    valid_dates = sorted({r.effective_capture_date for r in chronology.records if r.effective_capture_date})
    expected_end_date = (
        project_start_date + timedelta(days=(chronology.max_day - 1))
        if chronology.max_day
        else project_start_date
    )
    span_days = (expected_end_date - project_start_date).days + 1 if chronology.max_day else 0
    covered_set = set(valid_dates)
    missing_cal_dates = [
        (project_start_date + timedelta(days=offset)).isoformat()
        for offset in range(span_days)
        if (project_start_date + timedelta(days=offset)) not in covered_set
    ]

    # Duplicate SHA-256 across all media in inventory
    by_sha: dict[str, list[str]] = {}
    dim_counter: Counter[str] = Counter()
    binary_exif_count = 0
    for mpath, info in loaded.total_media_files.items():
        sha = str(info["sha256"])
        by_sha.setdefault(sha, []).append(mpath)
        if info.get("has_binary_exif"):
            binary_exif_count += 1
        dims = info.get("dimensions")
        if dims:
            dim_counter[f"{dims[0]}x{dims[1]}"] += 1  # type: ignore[index]

    dup_shas = {sha: paths for sha, paths in by_sha.items() if len(paths) > 1}
    html_cam_count = sum(1 for p in loaded.posts if "Date taken" in p.camera_metadata or "Lens model" in p.camera_metadata)

    return ExportAuditReport(
        source_path=loaded.source_path,
        source_type=loaded.source_type,
        source_sha256=loaded.source_sha256,
        account_root_prefix=loaded.account_root_prefix,
        export_metadata_text=loaded.export_metadata_text,
        zip_file_count=loaded.zip_entry_count,
        total_jpg_count=loaded.total_jpg_count,
        unique_post_count=len(loaded.posts),
        unique_post_image_count=len({p.media_path for p in loaded.posts}),
        posts_1_html_card_count=loaded.posts_1_html_card_count,
        posts_html_card_count=loaded.posts_html_card_count,
        duplicate_html_references_count=loaded.duplicate_html_references_count,
        non_post_media=loaded.non_post_media_paths,
        unreferenced_images=loaded.unreferenced_media_paths,
        parsed_day_count=parsed_day_count,
        format_counts=dict(format_counts),
        date_coverage={
            "start_date": project_start_date.isoformat(),
            "end_date": expected_end_date.isoformat(),
            "expected_days_in_span": span_days,
            "covered_unique_dates": len(valid_dates),
            "missing_calendar_dates": missing_cal_dates,
        },
        unrecognized_captions=unrecognized,
        conflicting_dates=conflicting_dates,
        html_camera_metadata_post_count=html_cam_count,
        binary_exif_jpg_count=binary_exif_count,
        sha256_duplicate_images=dup_shas,
        dimensions_summary=[{"dimensions": k, "count": v} for k, v in dim_counter.most_common()],
        chronology=chronology,
    )


def write_report_files(report: ExportAuditReport, output_dir: str | Path) -> tuple[Path, Path]:
    """Write JSON and Markdown audit reports to `output_dir`."""
    out = Path(output_dir)
    out.mkdir(parents=True, exist_ok=True)
    json_path = out / "import_chronology_report.json"
    md_path = out / "import_chronology_report.md"
    json_path.write_text(json.dumps(report.to_dict(), indent=2, ensure_ascii=False), encoding="utf-8")
    md_path.write_text(report.to_markdown(), encoding="utf-8")
    return json_path, md_path


def main(argv: list[str] | None = None) -> int:
    """CLI entry point to inspect an Instagram export and write audit reports."""
    import argparse

    from importers.instagram_export import load_instagram_export

    parser = argparse.ArgumentParser(
        description="Inspect an Instagram export ZIP/directory and generate an audit & chronology report."
    )
    parser.add_argument("source", help="Path to Instagram export .zip or extracted directory")
    parser.add_argument(
        "--start-date",
        default="2026-01-01",
        help="Project start date in YYYY-MM-DD (default: 2026-01-01)",
    )
    parser.add_argument(
        "--output-dir",
        default=str(Path(__file__).resolve().parent / "output"),
        help="Directory for generated JSON and Markdown reports",
    )
    args = parser.parse_args(argv)

    start_dt = date.fromisoformat(args.start_date)
    loaded = load_instagram_export(args.source)
    report = generate_audit_report(loaded, project_start_date=start_dt)
    json_path, md_path = write_report_files(report, args.output_dir)
    print(f"Wrote JSON report: {json_path}")
    print(f"Wrote Markdown report: {md_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
