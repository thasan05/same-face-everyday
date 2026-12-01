"""TDD tests for computer vision alignment, composites, contact sheets, and FFmpeg video generation."""

import io
from pathlib import Path
import numpy as np
from PIL import Image, ImageDraw
import pytest

from processing.face_pipeline import (
    align_portrait,
    compute_average_composite,
    generate_contact_sheet,
    run_archive_processing,
)
from processing.video_pipeline import find_ffmpeg_binary, render_video_sequence
from storage.buckets import LocalBucketStorage
from storage.db import SQLiteArchiveRepository


def _synthetic_face_jpeg(shift_x: int = 0, shift_y: int = 0, brightness: int = 180) -> bytes:
    """Render a deterministic frontal face-like pattern detectable by Haar cascades or test fixtures."""
    img = Image.new("RGB", (512, 512), color=(40, 40, 44))
    draw = ImageDraw.Draw(img)
    cx, cy = 256 + shift_x, 256 + shift_y
    # Head oval
    draw.ellipse((cx - 110, cy - 140, cx + 110, cy + 140), fill=(brightness, int(brightness * 0.8), int(brightness * 0.7)))
    # Eyes + eyebrows
    draw.ellipse((cx - 60, cy - 45, cx - 20, cy - 20), fill=(245, 245, 245))
    draw.ellipse((cx + 20, cy - 45, cx + 60, cy - 20), fill=(245, 245, 245))
    draw.ellipse((cx - 48, cy - 40, cx - 32, cy - 24), fill=(25, 20, 20))
    draw.ellipse((cx + 32, cy - 40, cx + 48, cy - 24), fill=(25, 20, 20))
    draw.rectangle((cx - 65, cy - 60, cx - 15, cy - 52), fill=(35, 25, 20))
    draw.rectangle((cx + 15, cy - 60, cx + 65, cy - 52), fill=(35, 25, 20))
    # Nose bridge & mouth
    draw.polygon([(cx, cy - 15), (cx - 14, cy + 25), (cx + 14, cy + 25)], fill=(int(brightness * 0.7), int(brightness * 0.55), int(brightness * 0.45)))
    draw.arc((cx - 42, cy + 45, cx + 42, cy + 82), start=0, end=180, fill=(90, 40, 40), width=5)

    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=92)
    return buf.getvalue()


def _blank_jpeg() -> bytes:
    img = Image.new("RGB", (256, 256), color=(15, 15, 18))
    buf = io.BytesIO()
    img.save(buf, format="JPEG")
    return buf.getvalue()


def test_align_portrait_flags_blank_image_as_failed_and_never_hallucinates():
    res = align_portrait(_blank_jpeg(), target_size=256)

    assert res.status == "failed"
    assert res.confidence == 0.0
    assert res.output_size == (256, 256)
    assert len(res.jpeg_bytes) > 0


def test_compute_average_composite_averages_pixel_intensities_accurately():
    im1 = np.full((64, 64, 3), 60, dtype=np.uint8)
    im2 = np.full((64, 64, 3), 140, dtype=np.uint8)

    avg_bytes = compute_average_composite([im1, im2], target_size=(64, 64))
    decoded = np.array(Image.open(io.BytesIO(avg_bytes)))
    mean_val = float(decoded.mean())

    assert 98.0 <= mean_val <= 102.0


def test_generate_contact_sheet_renders_valid_jpeg_grid():
    frames = []
    for day in range(1, 5):
        arr = np.full((128, 128, 3), 40 * day, dtype=np.uint8)
        buf = io.BytesIO()
        Image.fromarray(arr).save(buf, format="JPEG")
        frames.append((day, f"2026-01-{day:02d}", buf.getvalue()))

    sheet_bytes, (w, h) = generate_contact_sheet(frames, title="JANUARY 2026", columns=2, cell_size=128)
    with Image.open(io.BytesIO(sheet_bytes)) as out:
        assert out.size == (w, h)
        assert w > 256 and h > 256


