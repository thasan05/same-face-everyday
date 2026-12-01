"""DOM-based Instagram export reader for ZIP archives and extracted directories.

Parses Instagram's HTML activity exports (posts_1.html, posts.html, profile_photos.html,
other_content.html, recently_deleted_content.html, stories.html, start_here.html) using
proper DOM structure rather than broad full-document regexes, deduplicates repeated
references using stable media identifiers, and preserves sensitive metadata separately.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
import hashlib
import html.parser
from pathlib import Path, PurePosixPath
import re
import struct
import zipfile


_IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".webp"}
_MEDIA_EXTS = _IMAGE_EXTS | {".mp4", ".mov"}
_INSTAGRAM_TS_FORMAT = "%b %d, %Y %I:%M %p"


@dataclass
class ExtractedInstagramPost:
    """Deduplicated Instagram post entry paired with media and metadata."""

    instagram_media_id: str
    media_path: str
    caption: str
    published_at_raw: str | None
    published_at_naive: datetime | None
    timestamp_provenance: str
    creation_time_raw: str | None = None
    update_time_raw: str | None = None
    publish_mode: str | None = None
    camera_metadata: dict[str, str] = field(default_factory=dict)
    private_metadata: dict[str, str] = field(default_factory=dict)
    sha256: str = ""
    file_size_bytes: int = 0
    dimensions: tuple[int, int] | None = None
    has_binary_exif: bool = False
    html_sources: list[str] = field(default_factory=list)
    html_reference_count: int = 0
    caption_discrepancy: str | None = None


@dataclass
class LoadedInstagramExport:
    """Complete result of inspecting an Instagram export ZIP or directory."""

    source_path: str
    source_type: str  # "zip" or "directory"
    source_sha256: str | None
    account_root_prefix: str
    export_metadata_text: str | None
    zip_entry_count: int
    total_jpg_count: int
    total_media_files: dict[str, dict[str, object]]
    posts: list[ExtractedInstagramPost]
    posts_1_html_card_count: int
    posts_html_card_count: int
    duplicate_html_references_count: int
    non_post_media_paths: dict[str, list[str]]
    unreferenced_media_paths: list[str]
    import_notes: list[str] = field(default_factory=list)


class _Posts1DOMParser(html.parser.HTMLParser):
    """DOM parser for Instagram `posts_1.html` post cards."""

    def __init__(self) -> None:
        super().__init__()
        self.cards: list[dict[str, object]] = []
        self._in_card = False
        self._card_depth = 0
        self._current: dict[str, object] | None = None
        self._in_h2 = False
        self._h2_buf: list[str] = []
        self._in_footer_ts = False
        self._ts_buf: list[str] = []
        self._in_td = False
        self._td_div_depth = 0
        self._td_key_buf: list[str] = []
        self._td_val_buf: list[str] = []
        self._td_part = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attr_map = dict(attrs)
        cls = attr_map.get("class") or ""

        if tag == "div":
            if not self._in_card and "uiBoxWhite" in cls and "_a6-g" in cls:
                self._in_card = True
                self._card_depth = 1
                self._current = {
                    "caption": "",
                    "media_refs": [],
                    "published_at_raw": None,
                    "table_meta": {},
                }
                return
            if self._in_card:
                self._card_depth += 1
                if "_3-94" in cls and "_a6-o" in cls:
                    self._in_footer_ts = True
                    self._ts_buf = []
                if self._in_td:
                    self._td_div_depth += 1
                    if self._td_div_depth == 1:
                        self._td_part += 1

        if not self._in_card or self._current is None:
            return

        if tag == "h2":
            self._in_h2 = True
            self._h2_buf = []
        elif tag == "img":
            src = attr_map.get("src")
            if src:
                self._current["media_refs"].append(src)
        elif tag == "a":
            href = attr_map.get("href")
            if href:
                self._current["media_refs"].append(href)
        elif tag == "td":
            self._in_td = True
            self._td_div_depth = 0
            self._td_part = 0
            self._td_key_buf = []
            self._td_val_buf = []

    def handle_endtag(self, tag: str) -> None:
        if not self._in_card or self._current is None:
            return

        if tag == "h2" and self._in_h2:
            self._in_h2 = False
            self._current["caption"] = "".join(self._h2_buf).strip()
        elif tag == "td" and self._in_td:
            self._in_td = False
            key = " ".join("".join(self._td_key_buf).split())
            val = " ".join("".join(self._td_val_buf).split())
            if key and val:
                self._current["table_meta"][key] = val
        elif tag == "div":
            if self._in_td and self._td_div_depth > 0:
                self._td_div_depth -= 1
            if self._in_footer_ts:
                self._in_footer_ts = False
                ts = " ".join("".join(self._ts_buf).split())
                if ts:
                    self._current["published_at_raw"] = ts
            self._card_depth -= 1
            if self._card_depth == 0:
                self.cards.append(self._current)
                self._current = None
                self._in_card = False

    def handle_data(self, data: str) -> None:
        if not self._in_card:
            return
        if self._in_h2:
            self._h2_buf.append(data)
        elif self._in_footer_ts:
            self._ts_buf.append(data)
        elif self._in_td:
            if self._td_part <= 1:
                self._td_key_buf.append(data)
            else:
                self._td_val_buf.append(data)


class _PostsHTMLDOMParser(html.parser.HTMLParser):
    """DOM parser for Instagram `posts.html` nested-table cards."""

    def __init__(self) -> None:
        super().__init__()
        self.cards: list[dict[str, object]] = []
        self._in_card = False
        self._card_depth = 0
        self._current: dict[str, object] | None = None
        self._in_footer_ts = False
        self._ts_buf: list[str] = []
        self._table_depth = 0
        self._in_outer_tr = False
        self._in_key_td = False
        self._in_val_td = False
        self._key_buf: list[str] = []
        self._val_buf: list[str] = []
        self._in_inner_td = False
        self._inner_td_div_depth = 0
        self._inner_td_part = 0
        self._inner_key_buf: list[str] = []
        self._inner_val_buf: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attr_map = dict(attrs)
        cls = attr_map.get("class") or ""

        if tag == "div":
            if not self._in_card and "uiBoxWhite" in cls and "_a6-g" in cls:
                self._in_card = True
                self._card_depth = 1
                self._current = {
                    "caption": None,
                    "media_refs": [],
                    "published_at_raw": None,
                    "fields": {},
                    "table_meta": {},
                }
                return
            if self._in_card:
                self._card_depth += 1
                if self._card_depth == 2 and "_3-94" in cls and "_a6-o" in cls:
                    self._in_footer_ts = True
                    self._ts_buf = []
                if self._in_inner_td:
                    self._inner_td_div_depth += 1
                    if self._inner_td_div_depth == 1:
                        self._inner_td_part += 1

        if not self._in_card or self._current is None:
            return

        if tag == "table":
            self._table_depth += 1
        elif tag == "tr" and self._table_depth == 1:
            self._in_outer_tr = True
            self._key_buf = []
            self._val_buf = []
        elif tag == "td":
            if self._table_depth == 1 and self._in_outer_tr:
                if "_a6_r" in cls:
                    self._in_val_td = True
                elif "_a6_q" in cls:
                    self._in_key_td = True
            elif self._table_depth >= 2:
                self._in_inner_td = True
                self._inner_td_div_depth = 0
                self._inner_td_part = 0
                self._inner_key_buf = []
                self._inner_val_buf = []
        elif tag == "img":
            src = attr_map.get("src")
            if src:
                self._current["media_refs"].append(src)
        elif tag == "a":
            href = attr_map.get("href")
            if href:
                self._current["media_refs"].append(href)

    def handle_endtag(self, tag: str) -> None:
        if not self._in_card or self._current is None:
            return

        if tag == "table" and self._table_depth > 0:
            self._table_depth -= 1
        elif tag == "td":
            if self._in_inner_td:
                self._in_inner_td = False
                k = " ".join("".join(self._inner_key_buf).split())
                v = " ".join("".join(self._inner_val_buf).split())
                if k and v:
                    self._current["table_meta"][k] = v
            elif self._table_depth == 1:
                self._in_key_td = False
                self._in_val_td = False
        elif tag == "tr" and self._table_depth == 1 and self._in_outer_tr:
            self._in_outer_tr = False
            k = " ".join("".join(self._key_buf).split())
            v = " ".join("".join(self._val_buf).split())
            if k:
                self._current["fields"][k] = v
                if k == "Caption" and v:
                    self._current["caption"] = v
        elif tag == "div":
            if self._in_inner_td and self._inner_td_div_depth > 0:
                self._inner_td_div_depth -= 1
            if self._in_footer_ts:
                self._in_footer_ts = False
                ts = " ".join("".join(self._ts_buf).split())
                if ts:
                    self._current["published_at_raw"] = ts
            self._card_depth -= 1
            if self._card_depth == 0:
                self.cards.append(self._current)
                self._current = None
                self._in_card = False

    def handle_data(self, data: str) -> None:
        if not self._in_card:
            return
        if self._in_footer_ts:
            self._ts_buf.append(data)
        elif self._in_inner_td:
            if self._inner_td_part <= 1:
                self._inner_key_buf.append(data)
            else:
                self._inner_val_buf.append(data)
        elif self._in_key_td:
            self._key_buf.append(data)
        elif self._in_val_td:
            self._val_buf.append(data)


class _MediaReferenceDOMParser(html.parser.HTMLParser):
    """DOM parser collecting media paths (`img/@src`, `a/@href`, `video/@src`) from auxiliary HTML."""

    def __init__(self) -> None:
        super().__init__()
        self.media_refs: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attr_map = dict(attrs)
        if tag in ("img", "video"):
            src = attr_map.get("src")
            if src:
                self.media_refs.append(src)
        elif tag == "a":
            href = attr_map.get("href")
            if href:
                self.media_refs.append(href)


class _TextExtractor(html.parser.HTMLParser):
    """Extracts visible text inside <body> while skipping <style>/<script>."""

    def __init__(self) -> None:
        super().__init__()
        self._skip = False
        self._in_body = False
        self._parts: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag == "body":
            self._in_body = True
        elif tag in ("style", "script"):
            self._skip = True

    def handle_endtag(self, tag: str) -> None:
        if tag == "body":
            self._in_body = False
        elif tag in ("style", "script"):
            self._skip = False

    def handle_data(self, data: str) -> None:
        if self._in_body and not self._skip:
            stripped = data.strip()
            if stripped:
                self._parts.append(stripped)

    def text(self) -> str:
        return " ".join(self._parts)


class _ExportReader:
    """Unified read-only interface over either an Instagram ZIP or an extracted directory."""

    def __init__(self, source: Path) -> None:
        self.source = source
        self._zf: zipfile.ZipFile | None = None
        if source.is_file() and source.suffix.lower() == ".zip":
            self.source_type = "zip"
            self._zf = zipfile.ZipFile(source, "r")
            self._files = [i.filename for i in self._zf.infolist() if not i.is_dir()]
        elif source.is_dir():
            self.source_type = "directory"
            self._files = [
                p.relative_to(source).as_posix()
                for p in source.rglob("*")
                if p.is_file()
            ]
        else:
            raise FileNotFoundError(f"Unsupported Instagram export path: {source}")

    def close(self) -> None:
        if self._zf is not None:
            self._zf.close()
            self._zf = None

    def __enter__(self) -> "_ExportReader":
        return self

    def __exit__(self, *args: object) -> None:
        self.close()

    def list_files(self) -> list[str]:
        return self._files

    def read_bytes(self, rel_path: str) -> bytes:
        if self._zf is not None:
            return self._zf.read(rel_path)
        return (self.source / rel_path).read_bytes()

    def read_text(self, rel_path: str) -> str:
        return self.read_bytes(rel_path).decode("utf-8", errors="replace")


def _normalize_media_ref(raw_ref: str) -> str:
    cleaned = raw_ref.strip().lstrip("./")
    if cleaned.startswith("media/"):
        return cleaned
    idx = cleaned.find("media/")
    return cleaned[idx:] if idx != -1 else cleaned


def _extract_media_id(media_path: str) -> str:
    stem = PurePosixPath(media_path).stem
    if stem:
        return stem
    return hashlib.sha256(media_path.encode("utf-8")).hexdigest()[:16]


def _parse_instagram_timestamp(raw_ts: str | None) -> datetime | None:
    if not raw_ts:
        return None
    try:
        return datetime.strptime(raw_ts.strip(), _INSTAGRAM_TS_FORMAT)
    except ValueError:
        return None


def _jpeg_dimensions_and_exif(data: bytes) -> tuple[tuple[int, int] | None, bool]:
    has_exif = b"Exif\x00\x00" in data[:65536]
    if len(data) < 4 or data[:2] != b"\xff\xd8":
        return None, has_exif

    i = 2
    n = len(data)
    while i < n:
        if data[i] != 0xFF:
            break
        while i < n and data[i] == 0xFF:
            i += 1
        if i >= n:
            break
        marker = data[i]
        i += 1
        if marker in (0xD8, 0xD9, 0xDA) or (0xD0 <= marker <= 0xD7):
            if marker == 0xDA:
                break
            continue
        if i + 2 > n:
            break
        seg_len = struct.unpack(">H", data[i : i + 2])[0]
        if marker in (0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF):
            if i + 7 <= n:
                h, w = struct.unpack(">HH", data[i + 3 : i + 7])
                return (w, h), has_exif
        i += seg_len
    return None, has_exif


def _detect_account_root(files: list[str]) -> str:
    markers = (
        "your_instagram_activity/media/posts_1.html",
        "your_instagram_activity/media/posts.html",
        "start_here.html",
    )
    for marker in markers:
        for path in files:
            if path.endswith(marker):
                return path[: len(path) - len(marker)]
    raise ValueError("Could not locate Instagram activity HTML files in export.")


def _compute_file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


_PUBLIC_CAMERA_KEYS = {
    "ISO speed",
    "Focal length",
    "Lens model",
    "Lens make",
    "Software",
    "Scene type",
    "Camera position",
    "Source type",
    "Aperture",
    "Shutter speed",
    "Metering mode",
    "Date",
    "Date taken",
}

_PRIVATE_META_KEYS = {"Device ID", "Latitude", "Longitude"}


def _split_camera_and_private_meta(
    raw_meta: dict[str, str], extra_fields: dict[str, str] | None = None
) -> tuple[dict[str, str], dict[str, str]]:
    cam: dict[str, str] = {}
    priv: dict[str, str] = {}
    for k, v in raw_meta.items():
        if k in _PRIVATE_META_KEYS:
            priv[k] = v
        elif k in _PUBLIC_CAMERA_KEYS:
            cam[k] = v
    if extra_fields:
        for k in ("Latitude", "Longitude", "Device ID", "How you opened the camera", "How you opened the camera from the browser"):
            if k in extra_fields:
                priv[k] = extra_fields[k]
    return cam, priv


def load_instagram_export(source: str | Path) -> LoadedInstagramExport:
    """Inspect and load an Instagram export ZIP or extracted folder into deduplicated posts."""
    source_path = Path(source)
    source_sha256 = _compute_file_sha256(source_path) if source_path.is_file() else None

    with _ExportReader(source_path) as reader:
        all_files = reader.list_files()
        account_prefix = _detect_account_root(all_files)

        # Inventory media files under account root
        media_inventory: dict[str, dict[str, object]] = {}
        total_jpg_count = 0
        for full_path in all_files:
            if not full_path.startswith(account_prefix):
                continue
            rel = full_path[len(account_prefix) :]
            ext = PurePosixPath(rel).suffix.lower()
            if ext in (".jpg", ".jpeg"):
                total_jpg_count += 1
            if rel.startswith("media/") and ext in _MEDIA_EXTS:
                raw_bytes = reader.read_bytes(full_path)
                dims, has_exif = (
                    _jpeg_dimensions_and_exif(raw_bytes)
                    if ext in (".jpg", ".jpeg")
                    else (None, False)
                )
                media_inventory[rel] = {
                    "sha256": hashlib.sha256(raw_bytes).hexdigest(),
                    "size_bytes": len(raw_bytes),
                    "dimensions": dims,
                    "has_binary_exif": has_exif,
                }

        # Parse start_here.html if present
        export_metadata_text: str | None = None
        start_here_rel = account_prefix + "start_here.html"
        if start_here_rel in all_files:
            ext_parser = _TextExtractor()
            ext_parser.feed(reader.read_text(start_here_rel))
            export_metadata_text = ext_parser.text()

        # Parse posts_1.html and posts.html
        posts_by_media: dict[str, ExtractedInstagramPost] = {}
        total_post_media_refs = 0
        posts_1_count = 0
        posts_count = 0

        posts_1_rel = account_prefix + "your_instagram_activity/media/posts_1.html"
        if posts_1_rel in all_files:
            p1 = _Posts1DOMParser()
            p1.feed(reader.read_text(posts_1_rel))
            posts_1_count = len(p1.cards)
            for card in p1.cards:
                media_refs = [_normalize_media_ref(r) for r in card["media_refs"] if "media/" in r]
                unique_card_media = list(dict.fromkeys(media_refs))
                total_post_media_refs += len(media_refs)
                for mpath in unique_card_media:
                    inv = media_inventory.get(mpath, {})
                    cam, priv = _split_camera_and_private_meta(card["table_meta"])
                    ts_raw = card["published_at_raw"]
                    media_id = _extract_media_id(mpath)
                    if mpath not in posts_by_media:
                        posts_by_media[mpath] = ExtractedInstagramPost(
                            instagram_media_id=media_id,
                            media_path=mpath,
                            caption=card["caption"],
                            published_at_raw=ts_raw,
                            published_at_naive=_parse_instagram_timestamp(ts_raw),
                            timestamp_provenance="instagram_html_export_unlabeled_tz",
                            camera_metadata=cam,
                            private_metadata=priv,
                            sha256=str(inv.get("sha256", "")),
                            file_size_bytes=int(inv.get("size_bytes", 0)),
                            dimensions=inv.get("dimensions"),  # type: ignore[arg-type]
                            has_binary_exif=bool(inv.get("has_binary_exif", False)),
                            html_sources=["posts_1.html"],
                            html_reference_count=len([r for r in media_refs if r == mpath]),
                        )
                    else:
                        existing = posts_by_media[mpath]
                        existing.html_reference_count += len([r for r in media_refs if r == mpath])

        posts_rel = account_prefix + "your_instagram_activity/media/posts.html"
        if posts_rel in all_files:
            ph = _PostsHTMLDOMParser()
            ph.feed(reader.read_text(posts_rel))
            posts_count = len(ph.cards)
            for card in ph.cards:
                media_refs = [_normalize_media_ref(r) for r in card["media_refs"] if "media/" in r]
                unique_card_media = list(dict.fromkeys(media_refs))
                total_post_media_refs += len(media_refs)
                fields: dict[str, str] = card["fields"]  # type: ignore[assignment]
                caption = str(card["caption"] or "")
                for mpath in unique_card_media:
                    inv = media_inventory.get(mpath, {})
                    cam, priv = _split_camera_and_private_meta(card["table_meta"], fields)  # type: ignore[arg-type]
                    ts_raw = card["published_at_raw"]
                    media_id = _extract_media_id(mpath)
                    if mpath not in posts_by_media:
                        posts_by_media[mpath] = ExtractedInstagramPost(
                            instagram_media_id=media_id,
                            media_path=mpath,
                            caption=caption,
                            published_at_raw=ts_raw,  # type: ignore[arg-type]
                            published_at_naive=_parse_instagram_timestamp(ts_raw),  # type: ignore[arg-type]
                            timestamp_provenance="instagram_html_export_unlabeled_tz",
                            creation_time_raw=fields.get("Creation time"),
                            update_time_raw=fields.get("Update time"),
                            publish_mode=fields.get("Publish mode"),
                            camera_metadata=cam,
                            private_metadata=priv,
                            sha256=str(inv.get("sha256", "")),
                            file_size_bytes=int(inv.get("size_bytes", 0)),
                            dimensions=inv.get("dimensions"),  # type: ignore[arg-type]
                            has_binary_exif=bool(inv.get("has_binary_exif", False)),
                            html_sources=["posts.html"],
                            html_reference_count=len([r for r in media_refs if r == mpath]),
                        )
                    else:
                        existing = posts_by_media[mpath]
                        if "posts.html" not in existing.html_sources:
                            existing.html_sources.append("posts.html")
                        existing.html_reference_count += len([r for r in media_refs if r == mpath])
                        existing.creation_time_raw = existing.creation_time_raw or fields.get("Creation time")
                        existing.update_time_raw = existing.update_time_raw or fields.get("Update time")
                        existing.publish_mode = existing.publish_mode or fields.get("Publish mode")
                        existing.camera_metadata.update({k: v for k, v in cam.items() if k not in existing.camera_metadata})
                        existing.private_metadata.update({k: v for k, v in priv.items() if k not in existing.private_metadata})
                        if caption and existing.caption and caption != existing.caption:
                            existing.caption_discrepancy = f"posts.html={caption!r} vs posts_1.html={existing.caption!r}"

        # Classify non-post media referenced in auxiliary HTML files
        non_post_media: dict[str, list[str]] = {}
        aux_files = {
            "profile_photos.html": "your_instagram_activity/media/profile_photos.html",
            "other_content.html": "your_instagram_activity/media/other_content.html",
            "recently_deleted_content.html": "your_instagram_activity/media/recently_deleted_content.html",
            "stories.html": "your_instagram_activity/media/stories.html",
        }
        for label, rel_html in aux_files.items():
            full_html = account_prefix + rel_html
            if full_html not in all_files:
                continue
            aux_parser = _MediaReferenceDOMParser()
            aux_parser.feed(reader.read_text(full_html))
            for raw_ref in aux_parser.media_refs:
                norm = _normalize_media_ref(raw_ref)
                if norm in media_inventory and norm not in posts_by_media:
                    non_post_media.setdefault(norm, [])
                    if label not in non_post_media[norm]:
                        non_post_media[norm].append(label)

        unreferenced = sorted(
            mpath
            for mpath in media_inventory
            if mpath not in posts_by_media and mpath not in non_post_media
        )

        unique_post_count = len(posts_by_media)
        duplicate_refs = max(0, total_post_media_refs - unique_post_count)

        return LoadedInstagramExport(
            source_path=str(source_path),
            source_type=reader.source_type,
            source_sha256=source_sha256,
            account_root_prefix=account_prefix,
            export_metadata_text=export_metadata_text,
            zip_entry_count=len(all_files),
            total_jpg_count=total_jpg_count,
            total_media_files=media_inventory,
            posts=list(posts_by_media.values()),
            posts_1_html_card_count=posts_1_count,
            posts_html_card_count=posts_count,
            duplicate_html_references_count=duplicate_refs,
            non_post_media_paths=non_post_media,
            unreferenced_media_paths=unreferenced,
        )
