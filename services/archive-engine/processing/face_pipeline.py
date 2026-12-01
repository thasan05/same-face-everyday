"""Conservative facial landmark alignment, exposure normalization, rolling averages, composites, and contact sheets.

All processing preserves original photographs untouched and never uses generative AI
to reconstruct or invent facial details. Failed or low-confidence detections are
explicitly flagged rather than silently warping composites.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
import hashlib
import io
import math
import os
from pathlib import Path
from typing import Any

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont, ImageOps

from storage.buckets import StorageBackend
from storage.db import SQLiteArchiveRepository


@dataclass(frozen=True)
class AlignmentResult:
    """Result of aligning a single portrait frame."""

    status: str  # "aligned" | "low_confidence" | "failed"
    confidence: float
    jpeg_bytes: bytes
    output_size: tuple[int, int]
    left_eye: tuple[float, float] | None = None
    right_eye: tuple[float, float] | None = None
    detector_backend: str = "opencv_haar"


_FACE_CASCADE = cv2.CascadeClassifier(cv2.data.haarcascades + "haarcascade_frontalface_default.xml")
_EYE_GLASSES_CASCADE = cv2.CascadeClassifier(cv2.data.haarcascades + "haarcascade_eye_tree_eyeglasses.xml")
_EYE_CASCADE = cv2.CascadeClassifier(cv2.data.haarcascades + "haarcascade_eye.xml")


def _decode_rgb_image(image_bytes: bytes) -> np.ndarray:
    with Image.open(io.BytesIO(image_bytes)) as img:
        oriented = ImageOps.exif_transpose(img).convert("RGB")
        return np.array(oriented, dtype=np.uint8)


def _encode_jpeg(rgb_array: np.ndarray, quality: int = 90) -> bytes:
    buf = io.BytesIO()
    Image.fromarray(rgb_array, mode="RGB").save(buf, format="JPEG", quality=quality, optimize=True, progressive=True)
    return buf.getvalue()


def normalize_exposure(rgb_array: np.ndarray, target_luma: float = 126.0, max_shift: float = 24.0) -> np.ndarray:
    """Gently normalize overall luminance without altering chrominance or inventing detail."""
    ycrcb = cv2.cvtColor(rgb_array, cv2.COLOR_RGB2YCrCb).astype(np.float32)
    y = ycrcb[:, :, 0]
    current_mean = float(y.mean())
    delta = max(-max_shift, min(max_shift, target_luma - current_mean))
    ycrcb[:, :, 0] = np.clip(y + delta, 0.0, 255.0)
    return cv2.cvtColor(ycrcb.astype(np.uint8), cv2.COLOR_YCrCb2RGB)


def _detect_eyes_mediapipe(rgb: np.ndarray) -> tuple[tuple[float, float], tuple[float, float], float] | None:
    model_path = os.environ.get("MEDIAPIPE_FACE_LANDMARKER_MODEL", "")
    if not model_path or not Path(model_path).is_file():
        return None
    import mediapipe as mp
    from mediapipe.tasks import python as mp_python
    from mediapipe.tasks.python import vision

    base_opts = mp_python.BaseOptions(model_asset_path=model_path)
    opts = vision.FaceLandmarkerOptions(base_options=base_opts, num_faces=1)
    h, w = rgb.shape[:2]
    mp_img = mp.Image(image_format=mp.ImageFormat.SRGB, data=rgb)
    with vision.FaceLandmarker.create_from_options(opts) as landmarker:
        result = landmarker.detect(mp_img)
    if not result.face_landmarks:
        return None
    lm = result.face_landmarks[0]
    # MediaPipe FaceLandmarker left/right eye corners (33, 133) and (362, 263)
    lx = (lm[33].x + lm[133].x) * 0.5 * w
    ly = (lm[33].y + lm[133].y) * 0.5 * h
    rx = (lm[362].x + lm[263].x) * 0.5 * w
    ry = (lm[362].y + lm[263].y) * 0.5 * h
    if lx > rx:
        lx, ly, rx, ry = rx, ry, lx, ly
    return (lx, ly), (rx, ry), 0.98


def _detect_eyes_opencv(gray: np.ndarray) -> tuple[tuple[float, float], tuple[float, float], str, float] | None:
    faces = _FACE_CASCADE.detectMultiScale(gray, scaleFactor=1.1, minNeighbors=5, minSize=(48, 48))
    if len(faces) == 0:
        faces = _FACE_CASCADE.detectMultiScale(gray, scaleFactor=1.05, minNeighbors=3, minSize=(36, 36))
    if len(faces) == 0:
        return None

    fx, fy, fw, fh = max(faces, key=lambda b: int(b[2]) * int(b[3]))
    upper_roi = gray[fy : fy + int(fh * 0.58), fx : fx + fw]

    eyes = _EYE_GLASSES_CASCADE.detectMultiScale(upper_roi, scaleFactor=1.08, minNeighbors=4, minSize=(16, 16))
    if len(eyes) < 2:
        eyes = _EYE_CASCADE.detectMultiScale(upper_roi, scaleFactor=1.08, minNeighbors=4, minSize=(16, 16))

    centers = [(float(fx + ex + ew * 0.5), float(fy + ey + eh * 0.5)) for (ex, ey, ew, eh) in eyes]
    best_pair: tuple[tuple[float, float], tuple[float, float]] | None = None
    best_score = -1.0
    for i in range(len(centers)):
        for j in range(i + 1, len(centers)):
            p1, p2 = centers[i], centers[j]
            if p1[0] > p2[0]:
                p1, p2 = p2, p1
            dx = p2[0] - p1[0]
            dy = abs(p2[1] - p1[1])
            if 0.18 * fw <= dx <= 0.72 * fw and dy <= 0.22 * fw:
                score = dx - dy
                if score > best_score:
                    best_score = score
                    best_pair = (p1, p2)

    if best_pair is not None:
        return best_pair[0], best_pair[1], "aligned", 0.92

    # Face bounding box detected, eyes unclear -> conservative anatomical eye anchors flagged low_confidence
    left_est = (float(fx + fw * 0.34), float(fy + fh * 0.39))
    right_est = (float(fx + fw * 0.66), float(fy + fh * 0.39))
    return left_est, right_est, "low_confidence", 0.55


def _center_square_crop(rgb: np.ndarray, target_size: int) -> np.ndarray:
    h, w = rgb.shape[:2]
    side = min(h, w)
    y0 = (h - side) // 2
    x0 = (w - side) // 2
    cropped = rgb[y0 : y0 + side, x0 : x0 + side]
    return cv2.resize(cropped, (target_size, target_size), interpolation=cv2.INTER_AREA)


def align_portrait(
    image_bytes: bytes,
    target_size: int = 1024,
    apply_exposure_norm: bool = True,
) -> AlignmentResult:
    """Align a portrait using similarity transformation onto canonical eye coordinates."""
    rgb = _decode_rgb_image(image_bytes)
    mp_res = _detect_eyes_mediapipe(rgb)
    if mp_res is not None:
        left_eye, right_eye, conf = mp_res
        status = "aligned"
        backend = "mediapipe"
    else:
        gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
        cv_res = _detect_eyes_opencv(gray)
        if cv_res is None:
            fallback = _center_square_crop(rgb, target_size)
            if apply_exposure_norm:
                fallback = normalize_exposure(fallback)
            return AlignmentResult(
                status="failed",
                confidence=0.0,
                jpeg_bytes=_encode_jpeg(fallback),
                output_size=(target_size, target_size),
                detector_backend="none",
            )
        left_eye, right_eye, status, conf = cv_res
        backend = "opencv_haar"

    dx = right_eye[0] - left_eye[0]
    dy = right_eye[1] - left_eye[1]
    dist = math.hypot(dx, dy)
    if dist < 8.0:
        fallback = _center_square_crop(rgb, target_size)
        return AlignmentResult(
            status="failed",
            confidence=0.0,
            jpeg_bytes=_encode_jpeg(fallback),
            output_size=(target_size, target_size),
            detector_backend=backend,
        )

    desired_left = (0.365 * target_size, 0.41 * target_size)
    desired_right_x = 0.635 * target_size
    desired_dist = desired_right_x - desired_left[0]
    scale = desired_dist / dist
    angle_deg = math.degrees(math.atan2(dy, dx))
    eyes_center = ((left_eye[0] + right_eye[0]) * 0.5, (left_eye[1] + right_eye[1]) * 0.5)

    mat = cv2.getRotationMatrix2D(eyes_center, angle_deg, scale)
    mat[0, 2] += target_size * 0.5 - eyes_center[0]
    mat[1, 2] += desired_left[1] - eyes_center[1]

    warped = cv2.warpAffine(
        rgb,
        mat,
        (target_size, target_size),
        flags=cv2.INTER_CUBIC,
        borderMode=cv2.BORDER_REPLICATE,
    )
    if apply_exposure_norm:
        warped = normalize_exposure(warped)

    return AlignmentResult(
        status=status,
        confidence=conf,
        jpeg_bytes=_encode_jpeg(warped),
        output_size=(target_size, target_size),
        left_eye=left_eye,
        right_eye=right_eye,
        detector_backend=backend,
    )


def compute_average_composite(
    frames: list[bytes | np.ndarray],
    target_size: tuple[int, int] = (1024, 1024),
) -> bytes:
    """Compute a pure arithmetic mean composite across aligned portrait frames."""
    if not frames:
        raise ValueError("Cannot compute composite from empty frame list")

    acc = np.zeros((target_size[1], target_size[0], 3), dtype=np.float64)
    for item in frames:
        arr = _decode_rgb_image(item) if isinstance(item, (bytes, bytearray)) else item
        if arr.shape[1] != target_size[0] or arr.shape[0] != target_size[1]:
            arr = cv2.resize(arr, target_size, interpolation=cv2.INTER_AREA)
        acc += arr.astype(np.float64)
    mean_arr = np.clip(acc / len(frames), 0.0, 255.0).astype(np.uint8)
    return _encode_jpeg(mean_arr, quality=92)


def generate_contact_sheet(
    items: list[tuple[int, str, bytes]],
    title: str,
    columns: int = 6,
    cell_size: int = 240,
) -> tuple[bytes, tuple[int, int]]:
    """Render an archival museum contact sheet grid from chronological portraits."""
    if not items:
        raise ValueError("Cannot build contact sheet with zero items")

    pad = 16
    header_h = 64
    label_h = 26
    rows = math.ceil(len(items) / columns)
    width = pad + columns * (cell_size + pad)
    height = header_h + pad + rows * (cell_size + label_h + pad)

    canvas = Image.new("RGB", (width, height), color=(11, 12, 14))
    draw = ImageDraw.Draw(canvas)
    font = ImageFont.load_default()

    draw.text((pad, 20), f"SAME.FACE.EVERYDAY  //  {title}  ({len(items)} FRAMES)", fill=(235, 231, 224), font=font)
    draw.line([(pad, header_h - 8), (width - pad, header_h - 8)], fill=(45, 47, 52), width=1)

    for idx, (day_num, cap_date, jpg_bytes) in enumerate(items):
        r = idx // columns
        c = idx % columns
        x = pad + c * (cell_size + pad)
        y = header_h + pad + r * (cell_size + label_h + pad)
        with Image.open(io.BytesIO(jpg_bytes)) as img:
            thumb = ImageOps.fit(ImageOps.exif_transpose(img).convert("RGB"), (cell_size, cell_size))
        canvas.paste(thumb, (x, y))
        draw.rectangle([(x, y), (x + cell_size - 1, y + cell_size - 1)], outline=(38, 40, 44), width=1)
        draw.text((x + 2, y + cell_size + 5), f"DAY {day_num:03d}  {cap_date}", fill=(176, 172, 165), font=font)

    out_buf = io.BytesIO()
    canvas.save(out_buf, format="JPEG", quality=88, optimize=True, progressive=True)
    return out_buf.getvalue(), (width, height)


def _record_processed_asset(
    conn: Any,
    repo: SQLiteArchiveRepository,
    storage: StorageBackend,
    bucket: str,
    key: str,
    data: bytes,
    asset_kind: str,
    photo_id: str | None = None,
    size: tuple[int, int] | None = None,
    metadata: dict[str, Any] | None = None,
) -> None:
    stored = storage.put_bytes(bucket, key, data, content_type="image/jpeg")
    repo.upsert_asset_in_tx(
        conn,
        {
            "photo_id": photo_id,
            "asset_kind": asset_kind,
            "bucket": bucket,
            "storage_key": stored.key,
            "mime_type": "image/jpeg",
            "width": size[0] if size else None,
            "height": size[1] if size else None,
            "byte_size": stored.byte_size,
            "sha256": stored.sha256,
            "is_public": True,
            "metadata": metadata or {},
        },
    )


def regenerate_thumbnails(
    repo: SQLiteArchiveRepository,
    storage: StorageBackend,
    media_ids: list[str] | None = None,
) -> dict[str, int]:
    """Regenerate EXIF-stripped display and thumbnail JPEGs from immutable originals."""
    from importers.pipeline import generate_sanitized_variants

    photos = repo.list_photos()
    target_set = set(media_ids) if media_ids else None
    updated = 0
    with repo.transaction() as conn:
        for p in photos:
            mid = p["instagram_media_id"]
            if target_set is not None and mid not in target_set:
                continue
            orig_key = f"{mid}.jpg"
            if not storage.exists("originals", orig_key):
                continue
            raw_bytes = storage.get_bytes("originals", orig_key)
            disp_bytes, disp_size, thumb_bytes, thumb_size = generate_sanitized_variants(raw_bytes)
            disp_obj = storage.put_bytes("public-photos", f"display/{mid}.jpg", disp_bytes, "image/jpeg")
            thumb_obj = storage.put_bytes("public-photos", f"thumb/{mid}.jpg", thumb_bytes, "image/jpeg")
            for kind, obj, sz in (
                ("display", disp_obj, disp_size),
                ("thumbnail", thumb_obj, thumb_size),
            ):
                repo.upsert_asset_in_tx(
                    conn,
                    {
                        "photo_id": p["id"],
                        "asset_kind": kind,
                        "bucket": "public-photos",
                        "storage_key": obj.key,
                        "mime_type": "image/jpeg",
                        "width": sz[0],
                        "height": sz[1],
                        "byte_size": obj.byte_size,
                        "sha256": obj.sha256,
                        "is_public": True,
                    },
                )
            updated += 1
    return {"thumbnails_regenerated": updated}


def reprocess_alignment(
    repo: SQLiteArchiveRepository,
    storage: StorageBackend,
    media_ids: list[str] | None = None,
    target_size: int = 768,
) -> dict[str, int]:
    """Re-align selected (or all) verified portraits without altering originals."""
    photos = repo.list_public_photos()
    target_set = set(media_ids) if media_ids else None
    aligned_count = 0
    low_conf = 0
    failed = 0
    with repo.transaction() as conn:
        for p in photos:
            mid = p["instagram_media_id"]
            if target_set is not None and mid not in target_set:
                continue
            orig_key = f"{mid}.jpg"
            raw_bytes = (
                storage.get_bytes("originals", orig_key)
                if storage.exists("originals", orig_key)
                else storage.get_bytes("public-photos", f"display/{mid}.jpg")
            )
            res = align_portrait(raw_bytes, target_size=target_size)
            if res.status == "aligned":
                aligned_count += 1
            elif res.status == "low_confidence":
                low_conf += 1
            else:
                failed += 1
            _record_processed_asset(
                conn,
                repo,
                storage,
                bucket="processed",
                key=f"aligned/{mid}.jpg",
                data=res.jpeg_bytes,
                asset_kind="aligned",
                photo_id=p["id"],
                size=res.output_size,
                metadata={
                    "alignment_status": res.status,
                    "confidence": res.confidence,
                    "backend": res.detector_backend,
                },
            )
    return {"aligned": aligned_count, "low_confidence": low_conf, "failed": failed}


def run_archive_processing(
    repo: SQLiteArchiveRepository,
    storage: StorageBackend,
    target_size: int = 768,
    render_videos: bool = True,
    fps: int = 12,
) -> dict[str, Any]:
    """Align verified published portraits and generate composites, contact sheets, and optional videos."""
    from processing.video_pipeline import find_ffmpeg_binary, render_video_sequence

    photos = repo.list_public_photos()
    if not photos:
        return {"processed_count": 0, "aligned_count": 0, "low_confidence_count": 0, "failed_count": 0}

    aligned_frames: list[tuple[int, str, bytes, str]] = []
    display_frames: list[tuple[int, str, bytes]] = []
    aligned_count = 0
    low_conf_count = 0
    failed_count = 0

    with repo.transaction() as conn:
        for p in photos:
            media_id = p["instagram_media_id"]
            day_num = int(p["day_number"])
            cap_date = str(p["capture_date"])
            orig_key = f"{media_id}.jpg"
            if storage.exists("originals", orig_key):
                raw_bytes = storage.get_bytes("originals", orig_key)
            else:
                raw_bytes = storage.get_bytes("public-photos", f"display/{media_id}.jpg")

            disp_key = f"display/{media_id}.jpg"
            if storage.exists("public-photos", disp_key):
                display_frames.append((day_num, cap_date, storage.get_bytes("public-photos", disp_key)))

            aligned = align_portrait(raw_bytes, target_size=target_size)
            if aligned.status == "aligned":
                aligned_count += 1
            elif aligned.status == "low_confidence":
                low_conf_count += 1
            else:
                failed_count += 1

            _record_processed_asset(
                conn,
                repo,
                storage,
                bucket="processed",
                key=f"aligned/{media_id}.jpg",
                data=aligned.jpeg_bytes,
                asset_kind="aligned",
                photo_id=p["id"],
                size=aligned.output_size,
                metadata={
                    "alignment_status": aligned.status,
                    "confidence": aligned.confidence,
                    "backend": aligned.detector_backend,
                },
            )
            aligned_frames.append((day_num, cap_date, aligned.jpeg_bytes, aligned.status))

        usable = [f for f in aligned_frames if f[3] != "failed"]
        if not usable:
            usable = aligned_frames

        # Rolling average snapshots (7d, 30d, 60d, 90d)
        rolling_generated: list[str] = []
        for window in (7, 30, 60, 90):
            if len(usable) >= min(window, 3):
                subset = usable[-window:]
                comp_bytes = compute_average_composite(
                    [f[2] for f in subset],
                    target_size=(target_size, target_size),
                )
                key = f"composites/rolling-{window}d.jpg"
                _record_processed_asset(
                    conn,
                    repo,
                    storage,
                    bucket="processed",
                    key=key,
                    data=comp_bytes,
                    asset_kind="rolling_average",
                    size=(target_size, target_size),
                    metadata={
                        "computational_composite": True,
                        "period_key": f"{window}d",
                        "label": f"{window}-Day Rolling Average",
                        "frame_count": len(subset),
                        "start_day": subset[0][0],
                        "end_day": subset[-1][0],
                    },
                )
                rolling_generated.append(key)

        # Monthly composites and contact sheets
        by_month: dict[str, list[tuple[int, str, bytes]]] = defaultdict(list)
        by_year: dict[str, list[tuple[int, str, bytes]]] = defaultdict(list)
        for day_num, cap_date, jpg_bytes, status in aligned_frames:
            ym = cap_date[:7]
            yr = cap_date[:4]
            if status != "failed" or not any(f[3] != "failed" for f in aligned_frames):
                by_month[ym].append((day_num, cap_date, jpg_bytes))
                by_year[yr].append((day_num, cap_date, jpg_bytes))

        for ym, items in sorted(by_month.items()):
            m_comp = compute_average_composite([i[2] for i in items], target_size=(target_size, target_size))
            _record_processed_asset(
                conn,
                repo,
                storage,
                bucket="processed",
                key=f"composites/monthly-{ym}.jpg",
                data=m_comp,
                asset_kind="monthly_composite",
                size=(target_size, target_size),
                metadata={
                    "computational_composite": True,
                    "period_key": ym,
                    "label": f"Monthly Composite {ym}",
                    "frame_count": len(items),
                },
            )
            sheet_bytes, sheet_size = generate_contact_sheet(items, title=f"MONTH {ym}", columns=6, cell_size=200)
            _record_processed_asset(
                conn,
                repo,
                storage,
                bucket="contact-sheets",
                key=f"monthly/{ym}.jpg",
                data=sheet_bytes,
                asset_kind="contact_sheet",
                size=sheet_size,
                metadata={"period_key": ym, "label": f"Contact Sheet {ym}", "frame_count": len(items)},
            )

        # Annual composites and contact sheets
        for yr, items in sorted(by_year.items()):
            a_comp = compute_average_composite([i[2] for i in items], target_size=(target_size, target_size))
            _record_processed_asset(
                conn,
                repo,
                storage,
                bucket="processed",
                key=f"composites/annual-{yr}.jpg",
                data=a_comp,
                asset_kind="annual_composite",
                size=(target_size, target_size),
                metadata={
                    "computational_composite": True,
                    "period_key": yr,
                    "label": f"{yr} Annual Composite",
                    "frame_count": len(items),
                },
            )
            sheet_bytes, sheet_size = generate_contact_sheet(items, title=f"EDITION {yr}", columns=12, cell_size=140)
            _record_processed_asset(
                conn,
                repo,
                storage,
                bucket="contact-sheets",
                key=f"annual/{yr}.jpg",
                data=sheet_bytes,
                asset_kind="contact_sheet",
                size=sheet_size,
                metadata={"period_key": yr, "label": f"{yr} Annual Contact Sheet", "frame_count": len(items)},
            )

        videos_generated: list[str] = []
        ffmpeg_bin = find_ffmpeg_binary() if render_videos else None
        if render_videos and ffmpeg_bin is not None:
            import tempfile

            with tempfile.TemporaryDirectory() as td:
                tmp_dir = Path(td)
                for yr, items in sorted(by_year.items()):
                    # 1. Chronological aligned film
                    chron_mp4 = tmp_dir / f"{yr}-chronological.mp4"
                    chron_res = render_video_sequence(
                        items,
                        chron_mp4,
                        fps=fps,
                        resolution=720,
                        ffmpeg_bin=ffmpeg_bin,
                        subtitle_prefix="CHRONOLOGICAL ARCHIVE",
                    )
                    mp4_bytes = chron_mp4.read_bytes()
                    stored_v = storage.put_bytes("films", f"{yr}-chronological.mp4", mp4_bytes, content_type="video/mp4")
                    repo.upsert_asset_in_tx(
                        conn,
                        {
                            "photo_id": None,
                            "asset_kind": "video",
                            "bucket": "films",
                            "storage_key": stored_v.key,
                            "mime_type": "video/mp4",
                            "width": 720,
                            "height": 720,
                            "byte_size": stored_v.byte_size,
                            "sha256": stored_v.sha256,
                            "is_public": True,
                            "metadata": {
                                "variant": "chronological",
                                "period_key": yr,
                                "label": f"{yr} Chronological Portrait Film",
                                "frame_count": chron_res["frame_count"],
                                "fps": fps,
                            },
                        },
                    )
                    videos_generated.append(stored_v.key)

                    # 2. Moving average films (30-day and 60-day)
                    for window_days, variant_key, title_txt in (
                        (30, "30d_moving_avg", "30-DAY MOVING AVERAGE"),
                        (60, "60d_moving_avg", "60-DAY MOVING AVERAGE"),
                    ):
                        if len(items) < window_days:
                            continue
                        moving_frames: list[tuple[int, str, bytes]] = []
                        decoded_stack = [
                            cv2.resize(_decode_rgb_image(i[2]), (512, 512), interpolation=cv2.INTER_AREA).astype(np.float64)
                            for i in items
                        ]
                        running = np.zeros((512, 512, 3), dtype=np.float64)
                        for idx_f, (dnum, cdate, _) in enumerate(items):
                            running += decoded_stack[idx_f]
                            if idx_f >= window_days:
                                running -= decoded_stack[idx_f - window_days]
                            denom = min(idx_f + 1, window_days)
                            avg_img = np.clip(running / denom, 0.0, 255.0).astype(np.uint8)
                            moving_frames.append((dnum, cdate, _encode_jpeg(avg_img, quality=88)))

                        slug = variant_key.replace("_", "-")
                        avg_mp4 = tmp_dir / f"{yr}-{slug}.mp4"
                        avg_res = render_video_sequence(
                            moving_frames,
                            avg_mp4,
                            fps=fps,
                            resolution=512,
                            ffmpeg_bin=ffmpeg_bin,
                            subtitle_prefix=title_txt,
                        )
                        stored_avg = storage.put_bytes(
                            "films", f"{yr}-{slug}.mp4", avg_mp4.read_bytes(), content_type="video/mp4"
                        )
                        repo.upsert_asset_in_tx(
                            conn,
                            {
                                "photo_id": None,
                                "asset_kind": "video",
                                "bucket": "films",
                                "storage_key": stored_avg.key,
                                "mime_type": "video/mp4",
                                "width": 512,
                                "height": 512,
                                "byte_size": stored_avg.byte_size,
                                "sha256": stored_avg.sha256,
                                "is_public": True,
                                "metadata": {
                                    "variant": variant_key,
                                    "computational_composite": True,
                                    "period_key": yr,
                                    "label": f"{yr} {window_days}-Day Moving Average Film",
                                    "frame_count": avg_res["frame_count"],
                                    "fps": fps,
                                },
                            },
                        )
                        videos_generated.append(stored_avg.key)

                    # 3. Monthly montage & Annual documentary
                    montage_frames: list[tuple[int, str, bytes]] = []
                    for ym, m_items in sorted(by_month.items()):
                        if ym.startswith(yr):
                            m_comp_bytes = storage.get_bytes("processed", f"composites/monthly-{ym}.jpg")
                            montage_frames.extend([m_items[0], m_items[len(m_items) // 2], m_items[-1]])
                            for _ in range(max(3, fps // 2)):
                                montage_frames.append((m_items[-1][0], f"{ym} COMPOSITE", m_comp_bytes))
                    if montage_frames:
                        mon_mp4 = tmp_dir / f"{yr}-monthly-montage.mp4"
                        mon_res = render_video_sequence(
                            montage_frames,
                            mon_mp4,
                            fps=max(6, fps // 2),
                            resolution=640,
                            ffmpeg_bin=ffmpeg_bin,
                            subtitle_prefix="MONTHLY MONTAGE",
                        )
                        stored_mon = storage.put_bytes(
                            "films", f"{yr}-monthly-montage.mp4", mon_mp4.read_bytes(), content_type="video/mp4"
                        )
                        repo.upsert_asset_in_tx(
                            conn,
                            {
                                "photo_id": None,
                                "asset_kind": "video",
                                "bucket": "films",
                                "storage_key": stored_mon.key,
                                "mime_type": "video/mp4",
                                "width": 640,
                                "height": 640,
                                "byte_size": stored_mon.byte_size,
                                "sha256": stored_mon.sha256,
                                "is_public": True,
                                "metadata": {
                                    "variant": "monthly_montage",
                                    "period_key": yr,
                                    "label": f"{yr} Monthly Montage",
                                    "frame_count": mon_res["frame_count"],
                                    "fps": max(6, fps // 2),
                                },
                            },
                        )
                        videos_generated.append(stored_mon.key)

                    annual_comp_bytes = storage.get_bytes("processed", f"composites/annual-{yr}.jpg")
                    doc_frames = list(items) + [(items[-1][0], f"{yr} COMPOSITE", annual_comp_bytes)] * max(6, fps)
                    doc_mp4 = tmp_dir / f"{yr}-annual-documentary.mp4"
                    doc_res = render_video_sequence(
                        doc_frames,
                        doc_mp4,
                        fps=fps,
                        resolution=720,
                        ffmpeg_bin=ffmpeg_bin,
                        subtitle_prefix=f"{yr} ANNUAL DOCUMENTARY",
                    )
                    stored_doc = storage.put_bytes(
                        "films", f"{yr}-annual-documentary.mp4", doc_mp4.read_bytes(), content_type="video/mp4"
                    )
                    repo.upsert_asset_in_tx(
                        conn,
                        {
                            "photo_id": None,
                            "asset_kind": "video",
                            "bucket": "films",
                            "storage_key": stored_doc.key,
                            "mime_type": "video/mp4",
                            "width": 720,
                            "height": 720,
                            "byte_size": stored_doc.byte_size,
                            "sha256": stored_doc.sha256,
                            "is_public": True,
                            "metadata": {
                                "variant": "annual_documentary",
                                "period_key": yr,
                                "label": f"{yr} Annual Documentary",
                                "frame_count": doc_res["frame_count"],
                                "fps": fps,
                            },
                        },
                    )
                    videos_generated.append(stored_doc.key)

    return {
        "processed_count": len(photos),
        "aligned_count": aligned_count,
        "low_confidence_count": low_conf_count,
        "failed_count": failed_count,
        "rolling_composites": rolling_generated,
        "months": sorted(by_month.keys()),
        "years": sorted(by_year.keys()),
        "videos": videos_generated,
    }
