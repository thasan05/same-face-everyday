"""TDD tests for Instagram HTML/ZIP export importer and audit report."""

import io
import zipfile
from datetime import date
from pathlib import Path
import pytest

from importers.instagram_export import load_instagram_export
from reports.audit_report import generate_audit_report, write_report_files


REPO_ROOT = Path(__file__).resolve().parents[3]
REAL_ZIP_PATH = REPO_ROOT / "meta-2026-Nov-22-21-55-52-20261201T171932Z-1-001.zip"


def _minimal_jpeg_bytes() -> bytes:
    # Minimal valid SOI + SOF0(1x1) + EOI marker sequence
    return (
        b"\xff\xd8"
        b"\xff\xc0\x00\x0b\x08\x00\x01\x00\x01\x01\x01\x11\x00"
        b"\xff\xd9"
    )


def _build_synthetic_export_zip(path: Path) -> None:
    root = "meta-2026-Dec-22-00-00-00/instagram-samefacedaily-2026-12-22-ABC/"
    posts_1 = """<!DOCTYPE html><html><body><main class="_a706" role="main">
<div class="pam _3-95 _2ph- _a6-g uiBoxWhite noborder"><h2 class="_3-95 _2pim _a6-h _a6-i">March 13, Day 72.</h2><div class="_3-95 _a6-p"><a target="_blank" href="media/posts/202603/111.jpg"><img src="media/posts/202603/111.jpg" class="_a6_o _3-96" /></a><table style="table-layout: fixed;"><tr><td colspan="2" class="_2pin _a6_q"><div class="_a6-q">Lens model</div><div><div class="_a6-q">iPhone</div></div></td></tr><tr><td colspan="2" class="_2pin _a6_q"><div class="_a6-q">Date taken</div><div><div class="_a6-q">2026:03:13 10:00:00</div></div></td></tr></table></div><div class="_3-94 _a6-o">Mar 12, 2026 8:00 pm</div></div>
<div class="pam _3-95 _2ph- _a6-g uiBoxWhite noborder"><h2 class="_3-95 _2pim _a6-h _a6-i">Day 01, Jan 01.</h2><div class="_3-95 _a6-p"><a target="_blank" href="media/posts/202601/222.jpg"><img src="media/posts/202601/222.jpg" class="_a6_o _3-96" /></a></div><div class="_3-94 _a6-o">Dec 31, 2025 10:29 pm</div></div>
</main></body></html>"""

    # posts.html intentionally repeats 111.jpg twice AND overlaps with posts_1.html
    posts = """<!DOCTYPE html><html><body><main class="_a706" role="main">
<div class="pam _3-95 _2ph- _a6-g uiBoxWhite noborder"><div class="_3-95 _a6-p"><div class="pam _3-95 _2ph- _a6-g uiBoxWhite noborder"><div class="_a6-p"><table style="table-layout: fixed;"><tr><td class="_a6_q">Media</td><td class="_2piu _a6_r"><div><a target="_blank" href="media/posts/202603/111.jpg"><img src="media/posts/202603/111.jpg" class="_a6_o _3-96" /></a><div>March 13, Day 72.</div></div></td></tr><tr><td class="_a6_q">Creation time</td><td class="_2piu _a6_r">Mar 12, 2026 8:00 pm</td></tr><tr><td class="_a6_q">Caption</td><td class="_2piu _a6_r">March 13, Day 72.</td></tr></table></div></div></div><div class="_3-94 _a6-o">Mar 12, 2026 8:00 pm</div></div>
<div class="pam _3-95 _2ph- _a6-g uiBoxWhite noborder"><div class="_3-95 _a6-p"><div class="pam _3-95 _2ph- _a6-g uiBoxWhite noborder"><div class="_a6-p"><table style="table-layout: fixed;"><tr><td class="_a6_q">Media</td><td class="_2piu _a6_r"><div><a target="_blank" href="media/posts/202603/111.jpg"><img src="media/posts/202603/111.jpg" class="_a6_o _3-96" /></a><div>March 13, Day 72.</div></div></td></tr><tr><td class="_a6_q">Creation time</td><td class="_2piu _a6_r">Mar 12, 2026 8:00 pm</td></tr><tr><td class="_a6_q">Caption</td><td class="_2piu _a6_r">March 13, Day 72.</td></tr></table></div></div></div><div class="_3-94 _a6-o">Mar 12, 2026 8:00 pm</div></div>
</main></body></html>"""

    profile_photos = """<!DOCTYPE html><html><body><main class="_a706" role="main">
<div class="pam _3-95 _2ph- _a6-g uiBoxWhite noborder"><div class="_3-95 _a6-p"><a target="_blank" href="media/posts/profile.jpg"><img src="media/posts/profile.jpg" /></a></div><div class="_3-94 _a6-o">Apr 06, 2026 10:19 am</div></div>
</main></body></html>"""

    jpg = _minimal_jpeg_bytes()
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr(root + "your_instagram_activity/media/posts_1.html", posts_1)
        zf.writestr(root + "your_instagram_activity/media/posts.html", posts)
        zf.writestr(root + "your_instagram_activity/media/profile_photos.html", profile_photos)
        zf.writestr(root + "media/posts/202603/111.jpg", jpg)
        zf.writestr(root + "media/posts/202601/222.jpg", jpg)
        zf.writestr(root + "media/posts/profile.jpg", jpg)
        zf.writestr(root + "media/posts/orphan.jpg", jpg)


