-- SQLite mirror of database/migrations/0001_initial_schema.sql.
-- Used by the archive engine in local mode (ARCHIVE_BACKEND=local) and by the web app's
-- test fixture. Keep column names in sync with the PostgreSQL migrations.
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