def test_ffmpeg_renders_playable_mp4_from_frames(tmp_path):
    ffmpeg_bin = find_ffmpeg_binary()
    if ffmpeg_bin is None:
        pytest.skip("FFmpeg binary not found in environment")

    frames = []
    for idx in range(1, 6):
        arr = np.full((128, 128, 3), 35 * idx, dtype=np.uint8)
        buf = io.BytesIO()
        Image.fromarray(arr).save(buf, format="JPEG")
        frames.append((idx, f"2026-01-{idx:02d}", buf.getvalue()))

    out_mp4 = tmp_path / "test_film.mp4"
    res = render_video_sequence(frames, out_mp4, fps=5, resolution=128, ffmpeg_bin=ffmpeg_bin)

    assert out_mp4.is_file()
    assert res["byte_size"] > 1000
    assert res["frame_count"] == 5


def test_real_portrait_alignment_on_sample_from_november_export(tmp_path):
    real_zip = Path(__file__).resolve().parents[3] / "meta-2026-Nov-22-21-55-52-20261201T171932Z-1-001.zip"
    if not real_zip.exists():
        pytest.skip("Private November 2026 export ZIP not present")

    import zipfile

    with zipfile.ZipFile(real_zip, "r") as zf:
        jpg_name = next(n for n in zf.namelist() if n.endswith("18096641218928389.jpg"))
        raw = zf.read(jpg_name)

    res = align_portrait(raw, target_size=512)
    assert res.status in ("aligned", "low_confidence")
    assert res.confidence > 0.0
    assert res.output_size == (512, 512)


def test_end_to_end_processing_pipeline_generates_composites_and_records_assets(tmp_path):
    repo = SQLiteArchiveRepository(tmp_path / "archive.db")
    storage = LocalBucketStorage(tmp_path / "buckets")

    # Seed 3 verified published records directly into repo/storage
    with repo.transaction() as conn:
        for day in (1, 2, 3):
            raw = _synthetic_face_jpeg(shift_x=day * 2)
            media_id = f"face_{day}"
            orig = storage.put_bytes("originals", f"{media_id}.jpg", raw, "image/jpeg")
            disp = storage.put_bytes("public-photos", f"display/{media_id}.jpg", raw, "image/jpeg")
            pid, _ = repo.upsert_photo_in_tx(
                conn,
                {
                    "instagram_media_id": media_id,
                    "day_number": day,
                    "capture_date": f"2026-01-{day:02d}",
                    "caption_date": f"2026-01-{day:02d}",
                    "published_at": None,
                    "published_at_raw": None,
                    "timestamp_provenance": "test",
                    "original_caption": f"Day {day}, Jan {day:02d}.",
                    "parsed_extra_text": None,
                    "detected_caption_format": "day_first",
                    "parsing_status": "parsed",
                    "parsing_confidence": 1.0,
                    "parser_version": "1.0.0",
                    "source_export_id": None,
                    "source_filename": f"media/{media_id}.jpg",
                    "sha256": orig.sha256,
                    "perceptual_hash": "0" * 16,
                    "verification_status": "verified",
                    "publication_status": "published",
                },
            )
            repo.upsert_asset_in_tx(
                conn,
                {
                    "photo_id": pid,
                    "asset_kind": "original",
                    "bucket": "originals",
                    "storage_key": orig.key,
                    "mime_type": "image/jpeg",
                    "width": 512,
                    "height": 512,
                    "byte_size": orig.byte_size,
                    "sha256": orig.sha256,
                    "is_public": False,
                },
            )
            repo.upsert_asset_in_tx(
                conn,
                {
                    "photo_id": pid,
                    "asset_kind": "display",
                    "bucket": "public-photos",
                    "storage_key": disp.key,
                    "mime_type": "image/jpeg",
                    "width": 512,
                    "height": 512,
                    "byte_size": disp.byte_size,
                    "sha256": disp.sha256,
                    "is_public": True,
                },
            )

    summary = run_archive_processing(repo, storage, target_size=256, render_videos=False)
    assert summary["processed_count"] == 3
    assert storage.exists("processed", "composites/monthly-2026-01.jpg")
    assert storage.exists("processed", "composites/annual-2026.jpg")
    assert storage.exists("contact-sheets", "monthly/2026-01.jpg")
    assert storage.exists("contact-sheets", "annual/2026.jpg")