def test_deduplicates_html_references_and_classifies_unreferenced_media(tmp_path):
    zip_path = tmp_path / "synthetic.zip"
    _build_synthetic_export_zip(zip_path)

    loaded = load_instagram_export(zip_path)

    assert len(loaded.posts) == 2
    assert {p.instagram_media_id for p in loaded.posts} == {"111", "222"}
    assert loaded.posts_html_card_count == 2
    assert loaded.posts_1_html_card_count == 2
    assert loaded.duplicate_html_references_count >= 1
    assert "media/posts/profile.jpg" in loaded.non_post_media_paths
    assert loaded.unreferenced_media_paths == ["media/posts/orphan.jpg"]

    p111 = next(p for p in loaded.posts if p.instagram_media_id == "111")
    assert p111.caption == "March 13, Day 72."
    assert p111.camera_metadata["Lens model"] == "iPhone"
    assert p111.camera_metadata["Date taken"] == "2026:03:13 10:00:00"
    assert p111.dimensions == (1, 1)


def test_supports_extracted_directory_exports(tmp_path):
    zip_path = tmp_path / "synthetic.zip"
    _build_synthetic_export_zip(zip_path)
    extract_dir = tmp_path / "extracted"
    with zipfile.ZipFile(zip_path, "r") as zf:
        zf.extractall(extract_dir)

    loaded = load_instagram_export(extract_dir)

    assert len(loaded.posts) == 2
    assert {p.instagram_media_id for p in loaded.posts} == {"111", "222"}


@pytest.mark.skipif(not REAL_ZIP_PATH.exists(), reason="Private November 2026 export ZIP not present")
def test_real_november_export_audit_and_chronology_regression():
    loaded = load_instagram_export(REAL_ZIP_PATH)
    report = generate_audit_report(loaded, project_start_date=date(2026, 1, 1))

    assert report.zip_file_count == 339
    assert report.total_jpg_count == 328
    assert report.unique_post_count == 326
    assert report.unique_post_image_count == 326
    assert report.unreferenced_images == []
    assert set(report.non_post_media.keys()) == {
        "media/posts/18101872555743795.jpg",
        "media/posts/18089681537278879.jpg",
        "media/stories/202607/18106010494850118.mp4",
    }
    assert report.unrecognized_captions == []
    assert report.parsed_day_count == 326
    assert report.format_counts["day_first"] == 319
    assert report.format_counts["date_first"] == 7

    # Real anomalies verified directly from export
    assert report.chronology.missing_days == [298]
    assert list(report.chronology.duplicate_days.keys()) == [288]
    assert len(report.chronology.duplicate_days[288]) == 2

    conflict_days = {(c["day_number"], c["caption_date"], c["expected_date"]) for c in report.conflicting_dates}
    assert (276, "2026-09-03", "2026-10-03") in conflict_days
    assert (288, "2026-10-25", "2026-10-15") in conflict_days

    assert report.html_camera_metadata_post_count == 18
    assert report.binary_exif_jpg_count == 0


def test_write_report_files_outputs_valid_json_and_markdown(tmp_path):
    import json

    zip_path = tmp_path / "synthetic.zip"
    _build_synthetic_export_zip(zip_path)
    loaded = load_instagram_export(zip_path)
    report = generate_audit_report(loaded, project_start_date=date(2026, 1, 1))

    out_dir = tmp_path / "reports"
    json_path, md_path = write_report_files(report, out_dir)

    parsed_json = json.loads(json_path.read_text(encoding="utf-8"))
    md_text = md_path.read_text(encoding="utf-8")

    assert parsed_json["unique_post_count"] == 2
    assert parsed_json["format_counts"] == {"day_first": 1, "date_first": 1}
    assert "Instagram Export Audit & Chronology Report" in md_text
    assert "media/posts/orphan.jpg" in md_text
