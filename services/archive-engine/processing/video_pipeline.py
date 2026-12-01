"""FFmpeg-based chronological film and moving-average documentary renderer."""

from __future__ import annotations

import io
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
from typing import Any

from PIL import Image, ImageDraw, ImageFont, ImageOps


def find_ffmpeg_binary() -> str | None:
    """Locate ffmpeg executable via FFMPEG_PATH, PATH, or WinGet packages directory."""
    env_bin = os.environ.get("FFMPEG_PATH")
    if env_bin and Path(env_bin).is_file():
        return env_bin
    which_bin = shutil.which("ffmpeg")
    if which_bin:
        return which_bin
    local_app = os.environ.get("LOCALAPPDATA")
    if local_app:
        winget_root = Path(local_app) / "Microsoft" / "WinGet" / "Packages"
        if winget_root.is_dir():
            for match in winget_root.rglob("ffmpeg.exe"):
                return str(match)
    return None


def _annotate_video_frame(
    jpg_bytes: bytes,
    day_number: int,
    capture_date: str,
    resolution: int,
    subtitle_prefix: str = "SAME.FACE.EVERYDAY",
) -> bytes:
    with Image.open(io.BytesIO(jpg_bytes)) as src:
        square = ImageOps.fit(ImageOps.exif_transpose(src).convert("RGB"), (resolution, resolution))
    draw = ImageDraw.Draw(square)
    font = ImageFont.load_default()
    bar_h = max(32, resolution // 18)
    draw.rectangle([(0, resolution - bar_h), (resolution, resolution)], fill=(10, 11, 13))
    draw.text(
        (14, resolution - bar_h + (bar_h // 3)),
        f"DAY {day_number:03d}  |  {capture_date}  |  {subtitle_prefix}",
        fill=(235, 232, 226),
        font=font,
    )
    out = io.BytesIO()
    square.save(out, format="JPEG", quality=90)
    return out.getvalue()


def render_video_sequence(
    frames: list[tuple[int, str, bytes]],
    output_mp4_path: str | Path,
    fps: int = 12,
    resolution: int = 720,
    ffmpeg_bin: str | None = None,
    subtitle_prefix: str = "SAME.FACE.EVERYDAY",
) -> dict[str, Any]:
    """Render an H.264 MP4 film from ordered (day_number, capture_date, jpeg_bytes) frames."""
    if not frames:
        raise ValueError("Cannot render video from empty frame list")
    binary = ffmpeg_bin or find_ffmpeg_binary()
    if not binary:
        raise FileNotFoundError("FFmpeg binary not available")

    out_path = Path(output_mp4_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    # Ensure even dimensions for yuv420p H.264
    even_res = resolution if resolution % 2 == 0 else resolution + 1

    with tempfile.TemporaryDirectory() as td:
        frame_dir = Path(td)
        for idx, (day_num, cap_date, raw_bytes) in enumerate(frames):
            annotated = _annotate_video_frame(
                raw_bytes,
                day_number=day_num,
                capture_date=cap_date,
                resolution=even_res,
                subtitle_prefix=subtitle_prefix,
            )
            (frame_dir / f"frame_{idx:05d}.jpg").write_bytes(annotated)

        cmd = [
            binary,
            "-y",
            "-framerate",
            str(fps),
            "-i",
            str(frame_dir / "frame_%05d.jpg"),
            "-c:v",
            "libx264",
            "-pix_fmt",
            "yuv420p",
            "-crf",
            "20",
            "-movflags",
            "+faststart",
            str(out_path),
        ]
        subprocess.run(cmd, check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)

    return {
        "output_path": str(out_path),
        "byte_size": out_path.stat().st_size,
        "frame_count": len(frames),
        "fps": fps,
        "resolution": even_res,
    }
