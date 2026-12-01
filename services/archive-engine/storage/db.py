"""Transactional database repositories (SQLite for local/CI and PostgreSQL/Supabase for production)."""

from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime, timezone
import json
from pathlib import Path
import sqlite3
from typing import Any, Iterator
import uuid


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _new_uuid() -> str:
    return str(uuid.uuid4())


_SQLITE_SCHEMA = """
PRAGMA foreign_keys = ON;
PRAGMA journal_mode = WAL;

CREATE TABLE IF NOT EXISTS imports (
  id TEXT PRIMARY KEY,
  source_name TEXT NOT NULL,
  source_type TEXT NOT NULL,
  source_drive_id TEXT,
  source_checksum TEXT NOT NULL,
  import_status TEXT NOT NULL,
  started_at TEXT NOT NULL,
  completed_at TEXT,
  records_found INTEGER NOT NULL DEFAULT 0,
  records_added INTEGER NOT NULL DEFAULT 0,
  records_skipped INTEGER NOT NULL DEFAULT 0,
  warnings_count INTEGER NOT NULL DEFAULT 0,
  audit_summary TEXT NOT NULL DEFAULT '{}',
  error_details TEXT,
  created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS photos (
  id TEXT PRIMARY KEY,
  instagram_media_id TEXT NOT NULL UNIQUE,
  day_number INTEGER,
  capture_date TEXT,
  caption_date TEXT,
  published_at TEXT,
  published_at_raw TEXT,
  timestamp_provenance TEXT NOT NULL DEFAULT 'instagram_html_export_unlabeled_tz',
  original_caption TEXT NOT NULL DEFAULT '',
  parsed_extra_text TEXT,
  detected_caption_format TEXT,
  parsing_status TEXT NOT NULL DEFAULT 'unrecognized',
  parsing_confidence REAL NOT NULL DEFAULT 0.0,
  parser_version TEXT NOT NULL DEFAULT '1.0.0',
  source_export_id TEXT REFERENCES imports(id) ON DELETE SET NULL,
  source_filename TEXT NOT NULL,
  sha256 TEXT NOT NULL,
  perceptual_hash TEXT,
  verification_status TEXT NOT NULL DEFAULT 'needs_review',
  publication_status TEXT NOT NULL DEFAULT 'pending',
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS photos_day_number_idx ON photos (day_number);
CREATE INDEX IF NOT EXISTS photos_capture_date_idx ON photos (capture_date);

CREATE TABLE IF NOT EXISTS photo_assets (
  id TEXT PRIMARY KEY,
  photo_id TEXT REFERENCES photos(id) ON DELETE CASCADE,
  asset_kind TEXT NOT NULL,
  bucket TEXT NOT NULL,
  storage_key TEXT NOT NULL,
  mime_type TEXT NOT NULL,
  width INTEGER,
  height INTEGER,
  byte_size INTEGER NOT NULL DEFAULT 0,
  sha256 TEXT NOT NULL,
  is_public INTEGER NOT NULL DEFAULT 0,
  metadata TEXT NOT NULL DEFAULT '{}',
  created_at TEXT NOT NULL,
  UNIQUE (bucket, storage_key)
);

CREATE INDEX IF NOT EXISTS photo_assets_photo_id_idx ON photo_assets (photo_id);

CREATE TABLE IF NOT EXISTS photo_metadata (
  id TEXT PRIMARY KEY,
  photo_id TEXT NOT NULL UNIQUE REFERENCES photos(id) ON DELETE CASCADE,
  camera_metadata TEXT NOT NULL DEFAULT '{}',
  private_metadata TEXT NOT NULL DEFAULT '{}',
  creation_time_raw TEXT,
  update_time_raw TEXT,
  publish_mode TEXT,
  has_binary_exif INTEGER NOT NULL DEFAULT 0,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS date_overrides (
  id TEXT PRIMARY KEY,
  photo_id TEXT REFERENCES photos(id) ON DELETE CASCADE,
  instagram_media_id TEXT NOT NULL UNIQUE,
  original_day_number INTEGER,
  original_capture_date TEXT,
  corrected_day_number INTEGER,
  corrected_capture_date TEXT,
  corrected_caption TEXT,
  reason TEXT NOT NULL DEFAULT '',
  resolved_by TEXT NOT NULL DEFAULT 'owner',
  active INTEGER NOT NULL DEFAULT 1,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS chronology_warnings (
  id TEXT PRIMARY KEY,
  import_id TEXT REFERENCES imports(id) ON DELETE CASCADE,
  photo_id TEXT REFERENCES photos(id) ON DELETE CASCADE,
  warning_type TEXT NOT NULL,
  severity TEXT NOT NULL,
  message TEXT NOT NULL,
  day_number INTEGER,
  caption_date TEXT,
  expected_date TEXT,
  suggested_day_number INTEGER,
  resolved INTEGER NOT NULL DEFAULT 0,
  resolved_at TEXT,
  resolved_by TEXT,
  created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS processing_jobs (
  id TEXT PRIMARY KEY,
  job_type TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'pending',
  payload TEXT NOT NULL DEFAULT '{}',
  attempts INTEGER NOT NULL DEFAULT 0,
  max_attempts INTEGER NOT NULL DEFAULT 3,
  last_error TEXT,
  locked_by TEXT,
  locked_at TEXT,
  started_at TEXT,
  completed_at TEXT,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS project_settings (
  id TEXT PRIMARY KEY,
  project_start_date TEXT NOT NULL DEFAULT '2026-01-01',
  timezone TEXT NOT NULL DEFAULT 'Asia/Dhaka',
  current_edition INTEGER NOT NULL DEFAULT 2026,
  polling_interval_seconds INTEGER NOT NULL DEFAULT 21600,
  gdrive_folder_id TEXT,
  storage_config TEXT NOT NULL DEFAULT '{}',
  publication_defaults TEXT NOT NULL DEFAULT '{"auto_publish_verified": true}',
  notification_config TEXT NOT NULL DEFAULT '{}',
  updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS audit_logs (
  id TEXT PRIMARY KEY,
  actor TEXT NOT NULL,
  action TEXT NOT NULL,
  entity_type TEXT NOT NULL,
  entity_id TEXT NOT NULL,
  before_state TEXT,
  after_state TEXT,
  metadata TEXT NOT NULL DEFAULT '{}',
  created_at TEXT NOT NULL
);
"""


