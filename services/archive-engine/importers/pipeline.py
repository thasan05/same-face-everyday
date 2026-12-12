"""Permanent idempotent Instagram import pipeline and chronology reconciliation."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from datetime import date
import hashlib
import io
import json
import logging
from pathlib import Path, PurePosixPath
from typing import Any

from PIL import Image, ImageOps

from importers.instagram_export import ExtractedInstagramPost, LoadedInstagramExport, load_instagram_export
from parsers.caption_parser import parse_caption
from parsers.chronology import (
    ChronologyRecordInput,
    DateOverride,
    EvaluatedChronologyRecord,
    validate_chronology,
)
from reports.audit_report import generate_audit_report
from storage.buckets import StorageBackend
from storage.db import SQLiteArchiveRepository


logger = logging.getLogger("sameface.import")

PUBLIC_PHOTO_ASSET_KINDS = ("display", "thumbnail", "aligned")

OWNER_FIXES_DIR = Path(__file__).resolve().parents[1] / "overrides"
NOV2026_FIXES_FILE = OWNER_FIXES_DIR / "2026-11-owner-fixes.json"


@dataclass
class ImportPreview:
    """Non-destructive dry-run preview before committing newly discovered exports."""

    source_path: str
    source_checksum: str | None
    already_imported: bool
    existing_count: int
    new_count: int
    duplicate_count: int
    unmatched_images: list[str]
    missing_days: list[int]
    conflicting_records: list[dict[str, Any]]
    unrecognized_captions: list[dict[str, Any]]
    new_records: list[dict[str, Any]]


@dataclass
class ImportRunResult:
    """Outcome summary returned after an idempotent import execution."""

    import_id: str
    status: str
    records_found: int
    records_added: int
    records_skipped: int
    warnings_count: int
    idempotent_skip: bool


def compute_dhash(image_bytes: bytes, hash_size: int = 8) -> str:
    """Compute a 64-bit difference perceptual hash (dHash) using Pillow."""
    with Image.open(io.BytesIO(image_bytes)) as img:
        gray = ImageOps.exif_transpose(img).convert("L").resize(
            (hash_size + 1, hash_size), Image.Resampling.LANCZOS
        )
        getter = getattr(gray, "get_flattened_data", gray.getdata)
        pixels = list(getter())
    bits = 0
    for row in range(hash_size):
        offset = row * (hash_size + 1)
        for col in range(hash_size):
            bits = (bits << 1) | (1 if pixels[offset + col] < pixels[offset + col + 1] else 0)
    return f"{bits:016x}"


def generate_sanitized_variants(
    raw_bytes: bytes,
    display_max_dim: int = 1600,
    thumb_max_dim: int = 480,
) -> tuple[bytes, tuple[int, int], bytes, tuple[int, int]]:
    """Produce EXIF-stripped display and thumbnail JPEGs from an original image."""
    with Image.open(io.BytesIO(raw_bytes)) as src:
        oriented = ImageOps.exif_transpose(src)
        rgb = Image.new("RGB", oriented.size)
        rgb.paste(oriented.convert("RGB"))

        def _resize_encode(max_dim: int, quality: int) -> tuple[bytes, tuple[int, int]]:
            copy_img = rgb.copy()
            copy_img.thumbnail((max_dim, max_dim), Image.Resampling.LANCZOS)
            out_buf = io.BytesIO()
            copy_img.save(out_buf, format="JPEG", quality=quality, optimize=True, progressive=True)
            return out_buf.getvalue(), copy_img.size

        display_bytes, display_size = _resize_encode(display_max_dim, 88)
        thumb_bytes, thumb_size = _resize_encode(thumb_max_dim, 82)
        return display_bytes, display_size, thumb_bytes, thumb_size


def _load_active_overrides(repo: SQLiteArchiveRepository) -> dict[str, DateOverride]:
    raw_map = repo.list_overrides()
    overrides: dict[str, DateOverride] = {}
    for media_id, row in raw_map.items():
        corr_date = date.fromisoformat(row["corrected_capture_date"]) if row["corrected_capture_date"] else None
        overrides[media_id] = DateOverride(
            media_id=media_id,
            corrected_day_number=row["corrected_day_number"],
            corrected_capture_date=corr_date,
            corrected_caption=row["corrected_caption"],
            reason=row["reason"],
            resolved_by=row["resolved_by"],
            resolved_at=row["updated_at"],
        )
    return overrides


def _read_raw_media_bytes(source: Path, account_prefix: str, rel_media_path: str) -> bytes:
    full_rel = account_prefix + rel_media_path
    if source.is_file() and source.suffix.lower() == ".zip":
        import zipfile

        with zipfile.ZipFile(source, "r") as zf:
            return zf.read(full_rel)
    return (source / full_rel).read_bytes()


def _source_checksum(source: Path, loaded: LoadedInstagramExport) -> str:
    if loaded.source_sha256:
        return loaded.source_sha256
    digest = hashlib.sha256()
    for p in sorted(loaded.posts, key=lambda x: x.instagram_media_id):
        digest.update(p.instagram_media_id.encode("utf-8"))
        digest.update(p.sha256.encode("utf-8"))
    return digest.hexdigest()


def preview_import(
    source: str | Path,
    repo: SQLiteArchiveRepository,
    project_start_date: date | None = None,
) -> ImportPreview:
    """Inspect an export against existing database state without mutating records."""
    settings = repo.get_settings()
    start_date = project_start_date or date.fromisoformat(settings["project_start_date"])
    loaded = load_instagram_export(source)
    checksum = _source_checksum(Path(source), loaded)
    already = repo.get_completed_import_by_checksum(checksum) is not None

    overrides = _load_active_overrides(repo)
    report = generate_audit_report(loaded, project_start_date=start_date, overrides=overrides)

    existing_ids = {p["instagram_media_id"] for p in repo.list_photos()}
    new_records: list[dict[str, Any]] = []
    dup_count = 0
    for rec in report.chronology.records:
        if rec.media_id in existing_ids:
            dup_count += 1
        else:
            new_records.append(
                {
                    "media_id": rec.media_id,
                    "day_number": rec.effective_day_number,
                    "capture_date": rec.effective_capture_date.isoformat() if rec.effective_capture_date else None,
                    "original_caption": rec.original_caption,
                    "verification_status": rec.verification_status,
                }
            )

    conflicts = [
        {
            "media_id": r.media_id,
            "day_number": r.effective_day_number,
            "capture_date": r.effective_capture_date.isoformat() if r.effective_capture_date else None,
            "expected_date": r.expected_capture_date.isoformat() if r.expected_capture_date else None,
            "original_caption": r.original_caption,
            "warnings": r.warning_codes,
        }
        for r in report.chronology.records
        if r.verification_status != "verified"
    ]

    return ImportPreview(
        source_path=str(source),
        source_checksum=checksum,
        already_imported=already,
        existing_count=len(existing_ids),
        new_count=len(new_records),
        duplicate_count=dup_count,
        unmatched_images=report.unreferenced_images,
        missing_days=report.chronology.missing_days,
        conflicting_records=conflicts,
        unrecognized_captions=report.unrecognized_captions,
        new_records=new_records,
    )


def run_import(
    source: str | Path,
    repo: SQLiteArchiveRepository,
    storage: StorageBackend,
    auto_publish_verified: bool | None = None,
    source_drive_id: str | None = None,
    project_start_date: date | None = None,
) -> ImportRunResult:
    """Import an Instagram export transactionally and idempotently."""
    src_path = Path(source)
    settings = repo.get_settings()
    start_date = project_start_date or date.fromisoformat(settings["project_start_date"])
    if auto_publish_verified is None:
        auto_publish_verified = bool(settings["publication_defaults"].get("auto_publish_verified", True))

    loaded = load_instagram_export(src_path)
    checksum = _source_checksum(src_path, loaded)

    prior = repo.get_completed_import_by_checksum(checksum)
    if prior is not None:
        return ImportRunResult(
            import_id=prior["id"],
            status=prior["import_status"],
            records_found=len(loaded.posts),
            records_added=0,
            records_skipped=len(loaded.posts),
            warnings_count=prior["warnings_count"],
            idempotent_skip=True,
        )

    import_id = repo.create_import(
        source_name=src_path.name,
        source_type=loaded.source_type,
        source_checksum=checksum,
        source_drive_id=source_drive_id,
    )

    try:
        overrides = _load_active_overrides(repo)
        posts_by_id: dict[str, ExtractedInstagramPost] = {p.instagram_media_id: p for p in loaded.posts}

        # Stage storage objects first? No — verify & store into buckets inside try block;
        # only commit DB transaction after storage writes succeed.
        # Note: Originals are content-addressed/immutable by media_id; if a failure happens mid-way,
        # DB rolls back completely so partial records are never committed.
        audit = generate_audit_report(loaded, project_start_date=start_date, overrides=overrides)
        evaluated_map: dict[str, EvaluatedChronologyRecord] = {
            r.media_id: r for r in audit.chronology.records
        }

        added = 0
        skipped = 0
        unchanged = 0
        originals_preserved: list[str] = []
        assets_by_media: dict[str, list[dict[str, Any]]] = {}
        raw_cache: dict[str, bytes] = {}

        existing_photos = {p["instagram_media_id"]: p for p in repo.list_photos()}
        photo_media_by_id = {p["id"]: p["instagram_media_id"] for p in existing_photos.values()}
        existing_originals: dict[str, dict[str, Any]] = {}
        for a in repo.list_assets(["original"]):
            mid = photo_media_by_id.get(a.get("photo_id") or "")
            if mid:
                existing_originals[mid] = a

        for media_id, post in posts_by_id.items():
            prior_photo = existing_photos.get(media_id)
            prior_original = existing_originals.get(media_id)
            if (
                prior_photo is not None
                and prior_original is not None
                and post.sha256
                and prior_photo["sha256"] == post.sha256
                and prior_original["sha256"] == post.sha256
            ):
                # Monthly exports are cumulative: an unchanged photo needs no upload or re-encode.
                unchanged += 1
                assets_by_media[media_id] = []
                continue

            raw_bytes = _read_raw_media_bytes(src_path, loaded.account_root_prefix, post.media_path)
            actual_sha = hashlib.sha256(raw_bytes).hexdigest()
            if post.sha256 and actual_sha != post.sha256:
                raise ValueError(f"Checksum mismatch for {post.media_path}")

            if prior_original is not None and prior_original["sha256"] != actual_sha:
                # Originals are immutable: keep the archived file and flag the difference.
                originals_preserved.append(media_id)
                assets_by_media[media_id] = []
                post.private_metadata["_dhash"] = compute_dhash(raw_bytes)
                continue

            ext = PurePosixPath(post.media_path).suffix.lower() or ".jpg"
            orig_key = f"{media_id}{ext}"
            if prior_original is not None and storage.exists("originals", prior_original["storage_key"]):
                orig_asset = {k: prior_original[k] for k in ("storage_key", "byte_size", "sha256")}
            else:
                orig_obj = storage.put_bytes("originals", orig_key, raw_bytes, content_type="image/jpeg")
                orig_asset = {"storage_key": orig_obj.key, "byte_size": orig_obj.byte_size, "sha256": orig_obj.sha256}

            raw_cache[media_id] = raw_bytes
            post.private_metadata["_dhash"] = compute_dhash(raw_bytes)
            assets_by_media[media_id] = [
                {
                    "asset_kind": "original",
                    "bucket": "originals",
                    "storage_key": orig_asset["storage_key"],
                    "mime_type": "image/jpeg",
                    "width": post.dimensions[0] if post.dimensions else None,
                    "height": post.dimensions[1] if post.dimensions else None,
                    "byte_size": orig_asset["byte_size"],
                    "sha256": orig_asset["sha256"],
                    "is_public": False,
                }
            ]

        with repo.transaction() as conn:
            for media_id, post in posts_by_id.items():
                ev = evaluated_map[media_id]
                is_verified = ev.verification_status == "verified"
                pub_status = "published" if (is_verified and auto_publish_verified) else "pending"
                if media_id in existing_photos:
                    skipped += 1
                else:
                    added += 1

                priv_meta = dict(post.private_metadata)
                dhash_val = priv_meta.pop("_dhash", None)

                photo_id, _created = repo.upsert_photo_in_tx(
                    conn,
                    {
                        "instagram_media_id": media_id,
                        "day_number": ev.effective_day_number,
                        "capture_date": ev.effective_capture_date.isoformat() if ev.effective_capture_date else None,
                        "caption_date": (
                            ev.parsed.normalized_capture_date.isoformat()
                            if ev.parsed.normalized_capture_date
                            else None
                        ),
                        "published_at": post.published_at_naive.isoformat() if post.published_at_naive else None,
                        "published_at_raw": post.published_at_raw,
                        "timestamp_provenance": post.timestamp_provenance,
                        "original_caption": post.caption,
                        "parsed_extra_text": ev.parsed.extra_text,
                        "detected_caption_format": ev.parsed.detected_format,
                        "parsing_status": ev.parsed.parsing_status,
                        "parsing_confidence": ev.parsed.parsing_confidence,
                        "parser_version": ev.parsed.parser_version,
                        "source_export_id": import_id,
                        "source_filename": post.media_path,
                        "sha256": post.sha256,
                        "perceptual_hash": dhash_val,
                        "verification_status": ev.verification_status,
                        "publication_status": pub_status,
                    },
                )

                for asset in assets_by_media[media_id]:
                    asset_payload = dict(asset)
                    asset_payload["photo_id"] = photo_id
                    repo.upsert_asset_in_tx(conn, asset_payload)

                repo.upsert_metadata_in_tx(
                    conn,
                    photo_id=photo_id,
                    camera_metadata=post.camera_metadata,
                    private_metadata=priv_meta,
                    creation_time_raw=post.creation_time_raw,
                    update_time_raw=post.update_time_raw,
                    publish_mode=post.publish_mode,
                    has_binary_exif=post.has_binary_exif,
                )

            # Recompute full archive chronology (in case archive contains records from earlier exports)
            all_rows = conn.execute("SELECT * FROM photos").fetchall()
            chron_report = _validate_db_rows([dict(r) for r in all_rows], start_date, overrides)
            _sync_chronology_in_tx(
                conn,
                repo,
                chron_report=chron_report,
                import_id=import_id,
                auto_publish_verified=auto_publish_verified,
            )

            # Public copies for new or changed photos that are published after this import.
            # Done inside the transaction so a storage outage rolls the whole import back.
            if raw_cache:
                visible_rows = conn.execute(
                    "SELECT id, instagram_media_id, publication_status, verification_status FROM photos"
                ).fetchall()
                for row in visible_rows:
                    row_d = dict(row)
                    if row_d["instagram_media_id"] in raw_cache and is_publicly_visible(row_d):
                        write_public_variants(
                            repo, storage, row_d, raw_cache[row_d["instagram_media_id"]], conn=conn
                        )

            status = "completed_with_warnings" if chron_report.warnings else "completed"
            summary = {
                "unique_posts": len(loaded.posts),
                "format_counts": audit.format_counts,
                "missing_days": chron_report.missing_days,
                "duplicate_days": {str(k): v for k, v in chron_report.duplicate_days.items()},
                "verified_count": chron_report.verified_count,
                "conflict_count": chron_report.conflict_count,
                "unchanged_photos": unchanged,
                "originals_preserved": originals_preserved,
            }
            repo.finalize_import(
                conn,
                import_id=import_id,
                status=status,
                records_found=len(loaded.posts),
                records_added=added,
                records_skipped=skipped,
                warnings_count=len(chron_report.warnings),
                audit_summary=summary,
            )

        # Remove public copies of photos that are no longer published, and rebuild copies for
        # older photos this import just published. Deletes happen only after the commit.
        try:
            sync_public_assets(repo, storage)
        except Exception as exc:  # the import itself is committed; the next sync retries
            logger.warning("public asset sync after import %s failed: %s", import_id, exc)

        return ImportRunResult(
            import_id=import_id,
            status=status,
            records_found=len(loaded.posts),
            records_added=added,
            records_skipped=skipped,
            warnings_count=len(chron_report.warnings),
            idempotent_skip=False,
        )
    except Exception as exc:
        repo.mark_import_failed(import_id, str(exc))
        raise


def _validate_db_rows(
    rows: list[dict[str, Any]],
    start_date: date,
    overrides: dict[str, DateOverride],
):
    chron_inputs: list[ChronologyRecordInput] = []
    for r in rows:
        parsed = parse_caption(r["original_caption"], project_start_date=start_date)
        chron_inputs.append(
            ChronologyRecordInput(
                media_id=r["instagram_media_id"],
                source_filename=r["source_filename"],
                original_caption=r["original_caption"],
                published_at_raw=r["published_at_raw"],
                parsed=parsed,
            )
        )
    return validate_chronology(chron_inputs, project_start_date=start_date, overrides=overrides, min_expected_day=1)


def _sync_chronology_in_tx(
    conn: Any,
    repo: SQLiteArchiveRepository,
    chron_report: Any,
    import_id: str | None,
    auto_publish_verified: bool,
) -> None:
    photo_id_by_media = {
        r["instagram_media_id"]: (r["id"], r["publication_status"])
        for r in conn.execute("SELECT id, instagram_media_id, publication_status FROM photos").fetchall()
    }
    for ev in chron_report.records:
        pid, cur_pub = photo_id_by_media[ev.media_id]
        next_pub = cur_pub
        if cur_pub not in ("hidden", "archived"):
            if ev.verification_status == "verified" and auto_publish_verified:
                next_pub = "published"
            elif ev.verification_status != "verified":
                next_pub = "pending"
        conn.execute(
            """
            UPDATE photos
            SET day_number = ?, capture_date = ?, verification_status = ?, publication_status = ?
            WHERE id = ?
            """,
            (
                ev.effective_day_number,
                ev.effective_capture_date.isoformat() if ev.effective_capture_date else None,
                ev.verification_status,
                next_pub,
                pid,
            ),
        )

    warn_dicts = [
        {
            "photo_id": photo_id_by_media[w.media_id][0] if w.media_id and w.media_id in photo_id_by_media else None,
            "warning_type": w.warning_type,
            "severity": w.severity,
            "message": w.message,
            "day_number": w.day_number,
            "caption_date": w.caption_date,
            "expected_date": w.expected_date,
            "suggested_day_number": w.suggested_day_number,
        }
        for w in chron_report.warnings
    ]
    repo.replace_chronology_warnings_in_tx(conn, import_id=import_id, warnings=warn_dicts)


def recalculate_archive_chronology(
    repo: SQLiteArchiveRepository,
    auto_publish_verified: bool | None = None,
) -> dict[str, Any]:
    """Re-evaluate archive chronology after manual overrides or setting updates."""
    settings = repo.get_settings()
    if auto_publish_verified is None:
        auto_publish_verified = bool(settings["publication_defaults"].get("auto_publish_verified", True))
    start_date = date.fromisoformat(settings["project_start_date"])
    overrides = _load_active_overrides(repo)
    with repo.transaction() as conn:
        rows = [dict(r) for r in conn.execute("SELECT * FROM photos").fetchall()]
        chron_report = _validate_db_rows(rows, start_date, overrides)
        _sync_chronology_in_tx(
            conn,
            repo,
            chron_report=chron_report,
            import_id=None,
            auto_publish_verified=auto_publish_verified,
        )
    return {
        "verified_count": chron_report.verified_count,
        "conflict_count": chron_report.conflict_count,
        "needs_review_count": chron_report.needs_review_count,
        "missing_days": chron_report.missing_days,
        "warnings_count": len(chron_report.warnings),
    }


def apply_owner_override(
    repo: SQLiteArchiveRepository,
    instagram_media_id: str,
    corrected_day_number: int | None,
    corrected_capture_date: date | None,
    reason: str,
    actor: str = "owner",
    corrected_caption: str | None = None,
    approve_and_publish: bool = True,
) -> dict[str, Any]:
    """Record a persistent date override and recalculate archive chronology."""
    repo.upsert_override(
        instagram_media_id=instagram_media_id,
        corrected_day_number=corrected_day_number,
        corrected_capture_date=corrected_capture_date.isoformat() if corrected_capture_date else None,
        corrected_caption=corrected_caption,
        reason=reason,
        resolved_by=actor,
    )
    return recalculate_archive_chronology(repo, auto_publish_verified=approve_and_publish)


def apply_owner_nov2026_fixes(
    repo: SQLiteArchiveRepository,
    actor: str = "owner",
) -> dict[str, Any]:
    """Apply the owner's November 2026 corrections (Days 276, 288, 298) from overrides/."""
    return apply_override_file(repo, NOV2026_FIXES_FILE, actor=actor)


