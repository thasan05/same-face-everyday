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


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _signature(*parts: Any) -> str:
    digest = hashlib.sha256()
    for part in parts:
        digest.update(str(part).encode("utf-8"))
        digest.update(b"\x00")
    return digest.hexdigest()


def _record_processed_asset(
    repo: SQLiteArchiveRepository,
    storage: StorageBackend,
    bucket: str,
    key: str,
    data: bytes,
    asset_kind: str,
    photo_id: str | None = None,
    size: tuple[int, int] | None = None,
    metadata: dict[str, Any] | None = None,
    content_type: str = "image/jpeg",
) -> None:
    """Upload one generated file and record it in its own short transaction."""
    stored = storage.put_bytes(bucket, key, data, content_type=content_type)
    repo.record_asset(
        {
            "photo_id": photo_id,
            "asset_kind": asset_kind,
            "bucket": bucket,
            "storage_key": stored.key,
            "mime_type": content_type,
            "width": size[0] if size else None,
            "height": size[1] if size else None,
            "byte_size": stored.byte_size,
            "sha256": stored.sha256,
            "is_public": True,
            "metadata": metadata or {},
        }
    )


class _OutputCache:
    """Skips regenerating an output whose inputs have not changed since the last run."""

    def __init__(self, repo: SQLiteArchiveRepository, storage: StorageBackend, full: bool) -> None:
        self.storage = storage
        self.full = full
        self._by_key = {(a["bucket"], a["storage_key"]): a for a in repo.list_assets()}
        self.skipped = 0

    def is_current(self, bucket: str, key: str, signature: str) -> bool:
        if self.full:
            return False
        existing = self._by_key.get((bucket, key))
        if not existing or (existing.get("metadata") or {}).get("input_signature") != signature:
            return False
        if not self.storage.exists(bucket, key):
            return False
        self.skipped += 1
        return True

    def get(self, bucket: str, key: str) -> dict[str, Any] | None:
        return self._by_key.get((bucket, key))


def _load_original(
    storage: StorageBackend,
    photo: dict[str, Any],
    assets: list[dict[str, Any]],
) -> bytes:
    from importers.pipeline import original_storage_key

    key = original_storage_key(photo, assets)
    if storage.exists("originals", key):
        return storage.get_bytes("originals", key)
    return storage.get_bytes("public-photos", f"display/{photo['instagram_media_id']}.jpg")


def _assets_by_photo(repo: SQLiteArchiveRepository) -> dict[str, list[dict[str, Any]]]:
    out: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for a in repo.list_assets(["original", "aligned"]):
        if a.get("photo_id"):
            out[a["photo_id"]].append(a)
    return out


def regenerate_thumbnails(
    repo: SQLiteArchiveRepository,
    storage: StorageBackend,
    media_ids: list[str] | None = None,
) -> dict[str, int]:
    """Rebuild EXIF-stripped display and thumbnail JPEGs from originals (published photos only)."""
    from importers.pipeline import is_publicly_visible, sync_public_assets, write_public_variants

    target_set = set(media_ids) if media_ids else None
    assets = _assets_by_photo(repo)
    updated = 0
    for p in repo.list_photos():
        mid = p["instagram_media_id"]
        if target_set is not None and mid not in target_set:
            continue
        if not is_publicly_visible(p):
            continue
        try:
            raw_bytes = _load_original(storage, p, assets.get(p["id"], []))
        except (FileNotFoundError, OSError):
            continue
        write_public_variants(repo, storage, p, raw_bytes)
        updated += 1
    sync_public_assets(repo, storage, media_ids=media_ids)
    return {"thumbnails_regenerated": updated}


def _align_and_record(
    repo: SQLiteArchiveRepository,
    storage: StorageBackend,
    photo: dict[str, Any],
    assets: list[dict[str, Any]],
    target_size: int,
) -> AlignmentResult:
    raw_bytes = _load_original(storage, photo, assets)
    res = align_portrait(raw_bytes, target_size=target_size)
    _record_processed_asset(
        repo,
        storage,
        bucket="processed",
        key=f"aligned/{photo['instagram_media_id']}.jpg",
        data=res.jpeg_bytes,
        asset_kind="aligned",
        photo_id=photo["id"],
        size=res.output_size,
        metadata={
            "alignment_status": res.status,
            "confidence": res.confidence,
            "backend": res.detector_backend,
            "source_sha256": photo.get("sha256"),
            "target_size": target_size,
        },
    )
    return res


