"""Idempotent migration tool syncing local SQLite + filesystem buckets to Postgres & Cloud Storage."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, as_completed
import json
import mimetypes
from pathlib import Path
import sqlite3
from typing import Any

from storage.buckets import ALLOWED_BUCKETS, LocalBucketStorage, StorageBackend


def _parse_json(raw: Any, default: Any) -> str:
    if raw is None:
        return json.dumps(default)
    if isinstance(raw, (dict, list)):
        return json.dumps(raw)
    try:
        json.loads(str(raw))
        return str(raw)
    except Exception:
        return json.dumps(default)


def _guess_mime(key: str) -> str:
    lower = key.lower()
    if lower.endswith((".jpg", ".jpeg")):
        return "image/jpeg"
    if lower.endswith(".png"):
        return "image/png"
    if lower.endswith(".webp"):
        return "image/webp"
    if lower.endswith(".mp4"):
        return "video/mp4"
    guessed, _ = mimetypes.guess_type(key)
    return guessed or "application/octet-stream"


MIGRATIONS_DIR = Path(__file__).resolve().parents[3] / "database" / "migrations"


def apply_migrations(database_url: str, migrations_dir: Path | None = None) -> list[str]:
    """Apply every database/migrations/*.sql file in name order (each file is idempotent)."""
    import psycopg

    mig_dir = migrations_dir or MIGRATIONS_DIR
    files = sorted(mig_dir.glob("*.sql"))
    if not files:
        raise FileNotFoundError(f"No migrations found in {mig_dir}")
    applied: list[str] = []
    with psycopg.connect(database_url) as pg:
        with pg.transaction():
            for sql_file in files:
                pg.execute(sql_file.read_text(encoding="utf-8"))
                applied.append(sql_file.name)
    return applied


def sync_local_archive_to_cloud(
    data_dir: Path,
    database_url: str,
    storage: StorageBackend,
    force_upload: bool = False,
    apply_schema: bool = True,
    overwrite: bool = False,
) -> dict[str, Any]:
    """Copy the local SQLite archive and its 5 buckets into Postgres + cloud storage.

    Postgres is the production source of truth, so by default this only inserts rows
    that are missing there: admin edits made on the live site (publication status,
    overrides, settings) are never replaced by older local values. Pass
    `overwrite=True` to force the local values for rows that already exist.
    """
    import psycopg
    from psycopg.rows import dict_row

    db_path = data_dir / "archive.db"
    if not db_path.is_file():
        raise FileNotFoundError(f"Local archive database not found at {db_path}")

    local_conn = sqlite3.connect(db_path)
    local_conn.row_factory = sqlite3.Row
    try:
        settings_rows = [dict(r) for r in local_conn.execute("SELECT * FROM project_settings").fetchall()]
        import_rows = [dict(r) for r in local_conn.execute("SELECT * FROM imports ORDER BY created_at ASC").fetchall()]
        photo_rows = [dict(r) for r in local_conn.execute("SELECT * FROM photos ORDER BY created_at ASC").fetchall()]
        meta_rows = [dict(r) for r in local_conn.execute("SELECT * FROM photo_metadata").fetchall()]
        override_rows = [dict(r) for r in local_conn.execute("SELECT * FROM date_overrides").fetchall()]
        asset_rows = [dict(r) for r in local_conn.execute("SELECT * FROM photo_assets").fetchall()]
        warning_rows = [dict(r) for r in local_conn.execute("SELECT * FROM chronology_warnings").fetchall()]
        audit_rows = [dict(r) for r in local_conn.execute("SELECT * FROM audit_logs").fetchall()]
    finally:
        local_conn.close()

    import_id_map: dict[str, str] = {}
    photo_id_map: dict[str, str] = {}
    photos_kept = 0

    with psycopg.connect(database_url, row_factory=dict_row) as pg:
        with pg.transaction():
            reg = pg.execute("SELECT to_regclass('public.photos') AS tbl").fetchone()
            if apply_schema or (reg and reg["tbl"] is None):
                for sql_file in sorted(MIGRATIONS_DIR.glob("*.sql")):
                    pg.execute(sql_file.read_text(encoding="utf-8"))

            conflict_photos = (
                """ON CONFLICT (instagram_media_id) DO UPDATE SET
                      day_number = EXCLUDED.day_number,
                      capture_date = EXCLUDED.capture_date,
                      caption_date = EXCLUDED.caption_date,
                      verification_status = EXCLUDED.verification_status,
                      publication_status = EXCLUDED.publication_status,
                      source_export_id = COALESCE(EXCLUDED.source_export_id, public.photos.source_export_id)"""
                if overwrite
                else "ON CONFLICT (instagram_media_id) DO NOTHING"
            )
            conflict_meta = (
                """ON CONFLICT (photo_id) DO UPDATE SET
                      camera_metadata = EXCLUDED.camera_metadata,
                      private_metadata = EXCLUDED.private_metadata,
                      has_binary_exif = EXCLUDED.has_binary_exif"""
                if overwrite
                else "ON CONFLICT (photo_id) DO NOTHING"
            )
            conflict_overrides = (
                """ON CONFLICT (instagram_media_id) DO UPDATE SET
                      photo_id = EXCLUDED.photo_id,
                      corrected_day_number = EXCLUDED.corrected_day_number,
                      corrected_capture_date = EXCLUDED.corrected_capture_date,
                      corrected_caption = EXCLUDED.corrected_caption,
                      reason = EXCLUDED.reason,
                      resolved_by = EXCLUDED.resolved_by,
                      active = EXCLUDED.active"""
                if overwrite
                else "ON CONFLICT (instagram_media_id) DO NOTHING"
            )
            conflict_assets = (
                """ON CONFLICT (bucket, storage_key) DO UPDATE SET
                      photo_id = EXCLUDED.photo_id,
                      byte_size = EXCLUDED.byte_size,
                      sha256 = EXCLUDED.sha256,
                      is_public = EXCLUDED.is_public,
                      metadata = EXCLUDED.metadata"""
                if overwrite
                else "ON CONFLICT (bucket, storage_key) DO NOTHING"
            )

            # 1. project_settings singleton
            if settings_rows:
                s = settings_rows[0]
                existing_set = pg.execute("SELECT id FROM public.project_settings LIMIT 1").fetchone()
                if existing_set and not overwrite:
                    pass
                elif existing_set:
                    pg.execute(
                        """
                        UPDATE public.project_settings
                        SET project_start_date = %s, timezone = %s, current_edition = %s,
                            polling_interval_seconds = %s, gdrive_folder_id = %s,
                            storage_config = %s::jsonb, publication_defaults = %s::jsonb,
                            notification_config = %s::jsonb, updated_at = now()
                        WHERE id = %s
                        """,
                        (
                            s["project_start_date"],
                            s["timezone"],
                            s["current_edition"],
                            s["polling_interval_seconds"],
                            s["gdrive_folder_id"],
                            _parse_json(s.get("storage_config"), {}),
                            _parse_json(s.get("publication_defaults"), {"auto_publish_verified": True}),
                            _parse_json(s.get("notification_config"), {}),
                            existing_set["id"],
                        ),
                    )
                else:
                    pg.execute(
                        """
                        INSERT INTO public.project_settings (
                          id, project_start_date, timezone, current_edition,
                          polling_interval_seconds, gdrive_folder_id,
                          storage_config, publication_defaults, notification_config
                        ) VALUES (%s, %s, %s, %s, %s, %s, %s::jsonb, %s::jsonb, %s::jsonb)
                        """,
                        (
                            s["id"],
                            s["project_start_date"],
                            s["timezone"],
                            s["current_edition"],
                            s["polling_interval_seconds"],
                            s["gdrive_folder_id"],
                            _parse_json(s.get("storage_config"), {}),
                            _parse_json(s.get("publication_defaults"), {"auto_publish_verified": True}),
                            _parse_json(s.get("notification_config"), {}),
                        ),
                    )

            # 2. imports (respect partial unique index on completed source_checksum)
            for imp in import_rows:
                existing_imp = pg.execute(
                    "SELECT id FROM public.imports WHERE id = %s OR (source_checksum = %s AND import_status IN ('completed', 'completed_with_warnings')) LIMIT 1",
                    (imp["id"], imp["source_checksum"]),
                ).fetchone()
                if existing_imp:
                    import_id_map[str(imp["id"])] = str(existing_imp["id"])
                    continue
                row = pg.execute(
                    """
                    INSERT INTO public.imports (
                      id, source_name, source_type, source_drive_id, source_checksum,
                      import_status, started_at, completed_at, records_found,
                      records_added, records_skipped, warnings_count,
                      audit_summary, error_details, created_at
                    ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s::jsonb, %s, %s)
                    RETURNING id
                    """,
                    (
                        imp["id"],
                        imp["source_name"],
                        imp["source_type"],
                        imp["source_drive_id"],
                        imp["source_checksum"],
                        imp["import_status"],
                        imp["started_at"],
                        imp["completed_at"],
                        imp["records_found"],
                        imp["records_added"],
                        imp["records_skipped"],
                        imp["warnings_count"],
                        _parse_json(imp.get("audit_summary"), {}),
                        imp["error_details"],
                        imp["created_at"],
                    ),
                ).fetchone()
                assert row is not None
                import_id_map[str(imp["id"])] = str(row["id"])

            # 3. photos
            for p in photo_rows:
                mapped_imp = import_id_map.get(str(p["source_export_id"])) if p["source_export_id"] else None
                row = pg.execute(
                    """
                    INSERT INTO public.photos (
                      id, instagram_media_id, day_number, capture_date, caption_date,
                      published_at, published_at_raw, timestamp_provenance,
                      original_caption, parsed_extra_text, detected_caption_format,
                      parsing_status, parsing_confidence, parser_version,
                      source_export_id, source_filename, sha256, perceptual_hash,
                      verification_status, publication_status, created_at, updated_at
                    ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                    """
                    + conflict_photos
                    + " RETURNING id",
                    (
                        p["id"],
                        p["instagram_media_id"],
                        p["day_number"],
                        p["capture_date"],
                        p["caption_date"],
                        p["published_at"],
                        p["published_at_raw"],
                        p["timestamp_provenance"],
                        p["original_caption"],
                        p["parsed_extra_text"],
                        p["detected_caption_format"],
                        p["parsing_status"],
                        p["parsing_confidence"],
                        p["parser_version"],
                        mapped_imp,
                        p["source_filename"],
                        p["sha256"],
                        p["perceptual_hash"],
                        p["verification_status"],
                        p["publication_status"],
                        p["created_at"],
                        p["updated_at"],
                    ),
                ).fetchone()
                if row is None:  # already in Postgres and left untouched
                    row = pg.execute(
                        "SELECT id FROM public.photos WHERE instagram_media_id = %s", (p["instagram_media_id"],)
                    ).fetchone()
                    photos_kept += 1
                assert row is not None
                photo_id_map[str(p["id"])] = str(row["id"])

            # 4. photo_metadata
            for m in meta_rows:
                pg_pid = photo_id_map.get(str(m["photo_id"]))
                if not pg_pid:
                    continue
                pg.execute(
                    """
                    INSERT INTO public.photo_metadata (
                      id, photo_id, camera_metadata, private_metadata,
                      creation_time_raw, update_time_raw, publish_mode,
                      has_binary_exif, created_at, updated_at
                    ) VALUES (%s, %s, %s::jsonb, %s::jsonb, %s, %s, %s, %s, %s, %s)
                    """
                    + conflict_meta,
                    (
                        m["id"],
                        pg_pid,
                        _parse_json(m.get("camera_metadata"), {}),
                        _parse_json(m.get("private_metadata"), {}),
                        m["creation_time_raw"],
                        m["update_time_raw"],
                        m["publish_mode"],
                        bool(m["has_binary_exif"]),
                        m["created_at"],
                        m["updated_at"],
                    ),
                )

            # 5. date_overrides
            for ov in override_rows:
                pg_pid = photo_id_map.get(str(ov["photo_id"])) if ov["photo_id"] else None
                pg.execute(
                    """
                    INSERT INTO public.date_overrides (
                      id, photo_id, instagram_media_id, original_day_number, original_capture_date,
                      corrected_day_number, corrected_capture_date, corrected_caption,
                      reason, resolved_by, active, created_at, updated_at
                    ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                    """
                    + conflict_overrides,
                    (
                        ov["id"],
                        pg_pid,
                        ov["instagram_media_id"],
                        ov["original_day_number"],
                        ov["original_capture_date"],
                        ov["corrected_day_number"],
                        ov["corrected_capture_date"],
                        ov["corrected_caption"],
                        ov["reason"],
                        ov["resolved_by"],
                        bool(ov["active"]),
                        ov["created_at"],
                        ov["updated_at"],
                    ),
                )

            # 6. photo_assets
            for a in asset_rows:
                pg_pid = photo_id_map.get(str(a["photo_id"])) if a["photo_id"] else None
                pg.execute(
                    """
                    INSERT INTO public.photo_assets (
                      id, photo_id, asset_kind, bucket, storage_key, mime_type,
                      width, height, byte_size, sha256, is_public, metadata, created_at
                    ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s::jsonb, %s)
                    """
                    + conflict_assets,
                    (
                        a["id"],
                        pg_pid,
                        a["asset_kind"],
                        a["bucket"],
                        a["storage_key"],
                        a["mime_type"],
                        a["width"],
                        a["height"],
                        a["byte_size"],
                        a["sha256"],
                        bool(a["is_public"]),
                        _parse_json(a.get("metadata"), {}),
                        a["created_at"],
                    ),
                )

            # 7. chronology_warnings & audit_logs
            for w in warning_rows:
                pg.execute(
                    """
                    INSERT INTO public.chronology_warnings (
                      id, import_id, photo_id, warning_type, severity, message,
                      day_number, caption_date, expected_date, suggested_day_number,
                      resolved, resolved_at, resolved_by, created_at
                    ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                    ON CONFLICT (id) DO NOTHING
                    """,
                    (
                        w["id"],
                        import_id_map.get(str(w["import_id"])) if w["import_id"] else None,
                        photo_id_map.get(str(w["photo_id"])) if w["photo_id"] else None,
                        w["warning_type"],
                        w["severity"],
                        w["message"],
                        w["day_number"],
                        w["caption_date"],
                        w["expected_date"],
                        w["suggested_day_number"],
                        bool(w["resolved"]),
                        w["resolved_at"],
                        w["resolved_by"],
                        w["created_at"],
                    ),
                )
            for al in audit_rows:
                pg.execute(
                    """
                    INSERT INTO public.audit_logs (
                      id, actor, action, entity_type, entity_id,
                      before_state, after_state, metadata, created_at
                    ) VALUES (%s, %s, %s, %s, %s, %s::jsonb, %s::jsonb, %s::jsonb, %s)
                    ON CONFLICT (id) DO NOTHING
                    """,
                    (
                        al["id"],
                        al["actor"],
                        al["action"],
                        al["entity_type"],
                        al["entity_id"],
                        _parse_json(al.get("before_state"), None) if al.get("before_state") is not None else None,
                        _parse_json(al.get("after_state"), None) if al.get("after_state") is not None else None,
                        _parse_json(al.get("metadata"), {}),
                        al["created_at"],
                    ),
                )

    # 8. Upload local bucket files to cloud storage idempotently with bounded parallelism
    ensure_fn = getattr(storage, "ensure_buckets", None)
    if callable(ensure_fn):
        ensure_fn()
    local_storage = LocalBucketStorage(data_dir / "buckets")
    tasks: list[tuple[str, str]] = []
    skipped = 0
    for bucket in ALLOWED_BUCKETS:
        existing_remote = set() if force_upload else set(storage.list_keys(bucket))
        for key in local_storage.list_keys(bucket):
            if key in existing_remote:
                skipped += 1
            else:
                tasks.append((bucket, key))

    def _upload_one(item: tuple[str, str]) -> None:
        bkt, k = item
        raw = local_storage.get_bytes(bkt, k)
        storage.put_bytes(bkt, k, raw, content_type=_guess_mime(k))

    uploaded = 0
    if tasks:
        with ThreadPoolExecutor(max_workers=8) as pool:
            futs = [pool.submit(_upload_one, t) for t in tasks]
            for fut in as_completed(futs):
                fut.result()
                uploaded += 1

    return {
        "photos_synced": len(photo_rows),
        "photos_already_in_postgres_kept": photos_kept,
        "overwrite": overwrite,
        "assets_synced": len(asset_rows),
        "overrides_synced": len(override_rows),
        "objects_uploaded": uploaded,
        "objects_skipped_existing": skipped,
    }