def is_publicly_visible(photo: dict[str, Any]) -> bool:
    return photo.get("publication_status") == "published" and photo.get("verification_status") == "verified"


def original_storage_key(photo: dict[str, Any], assets: list[dict[str, Any]]) -> str:
    """Key of the photo's original in the `originals` bucket (falls back to <media_id>.jpg)."""
    for a in assets:
        if a.get("asset_kind") == "original" and a.get("bucket") == "originals":
            return str(a["storage_key"])
    return f"{photo['instagram_media_id']}.jpg"


def write_public_variants(
    repo: SQLiteArchiveRepository,
    storage: StorageBackend,
    photo: dict[str, Any],
    raw_bytes: bytes,
    conn: Any = None,
) -> None:
    """Store EXIF-free display + thumbnail copies for a published photo and record them."""
    mid = photo["instagram_media_id"]
    disp_bytes, disp_size, thumb_bytes, thumb_size = generate_sanitized_variants(raw_bytes)
    disp_obj = storage.put_bytes("public-photos", f"display/{mid}.jpg", disp_bytes, content_type="image/jpeg")
    thumb_obj = storage.put_bytes("public-photos", f"thumb/{mid}.jpg", thumb_bytes, content_type="image/jpeg")
    if conn is not None:
        _record_variant_rows(repo, conn, photo, disp_obj, disp_size, thumb_obj, thumb_size)
        return
    with repo.transaction() as tx:
        _record_variant_rows(repo, tx, photo, disp_obj, disp_size, thumb_obj, thumb_size)