def reprocess_alignment(
    repo: SQLiteArchiveRepository,
    storage: StorageBackend,
    media_ids: list[str] | None = None,
    target_size: int = 768,
) -> dict[str, int]:
    """Re-align selected (or all) published portraits without altering originals."""
    from importers.pipeline import is_publicly_visible

    target_set = set(media_ids) if media_ids else None
    assets = _assets_by_photo(repo)
    counts = {"aligned": 0, "low_confidence": 0, "failed": 0}
    for p in repo.list_photos():
        if target_set is not None and p["instagram_media_id"] not in target_set:
            continue
        if not is_publicly_visible(p):
            continue
        res = _align_and_record(repo, storage, p, assets.get(p["id"], []), target_size)
        counts[res.status if res.status in counts else "failed"] += 1
    return counts


def _moving_average_frames(
    items: list[tuple[int, str, bytes]],
    window_days: int,
    size: int = 512,
) -> list[tuple[int, str, bytes]]:
    """Streamed moving average: holds at most `window_days` decoded uint8 frames."""
    from collections import deque

    window: deque[np.ndarray] = deque()
    running = np.zeros((size, size, 3), dtype=np.float64)
    out: list[tuple[int, str, bytes]] = []
    for dnum, cdate, jpg in items:
        frame = cv2.resize(_decode_rgb_image(jpg), (size, size), interpolation=cv2.INTER_AREA)
        running += frame
        window.append(frame)
        if len(window) > window_days:
            running -= window.popleft()
        avg_img = np.clip(running / len(window), 0.0, 255.0).astype(np.uint8)
        out.append((dnum, cdate, _encode_jpeg(avg_img, quality=88)))
    return out