class SQLiteArchiveRepository:
    """SQLite-backed transactional repository matching the Supabase PostgreSQL schema."""

    def __init__(self, db_path: str | Path) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as conn:
            conn.executescript(_SQLITE_SCHEMA)
            self._ensure_default_settings(conn)

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path, timeout=30.0, isolation_level=None)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON;")
        return conn

    @contextmanager
    def transaction(self) -> Iterator[sqlite3.Connection]:
        conn = self._connect()
        try:
            conn.execute("BEGIN IMMEDIATE;")
            yield conn
            conn.execute("COMMIT;")
        except Exception:
            conn.execute("ROLLBACK;")
            raise
        finally:
            conn.close()

    def _ensure_default_settings(self, conn: sqlite3.Connection) -> None:
        existing = conn.execute("SELECT id FROM project_settings LIMIT 1").fetchone()
        if not existing:
            conn.execute(
                """
                INSERT INTO project_settings (
                  id, project_start_date, timezone, current_edition, polling_interval_seconds, updated_at
                ) VALUES (?, '2026-01-01', 'Asia/Dhaka', 2026, 21600, ?)
                """,
                (_new_uuid(), _utc_now_iso()),
            )

    def get_settings(self) -> dict[str, Any]:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM project_settings LIMIT 1").fetchone()
            assert row is not None
            d = dict(row)
            d["storage_config"] = json.loads(d["storage_config"])
            d["publication_defaults"] = json.loads(d["publication_defaults"])
            d["notification_config"] = json.loads(d["notification_config"])
            return d

    def update_settings(self, updates: dict[str, Any], actor: str = "admin") -> dict[str, Any]:
        with self.transaction() as conn:
            row = conn.execute("SELECT * FROM project_settings LIMIT 1").fetchone()
            assert row is not None
            before = dict(row)
            allowed = {
                "project_start_date",
                "timezone",
                "current_edition",
                "polling_interval_seconds",
                "gdrive_folder_id",
                "storage_config",
                "publication_defaults",
                "notification_config",
            }
            sets = []
            vals: list[Any] = []
            for k, v in updates.items():
                if k not in allowed:
                    continue
                sets.append(f"{k} = ?")
                vals.append(json.dumps(v) if isinstance(v, dict) else v)
            if sets:
                sets.append("updated_at = ?")
                vals.append(_utc_now_iso())
                vals.append(before["id"])
                conn.execute(f"UPDATE project_settings SET {', '.join(sets)} WHERE id = ?", vals)
                self._insert_audit(
                    conn,
                    actor=actor,
                    action="update_settings",
                    entity_type="project_settings",
                    entity_id=before["id"],
                    before_state=before,
                    after_state=updates,
                )
        return self.get_settings()

    def get_completed_import_by_checksum(self, checksum: str) -> dict[str, Any] | None:
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT * FROM imports
                WHERE source_checksum = ? AND import_status IN ('completed', 'completed_with_warnings')
                ORDER BY started_at DESC LIMIT 1
                """,
                (checksum,),
            ).fetchone()
            return dict(row) if row else None

    def create_import(
        self,
        source_name: str,
        source_type: str,
        source_checksum: str,
        source_drive_id: str | None = None,
    ) -> str:
        import_id = _new_uuid()
        now = _utc_now_iso()
        with self.transaction() as conn:
            conn.execute(
                """
                INSERT INTO imports (
                  id, source_name, source_type, source_drive_id, source_checksum,
                  import_status, started_at, created_at
                ) VALUES (?, ?, ?, ?, ?, 'running', ?, ?)
                """,
                (import_id, source_name, source_type, source_drive_id, source_checksum, now, now),
            )
        return import_id

    def mark_import_failed(self, import_id: str, error_details: str) -> None:
        with self.transaction() as conn:
            conn.execute(
                """
                UPDATE imports
                SET import_status = 'failed', completed_at = ?, error_details = ?
                WHERE id = ?
                """,
                (_utc_now_iso(), error_details, import_id),
            )

    def finalize_import(
        self,
        conn: sqlite3.Connection,
        import_id: str,
        status: str,
        records_found: int,
        records_added: int,
        records_skipped: int,
        warnings_count: int,
        audit_summary: dict[str, Any],
    ) -> None:
        conn.execute(
            """
            UPDATE imports
            SET import_status = ?, completed_at = ?, records_found = ?, records_added = ?,
                records_skipped = ?, warnings_count = ?, audit_summary = ?
            WHERE id = ?
            """,
            (
                status,
                _utc_now_iso(),
                records_found,
                records_added,
                records_skipped,
                warnings_count,
                json.dumps(audit_summary),
                import_id,
            ),
        )

    def list_imports(self) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute("SELECT * FROM imports ORDER BY started_at DESC").fetchall()
            out = []
            for r in rows:
                d = dict(r)
                d["audit_summary"] = json.loads(d["audit_summary"])
                out.append(d)
            return out

    def upsert_photo_in_tx(
        self,
        conn: sqlite3.Connection,
        record: dict[str, Any],
    ) -> tuple[str, bool]:
        existing = conn.execute(
            "SELECT id, publication_status FROM photos WHERE instagram_media_id = ?",
            (record["instagram_media_id"],),
        ).fetchone()
        now = _utc_now_iso()
        if existing:
            photo_id = existing["id"]
            # Preserve explicit owner hide/archive decisions if already set
            pub_status = existing["publication_status"]
            if pub_status in ("hidden", "archived"):
                target_pub = pub_status
            else:
                target_pub = record["publication_status"]
            conn.execute(
                """
                UPDATE photos
                SET day_number = ?, capture_date = ?, caption_date = ?,
                    published_at = ?, published_at_raw = ?, timestamp_provenance = ?,
                    original_caption = ?, parsed_extra_text = ?, detected_caption_format = ?,
                    parsing_status = ?, parsing_confidence = ?, parser_version = ?,
                    source_filename = ?, sha256 = ?, perceptual_hash = COALESCE(?, perceptual_hash),
                    verification_status = ?, publication_status = ?, updated_at = ?
                WHERE id = ?
                """,
                (
                    record["day_number"],
                    record["capture_date"],
                    record["caption_date"],
                    record["published_at"],
                    record["published_at_raw"],
                    record["timestamp_provenance"],
                    record["original_caption"],
                    record["parsed_extra_text"],
                    record["detected_caption_format"],
                    record["parsing_status"],
                    record["parsing_confidence"],
                    record["parser_version"],
                    record["source_filename"],
                    record["sha256"],
                    record.get("perceptual_hash"),
                    record["verification_status"],
                    target_pub,
                    now,
                    photo_id,
                ),
            )
            return photo_id, False

        photo_id = _new_uuid()
        conn.execute(
            """
            INSERT INTO photos (
              id, instagram_media_id, day_number, capture_date, caption_date,
              published_at, published_at_raw, timestamp_provenance,
              original_caption, parsed_extra_text, detected_caption_format,
              parsing_status, parsing_confidence, parser_version,
              source_export_id, source_filename, sha256, perceptual_hash,
              verification_status, publication_status, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                photo_id,
                record["instagram_media_id"],
                record["day_number"],
                record["capture_date"],
                record["caption_date"],
                record["published_at"],
                record["published_at_raw"],
                record["timestamp_provenance"],
                record["original_caption"],
                record["parsed_extra_text"],
                record["detected_caption_format"],
                record["parsing_status"],
                record["parsing_confidence"],
                record["parser_version"],
                record["source_export_id"],
                record["source_filename"],
                record["sha256"],
                record.get("perceptual_hash"),
                record["verification_status"],
                record["publication_status"],
                now,
                now,
            ),
        )
        return photo_id, True

    def upsert_asset_in_tx(self, conn: sqlite3.Connection, asset: dict[str, Any]) -> str:
        existing = conn.execute(
            "SELECT id FROM photo_assets WHERE bucket = ? AND storage_key = ?",
            (asset["bucket"], asset["storage_key"]),
        ).fetchone()
        now = _utc_now_iso()
        if existing:
            conn.execute(
                """
                UPDATE photo_assets
                SET photo_id = ?, asset_kind = ?, mime_type = ?, width = ?, height = ?,
                    byte_size = ?, sha256 = ?, is_public = ?, metadata = ?
                WHERE id = ?
                """,
                (
                    asset.get("photo_id"),
                    asset["asset_kind"],
                    asset["mime_type"],
                    asset.get("width"),
                    asset.get("height"),
                    asset["byte_size"],
                    asset["sha256"],
                    1 if asset.get("is_public") else 0,
                    json.dumps(asset.get("metadata") or {}),
                    existing["id"],
                ),
            )
            return existing["id"]

        asset_id = _new_uuid()
        conn.execute(
            """
            INSERT INTO photo_assets (
              id, photo_id, asset_kind, bucket, storage_key, mime_type,
              width, height, byte_size, sha256, is_public, metadata, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                asset_id,
                asset.get("photo_id"),
                asset["asset_kind"],
                asset["bucket"],
                asset["storage_key"],
                asset["mime_type"],
                asset.get("width"),
                asset.get("height"),
                asset["byte_size"],
                asset["sha256"],
                1 if asset.get("is_public") else 0,
                json.dumps(asset.get("metadata") or {}),
                now,
            ),
        )
        return asset_id

    def upsert_metadata_in_tx(
        self,
        conn: sqlite3.Connection,
        photo_id: str,
        camera_metadata: dict[str, str],
        private_metadata: dict[str, str],
        creation_time_raw: str | None,
        update_time_raw: str | None,
        publish_mode: str | None,
        has_binary_exif: bool,
    ) -> None:
        now = _utc_now_iso()
        existing = conn.execute("SELECT id FROM photo_metadata WHERE photo_id = ?", (photo_id,)).fetchone()
        if existing:
            conn.execute(
                """
                UPDATE photo_metadata
                SET camera_metadata = ?, private_metadata = ?, creation_time_raw = ?,
                    update_time_raw = ?, publish_mode = ?, has_binary_exif = ?, updated_at = ?
                WHERE id = ?
                """,
                (
                    json.dumps(camera_metadata),
                    json.dumps(private_metadata),
                    creation_time_raw,
                    update_time_raw,
                    publish_mode,
                    1 if has_binary_exif else 0,
                    now,
                    existing["id"],
                ),
            )
            return

        conn.execute(
            """
            INSERT INTO photo_metadata (
              id, photo_id, camera_metadata, private_metadata,
              creation_time_raw, update_time_raw, publish_mode, has_binary_exif,
              created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                _new_uuid(),
                photo_id,
                json.dumps(camera_metadata),
                json.dumps(private_metadata),
                creation_time_raw,
                update_time_raw,
                publish_mode,
                1 if has_binary_exif else 0,
                now,
                now,
            ),
        )

    def list_photos(self) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM photos ORDER BY COALESCE(day_number, 999999) ASC, capture_date ASC, instagram_media_id ASC"
            ).fetchall()
            return [dict(r) for r in rows]

    def get_photo_by_media_id(self, media_id: str) -> dict[str, Any] | None:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM photos WHERE instagram_media_id = ?", (media_id,)).fetchone()
            return dict(row) if row else None

    def get_public_photo_by_day(self, day_number: int) -> dict[str, Any] | None:
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT p.id, p.instagram_media_id, p.day_number, p.capture_date,
                       p.original_caption, p.parsed_extra_text,
                       p.verification_status, p.publication_status,
                       COALESCE(pm.camera_metadata, '{}') AS camera_metadata
                FROM photos p
                LEFT JOIN photo_metadata pm ON pm.photo_id = p.id
                WHERE p.day_number = ?
                  AND p.publication_status = 'published'
                  AND p.verification_status = 'verified'
                LIMIT 1
                """,
                (day_number,),
            ).fetchone()
            if not row:
                return None
            d = dict(row)
            d["camera_metadata"] = json.loads(d["camera_metadata"])
            return d

    def list_public_photos(self) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT p.id, p.instagram_media_id, p.day_number, p.capture_date,
                       p.original_caption, p.parsed_extra_text,
                       COALESCE(pm.camera_metadata, '{}') AS camera_metadata
                FROM photos p
                LEFT JOIN photo_metadata pm ON pm.photo_id = p.id
                WHERE p.publication_status = 'published'
                  AND p.verification_status = 'verified'
                ORDER BY p.day_number ASC, p.capture_date ASC
                """
            ).fetchall()
            out = []
            for r in rows:
                d = dict(r)
                d["camera_metadata"] = json.loads(d["camera_metadata"])
                out.append(d)
            return out

    def list_assets_for_photo(self, photo_id: str) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute("SELECT * FROM photo_assets WHERE photo_id = ?", (photo_id,)).fetchall()
            out = []
            for r in rows:
                d = dict(r)
                d["metadata"] = json.loads(d["metadata"])
                out.append(d)
            return out

    def list_overrides(self) -> dict[str, dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute("SELECT * FROM date_overrides WHERE active = 1").fetchall()
            return {r["instagram_media_id"]: dict(r) for r in rows}

    def upsert_override(
        self,
        instagram_media_id: str,
        corrected_day_number: int | None,
        corrected_capture_date: str | None,
        corrected_caption: str | None,
        reason: str,
        resolved_by: str = "owner",
    ) -> dict[str, Any]:
        now = _utc_now_iso()
        with self.transaction() as conn:
            photo = conn.execute(
                "SELECT id, day_number, capture_date, original_caption FROM photos WHERE instagram_media_id = ?",
                (instagram_media_id,),
            ).fetchone()
            photo_id = photo["id"] if photo else None
            orig_day = photo["day_number"] if photo else None
            orig_date = photo["capture_date"] if photo else None

            existing = conn.execute(
                "SELECT * FROM date_overrides WHERE instagram_media_id = ?",
                (instagram_media_id,),
            ).fetchone()
            if existing:
                conn.execute(
                    """
                    UPDATE date_overrides
                    SET photo_id = COALESCE(?, photo_id),
                        corrected_day_number = ?, corrected_capture_date = ?,
                        corrected_caption = ?, reason = ?, resolved_by = ?,
                        active = 1, updated_at = ?
                    WHERE instagram_media_id = ?
                    """,
                    (
                        photo_id,
                        corrected_day_number,
                        corrected_capture_date,
                        corrected_caption,
                        reason,
                        resolved_by,
                        now,
                        instagram_media_id,
                    ),
                )
                ov_id = existing["id"]
                before = dict(existing)
            else:
                ov_id = _new_uuid()
                conn.execute(
                    """
                    INSERT INTO date_overrides (
                      id, photo_id, instagram_media_id, original_day_number, original_capture_date,
                      corrected_day_number, corrected_capture_date, corrected_caption,
                      reason, resolved_by, active, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?, ?)
                    """,
                    (
                        ov_id,
                        photo_id,
                        instagram_media_id,
                        orig_day,
                        orig_date,
                        corrected_day_number,
                        corrected_capture_date,
                        corrected_caption,
                        reason,
                        resolved_by,
                        now,
                        now,
                    ),
                )
                before = None

            self._insert_audit(
                conn,
                actor=resolved_by,
                action="upsert_date_override",
                entity_type="date_overrides",
                entity_id=ov_id,
                before_state=before,
                after_state={
                    "instagram_media_id": instagram_media_id,
                    "corrected_day_number": corrected_day_number,
                    "corrected_capture_date": corrected_capture_date,
                    "reason": reason,
                },
            )
            row = conn.execute("SELECT * FROM date_overrides WHERE id = ?", (ov_id,)).fetchone()
            assert row is not None
            return dict(row)

    def replace_chronology_warnings_in_tx(
        self,
        conn: sqlite3.Connection,
        import_id: str | None,
        warnings: list[dict[str, Any]],
    ) -> None:
        conn.execute("UPDATE chronology_warnings SET resolved = 1, resolved_at = ?, resolved_by = 'system_recalc' WHERE resolved = 0", (_utc_now_iso(),))
        now = _utc_now_iso()
        for w in warnings:
            conn.execute(
                """
                INSERT INTO chronology_warnings (
                  id, import_id, photo_id, warning_type, severity, message,
                  day_number, caption_date, expected_date, suggested_day_number,
                  resolved, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, ?)
                """,
                (
                    _new_uuid(),
                    import_id,
                    w.get("photo_id"),
                    w["warning_type"],
                    w["severity"],
                    w["message"],
                    w.get("day_number"),
                    w.get("caption_date"),
                    w.get("expected_date"),
                    w.get("suggested_day_number"),
                    now,
                ),
            )

    def list_chronology_warnings(self, unresolved_only: bool = True) -> list[dict[str, Any]]:
        with self._connect() as conn:
            sql = "SELECT * FROM chronology_warnings"
            if unresolved_only:
                sql += " WHERE resolved = 0"
            sql += " ORDER BY created_at DESC"
            return [dict(r) for r in conn.execute(sql).fetchall()]

    def enqueue_job(self, job_type: str, payload: dict[str, Any], max_attempts: int = 3) -> str:
        job_id = _new_uuid()
        now = _utc_now_iso()
        with self.transaction() as conn:
            conn.execute(
                """
                INSERT INTO processing_jobs (
                  id, job_type, status, payload, attempts, max_attempts, created_at, updated_at
                ) VALUES (?, ?, 'pending', ?, 0, ?, ?, ?)
                """,
                (job_id, job_type, json.dumps(payload), max_attempts, now, now),
            )
        return job_id

    def claim_next_job(self, worker_id: str) -> dict[str, Any] | None:
        now = _utc_now_iso()
        with self.transaction() as conn:
            row = conn.execute(
                """
                SELECT * FROM processing_jobs
                WHERE status = 'pending' AND attempts < max_attempts
                ORDER BY created_at ASC LIMIT 1
                """
            ).fetchone()
            if not row:
                return None
            conn.execute(
                """
                UPDATE processing_jobs
                SET status = 'processing', locked_by = ?, locked_at = ?,
                    started_at = COALESCE(started_at, ?), attempts = attempts + 1, updated_at = ?
                WHERE id = ?
                """,
                (worker_id, now, now, now, row["id"]),
            )
            claimed = conn.execute("SELECT * FROM processing_jobs WHERE id = ?", (row["id"],)).fetchone()
            assert claimed is not None
            d = dict(claimed)
            d["payload"] = json.loads(d["payload"])
            return d

    def complete_job(self, job_id: str) -> None:
        now = _utc_now_iso()
        with self.transaction() as conn:
            conn.execute(
                "UPDATE processing_jobs SET status = 'completed', completed_at = ?, updated_at = ? WHERE id = ?",
                (now, now, job_id),
            )

    def fail_job(self, job_id: str, error_message: str) -> None:
        now = _utc_now_iso()
        with self.transaction() as conn:
            row = conn.execute("SELECT attempts, max_attempts FROM processing_jobs WHERE id = ?", (job_id,)).fetchone()
            next_status = "failed"
            if row and row["attempts"] < row["max_attempts"]:
                next_status = "pending"
            conn.execute(
                "UPDATE processing_jobs SET status = ?, last_error = ?, locked_by = NULL, locked_at = NULL, updated_at = ? WHERE id = ?",
                (next_status, error_message, now, job_id),
            )

    def list_jobs(self) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute("SELECT * FROM processing_jobs ORDER BY created_at DESC").fetchall()
            out = []
            for r in rows:
                d = dict(r)
                d["payload"] = json.loads(d["payload"])
                out.append(d)
            return out

    def _insert_audit(
        self,
        conn: sqlite3.Connection,
        actor: str,
        action: str,
        entity_type: str,
        entity_id: str,
        before_state: Any = None,
        after_state: Any = None,
        metadata: dict[str, Any] | None = None,
    ) -> None:
        conn.execute(
            """
            INSERT INTO audit_logs (
              id, actor, action, entity_type, entity_id, before_state, after_state, metadata, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                _new_uuid(),
                actor,
                action,
                entity_type,
                entity_id,
                json.dumps(before_state, default=str) if before_state is not None else None,
                json.dumps(after_state, default=str) if after_state is not None else None,
                json.dumps(metadata or {}, default=str),
                _utc_now_iso(),
            ),
        )

    def add_audit_log(
        self,
        actor: str,
        action: str,
        entity_type: str,
        entity_id: str,
        before_state: Any = None,
        after_state: Any = None,
        metadata: dict[str, Any] | None = None,
    ) -> None:
        with self.transaction() as conn:
            self._insert_audit(conn, actor, action, entity_type, entity_id, before_state, after_state, metadata)

    def list_audit_logs(self) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute("SELECT * FROM audit_logs ORDER BY created_at DESC").fetchall()
            return [dict(r) for r in rows]


class PostgresArchiveRepository:
    """PostgreSQL / Supabase repository using psycopg v3 transactions and SKIP LOCKED."""

    def __init__(self, dsn: str) -> None:
        self.dsn = dsn

    @contextmanager
    def transaction(self) -> Iterator[Any]:
        import psycopg
        from psycopg.rows import dict_row

        with psycopg.connect(self.dsn, row_factory=dict_row) as conn:
            with conn.transaction():
                yield conn

    def get_settings(self) -> dict[str, Any]:
        with self.transaction() as conn:
            row = conn.execute("SELECT * FROM public.project_settings LIMIT 1").fetchone()
            if not row:
                conn.execute(
                    "INSERT INTO public.project_settings (project_start_date, timezone, current_edition) VALUES ('2026-01-01', 'Asia/Dhaka', 2026)"
                )
                row = conn.execute("SELECT * FROM public.project_settings LIMIT 1").fetchone()
            assert row is not None
            d = dict(row)
            d["project_start_date"] = str(d["project_start_date"])[:10]
            return d

    def get_completed_import_by_checksum(self, checksum: str) -> dict[str, Any] | None:
        with self.transaction() as conn:
            row = conn.execute(
                """
                SELECT * FROM public.imports
                WHERE source_checksum = %s AND import_status IN ('completed', 'completed_with_warnings')
                ORDER BY started_at DESC LIMIT 1
                """,
                (checksum,),
            ).fetchone()
            return dict(row) if row else None

    def create_import(
        self,
        source_name: str,
        source_type: str,
        source_checksum: str,
        source_drive_id: str | None = None,
    ) -> str:
        with self.transaction() as conn:
            row = conn.execute(
                """
                INSERT INTO public.imports (source_name, source_type, source_drive_id, source_checksum, import_status)
                VALUES (%s, %s, %s, %s, 'running')
                RETURNING id
                """,
                (source_name, source_type, source_drive_id, source_checksum),
            ).fetchone()
            assert row is not None
            return str(row["id"])

    def mark_import_failed(self, import_id: str, error_details: str) -> None:
        with self.transaction() as conn:
            conn.execute(
                "UPDATE public.imports SET import_status = 'failed', completed_at = now(), error_details = %s WHERE id = %s",
                (error_details, import_id),
            )

    def list_photos(self) -> list[dict[str, Any]]:
        with self.transaction() as conn:
            rows = conn.execute(
                "SELECT * FROM public.photos ORDER BY COALESCE(day_number, 999999) ASC, capture_date ASC"
            ).fetchall()
            return [dict(r) for r in rows]

    def list_overrides(self) -> dict[str, dict[str, Any]]:
        with self.transaction() as conn:
            rows = conn.execute("SELECT * FROM public.date_overrides WHERE active = true").fetchall()
            return {str(r["instagram_media_id"]): dict(r) for r in rows}

    def enqueue_job(self, job_type: str, payload: dict[str, Any], max_attempts: int = 3) -> str:
        with self.transaction() as conn:
            row = conn.execute(
                "INSERT INTO public.processing_jobs (job_type, status, payload, max_attempts) VALUES (%s, 'pending', %s, %s) RETURNING id",
                (job_type, json.dumps(payload), max_attempts),
            ).fetchone()
            assert row is not None
            return str(row["id"])

    def claim_next_job(self, worker_id: str) -> dict[str, Any] | None:
        with self.transaction() as conn:
            row = conn.execute(
                """
                UPDATE public.processing_jobs
                SET status = 'processing',
                    locked_by = %s,
                    locked_at = now(),
                    started_at = COALESCE(started_at, now()),
                    attempts = attempts + 1
                WHERE id = (
                  SELECT id FROM public.processing_jobs
                  WHERE status = 'pending' AND attempts < max_attempts
                  ORDER BY created_at ASC
                  LIMIT 1
                  FOR UPDATE SKIP LOCKED
                )
                RETURNING *
                """,
                (worker_id,),
            ).fetchone()
            return dict(row) if row else None

    def complete_job(self, job_id: str) -> None:
        with self.transaction() as conn:
            conn.execute(
                "UPDATE public.processing_jobs SET status = 'completed', completed_at = now() WHERE id = %s",
                (job_id,),
            )

    def fail_job(self, job_id: str, error_message: str) -> None:
        with self.transaction() as conn:
            row = conn.execute("SELECT attempts, max_attempts FROM public.processing_jobs WHERE id = %s", (job_id,)).fetchone()
            next_status = "pending" if (row and row["attempts"] < row["max_attempts"]) else "failed"
            conn.execute(
                "UPDATE public.processing_jobs SET status = %s, last_error = %s, locked_by = NULL, locked_at = NULL WHERE id = %s",
                (next_status, error_message, job_id),
            )