def _record_variant_rows(
    repo: SQLiteArchiveRepository,
    conn: Any,
    photo: dict[str, Any],
    disp_obj: Any,
    disp_size: tuple[int, int],
    thumb_obj: Any,
    thumb_size: tuple[int, int],
) -> None:
    if True:
        for kind, obj, size in (("display", disp_obj, disp_size), ("thumbnail", thumb_obj, thumb_size)):
            repo.upsert_asset_in_tx(
                conn,
                {
                    "photo_id": photo["id"],
                    "asset_kind": kind,
                    "bucket": "public-photos",
                    "storage_key": obj.key,
                    "mime_type": "image/jpeg",
                    "width": size[0],
                    "height": size[1],
                    "byte_size": obj.byte_size,
                    "sha256": obj.sha256,
                    "is_public": True,
                },
            )


def sync_public_assets(
    repo: SQLiteArchiveRepository,
    storage: StorageBackend,
    media_ids: list[str] | None = None,
    raw_cache: dict[str, bytes] | None = None,
) -> dict[str, int]:
    """Keep public buckets in step with publication status.

    Hidden, archived, pending or unverified photos lose their display, thumbnail and
    aligned copies (objects and rows), so a guessed URL returns nothing. Published
    photos that lack display/thumbnail copies get them rebuilt from the original.
    Aligned portraits for re-published photos come back on the next `process` run.
    """
    raw_cache = raw_cache or {}
    targets = set(media_ids) if media_ids else None
    assets_by_photo: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for a in repo.list_assets(["original", *PUBLIC_PHOTO_ASSET_KINDS]):
        if a.get("photo_id"):
            assets_by_photo[a["photo_id"]].append(a)

    removed = 0
    created = 0
    for photo in repo.list_photos():
        mid = photo["instagram_media_id"]
        if targets is not None and mid not in targets:
            continue
        assets = assets_by_photo.get(photo["id"], [])
        if not is_publicly_visible(photo):
            for a in assets:
                if a["asset_kind"] in PUBLIC_PHOTO_ASSET_KINDS:
                    storage.delete(a["bucket"], a["storage_key"])
                    repo.delete_asset(a["id"])
                    removed += 1
            continue
        kinds = {a["asset_kind"] for a in assets}
        if "display" in kinds and "thumbnail" in kinds and mid not in raw_cache:
            continue
        raw = raw_cache.get(mid)
        if raw is None:
            key = original_storage_key(photo, assets)
            if not storage.exists("originals", key):
                logger.warning("no original for published photo %s; cannot build public copies", mid)
                continue
            raw = storage.get_bytes("originals", key)
        write_public_variants(repo, storage, photo, raw)
        created += 1
    return {"public_copies_removed": removed, "public_copies_created": created}