def run_archive_processing(
    repo: SQLiteArchiveRepository,
    storage: StorageBackend,
    target_size: int = 768,
    render_videos: bool = True,
    fps: int = 12,
    full: bool = False,
) -> dict[str, Any]:
    """Align published portraits and build composites, contact sheets and films.

    Incremental by default: a portrait is re-aligned only when its original or the
    target size changed, and each composite, contact sheet and film is rebuilt only
    when the frames that feed it changed. `full=True` rebuilds everything. Each output
    is written in its own short transaction, so the admin console is never blocked.
    """
    from processing.video_pipeline import find_ffmpeg_binary, render_video_sequence

    photos = repo.list_public_photos()
    if not photos:
        return {"processed_count": 0, "aligned_count": 0, "low_confidence_count": 0, "failed_count": 0}

    cache = _OutputCache(repo, storage, full)
    full_rows = {p["id"]: p for p in repo.list_photos()}
    assets = _assets_by_photo(repo)

    aligned_frames: list[tuple[int, str, bytes, str]] = []
    aligned_count = 0
    low_conf_count = 0
    failed_count = 0
    realigned = 0

    for p in photos:
        media_id = p["instagram_media_id"]
        day_num = int(p["day_number"])
        cap_date = str(p["capture_date"])
        row = full_rows.get(p["id"], p)
        key = f"aligned/{media_id}.jpg"
        existing = cache.get("processed", key)
        meta = (existing or {}).get("metadata") or {}
        jpeg_bytes: bytes | None = None
        status = str(meta.get("alignment_status") or "")
        # Portraits aligned before this metadata existed carry no source hash; originals are
        # immutable, so they count as current when their stored size matches.
        same_source = "source_sha256" not in meta or meta.get("source_sha256") == row.get("sha256")
        stored_size = int(meta.get("target_size") or (existing or {}).get("width") or 0)
        if not full and existing is not None and same_source and stored_size == target_size and status:
            try:
                jpeg_bytes = storage.get_bytes("processed", key)
            except (FileNotFoundError, OSError):
                jpeg_bytes = None
        if jpeg_bytes is None:
            res = _align_and_record(repo, storage, row, assets.get(p["id"], []), target_size)
            jpeg_bytes, status = res.jpeg_bytes, res.status
            realigned += 1
        if status == "aligned":
            aligned_count += 1
        elif status == "low_confidence":
            low_conf_count += 1
        else:
            failed_count += 1
        aligned_frames.append((day_num, cap_date, jpeg_bytes, status))

    frame_sig = {id(f): _sha(f[2]) for f in aligned_frames}

    def _sig_for(frames: list[Any], *params: Any) -> str:
        return _signature(*params, *[f"{f[0]}:{f[1]}:{frame_sig.get(id(f)) or _sha(f[2])}" for f in frames])

    usable = [f for f in aligned_frames if f[3] != "failed"] or aligned_frames

    # Rolling average snapshots (7d, 30d, 60d, 90d)
    rolling_generated: list[str] = []
    for window in (7, 30, 60, 90):
        if len(usable) >= min(window, 3):
            subset = usable[-window:]
            key = f"composites/rolling-{window}d.jpg"
            sig = _sig_for(subset, "rolling", window, target_size)
            rolling_generated.append(key)
            if cache.is_current("processed", key, sig):
                continue
            comp_bytes = compute_average_composite([f[2] for f in subset], target_size=(target_size, target_size))
            _record_processed_asset(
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
                    "input_signature": sig,
                },
            )

    # Group frames per month and per year
    by_month: dict[str, list[tuple[int, str, bytes]]] = defaultdict(list)
    by_year: dict[str, list[tuple[int, str, bytes]]] = defaultdict(list)
    any_usable = any(f[3] != "failed" for f in aligned_frames)
    for frame in aligned_frames:
        day_num, cap_date, jpg_bytes, status = frame
        if status != "failed" or not any_usable:
            item = (day_num, cap_date, jpg_bytes)
            frame_sig[id(item)] = frame_sig[id(frame)]
            by_month[cap_date[:7]].append(item)
            by_year[cap_date[:4]].append(item)

    month_sigs: dict[str, str] = {}
    for ym, items in sorted(by_month.items()):
        sig = _sig_for(items, "month", ym, target_size)
        month_sigs[ym] = sig
        if not cache.is_current("processed", f"composites/monthly-{ym}.jpg", sig):
            m_comp = compute_average_composite([i[2] for i in items], target_size=(target_size, target_size))
            _record_processed_asset(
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
                    "input_signature": sig,
                },
            )
        if not cache.is_current("contact-sheets", f"monthly/{ym}.jpg", sig):
            sheet_bytes, sheet_size = generate_contact_sheet(items, title=f"MONTH {ym}", columns=6, cell_size=200)
            _record_processed_asset(
                repo,
                storage,
                bucket="contact-sheets",
                key=f"monthly/{ym}.jpg",
                data=sheet_bytes,
                asset_kind="contact_sheet",
                size=sheet_size,
                metadata={
                    "period_key": ym,
                    "label": f"Contact Sheet {ym}",
                    "frame_count": len(items),
                    "input_signature": sig,
                },
            )

    year_sigs: dict[str, str] = {}
    for yr, items in sorted(by_year.items()):
        sig = _sig_for(items, "year", yr, target_size)
        year_sigs[yr] = sig
        if not cache.is_current("processed", f"composites/annual-{yr}.jpg", sig):
            a_comp = compute_average_composite([i[2] for i in items], target_size=(target_size, target_size))
            _record_processed_asset(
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
                    "input_signature": sig,
                },
            )
        if not cache.is_current("contact-sheets", f"annual/{yr}.jpg", sig):
            sheet_bytes, sheet_size = generate_contact_sheet(items, title=f"EDITION {yr}", columns=12, cell_size=140)
            _record_processed_asset(
                repo,
                storage,
                bucket="contact-sheets",
                key=f"annual/{yr}.jpg",
                data=sheet_bytes,
                asset_kind="contact_sheet",
                size=sheet_size,
                metadata={
                    "period_key": yr,
                    "label": f"{yr} Annual Contact Sheet",
                    "frame_count": len(items),
                    "input_signature": sig,
                },
            )

    videos_generated: list[str] = []
    ffmpeg_bin = find_ffmpeg_binary() if render_videos else None
    if render_videos and ffmpeg_bin is not None:
        import tempfile

        def _store_film(path: Path, key: str, width: int, metadata: dict[str, Any]) -> None:
            _record_processed_asset(
                repo,
                storage,
                bucket="films",
                key=key,
                data=path.read_bytes(),
                asset_kind="video",
                size=(width, width),
                metadata=metadata,
                content_type="video/mp4",
            )
            path.unlink(missing_ok=True)

        with tempfile.TemporaryDirectory() as td:
            tmp_dir = Path(td)
            for yr, items in sorted(by_year.items()):
                base_sig = year_sigs[yr]

                # 1. Chronological aligned film
                key = f"{yr}-chronological.mp4"
                sig = _signature(base_sig, "chronological", fps)
                videos_generated.append(key)
                if not cache.is_current("films", key, sig):
                    out = tmp_dir / key
                    res = render_video_sequence(
                        items, out, fps=fps, resolution=720, ffmpeg_bin=ffmpeg_bin,
                        subtitle_prefix="CHRONOLOGICAL ARCHIVE",
                    )
                    _store_film(out, key, 720, {
                        "variant": "chronological",
                        "period_key": yr,
                        "label": f"{yr} Chronological Portrait Film",
                        "frame_count": res["frame_count"],
                        "fps": fps,
                        "input_signature": sig,
                    })

                # 2. Moving average films (30-day and 60-day), streamed frame by frame
                for window_days, variant_key, title_txt in (
                    (30, "30d_moving_avg", "30-DAY MOVING AVERAGE"),
                    (60, "60d_moving_avg", "60-DAY MOVING AVERAGE"),
                ):
                    if len(items) < window_days:
                        continue
                    slug = variant_key.replace("_", "-")
                    key = f"{yr}-{slug}.mp4"
                    sig = _signature(base_sig, variant_key, fps)
                    videos_generated.append(key)
                    if cache.is_current("films", key, sig):
                        continue
                    moving_frames = _moving_average_frames(items, window_days)
                    out = tmp_dir / key
                    res = render_video_sequence(
                        moving_frames, out, fps=fps, resolution=512, ffmpeg_bin=ffmpeg_bin,
                        subtitle_prefix=title_txt,
                    )
                    del moving_frames
                    _store_film(out, key, 512, {
                        "variant": variant_key,
                        "computational_composite": True,
                        "period_key": yr,
                        "label": f"{yr} {window_days}-Day Moving Average Film",
                        "frame_count": res["frame_count"],
                        "fps": fps,
                        "input_signature": sig,
                    })

                # 3. Monthly montage
                key = f"{yr}-monthly-montage.mp4"
                year_months = [ym for ym in sorted(by_month) if ym.startswith(yr)]
                sig = _signature(base_sig, "monthly_montage", fps, *[month_sigs[ym] for ym in year_months])
                if year_months:
                    videos_generated.append(key)
                if year_months and not cache.is_current("films", key, sig):
                    montage_frames: list[tuple[int, str, bytes]] = []
                    for ym in year_months:
                        m_items = by_month[ym]
                        m_comp_bytes = storage.get_bytes("processed", f"composites/monthly-{ym}.jpg")
                        montage_frames.extend([m_items[0], m_items[len(m_items) // 2], m_items[-1]])
                        for _ in range(max(3, fps // 2)):
                            montage_frames.append((m_items[-1][0], f"{ym} COMPOSITE", m_comp_bytes))
                    out = tmp_dir / key
                    res = render_video_sequence(
                        montage_frames, out, fps=max(6, fps // 2), resolution=640, ffmpeg_bin=ffmpeg_bin,
                        subtitle_prefix="MONTHLY MONTAGE",
                    )
                    _store_film(out, key, 640, {
                        "variant": "monthly_montage",
                        "period_key": yr,
                        "label": f"{yr} Monthly Montage",
                        "frame_count": res["frame_count"],
                        "fps": max(6, fps // 2),
                        "input_signature": sig,
                    })

                # 4. Annual documentary
                key = f"{yr}-annual-documentary.mp4"
                sig = _signature(base_sig, "annual_documentary", fps)
                videos_generated.append(key)
                if not cache.is_current("films", key, sig):
                    annual_comp_bytes = storage.get_bytes("processed", f"composites/annual-{yr}.jpg")
                    doc_frames = list(items) + [(items[-1][0], f"{yr} COMPOSITE", annual_comp_bytes)] * max(6, fps)
                    out = tmp_dir / key
                    res = render_video_sequence(
                        doc_frames, out, fps=fps, resolution=720, ffmpeg_bin=ffmpeg_bin,
                        subtitle_prefix=f"{yr} ANNUAL DOCUMENTARY",
                    )
                    _store_film(out, key, 720, {
                        "variant": "annual_documentary",
                        "period_key": yr,
                        "label": f"{yr} Annual Documentary",
                        "frame_count": res["frame_count"],
                        "fps": fps,
                        "input_signature": sig,
                    })

    return {
        "processed_count": len(photos),
        "aligned_count": aligned_count,
        "low_confidence_count": low_conf_count,
        "failed_count": failed_count,
        "realigned_count": realigned,
        "outputs_unchanged": cache.skipped,
        "rolling_composites": rolling_generated,
        "months": sorted(by_month.keys()),
        "years": sorted(by_year.keys()),
        "videos": videos_generated,
    }