def load_override_file(path: str | Path) -> list[dict[str, Any]]:
    """Read owner overrides from JSON: a list of {media_id, day_number, capture_date, reason}."""
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    items = data.get("overrides", data) if isinstance(data, dict) else data
    out: list[dict[str, Any]] = []
    for item in items:
        out.append(
            {
                "media_id": str(item["media_id"]),
                "day_number": int(item["day_number"]) if item.get("day_number") is not None else None,
                "capture_date": date.fromisoformat(item["capture_date"]) if item.get("capture_date") else None,
                "caption": item.get("caption"),
                "reason": str(item.get("reason") or "Owner override"),
            }
        )
    return out


def apply_override_file(
    repo: SQLiteArchiveRepository,
    path: str | Path,
    actor: str = "owner",
) -> dict[str, Any]:
    """Apply every override in a JSON file, then recalculate chronology once."""
    existing = _load_active_overrides(repo)
    for ov in load_override_file(path):
        prev = existing.get(ov["media_id"])
        repo.upsert_override(
            instagram_media_id=ov["media_id"],
            corrected_day_number=ov["day_number"],
            corrected_capture_date=ov["capture_date"].isoformat() if ov["capture_date"] else None,
            corrected_caption=ov["caption"] if ov["caption"] is not None else (prev.corrected_caption if prev else None),
            reason=ov["reason"],
            resolved_by=actor,
        )
    return recalculate_archive_chronology(repo, auto_publish_verified=True)
