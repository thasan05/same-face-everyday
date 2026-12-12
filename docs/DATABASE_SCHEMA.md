# Database Schema Reference

Canonical SQL lives in `database/migrations/` (`0001_initial_schema.sql`, `0002_storage_buckets.sql`).
Apply with `python cli.py db-migrate`. The SQLite mirror used in local mode and by the web tests is
`services/archive-engine/storage/sqlite_schema.sql`; keep column names in sync.

## Core Tables

| Table | Purpose | Public Visibility |
|-------|---------|-------------------|
| `imports` | Tracks every processed ZIP/folder export, checksum, counts, warnings, errors | Private (`service_role` / admin only) |
| `photos` | Archive records with independent `day_number`, `capture_date`, `caption_date`, `published_at`, `original_caption`, SHA-256, perceptual `dHash`, `verification_status`, `publication_status` | Published + verified rows only via RLS |
| `photo_assets` | References across `originals`, `public-photos`, `processed`, `films`, `contact-sheets` | Public assets only (`is_public = true` and non-`originals` bucket) |
| `photo_metadata` | Split into sanitized `camera_metadata` JSONB vs `private_metadata` JSONB (`Device ID`, `Latitude`, `Longitude`) | Exposed strictly via `public_archive_photos` view excluding `private_metadata` |
| `date_overrides` | Persistent administrative corrections (`corrected_day_number`, `corrected_capture_date`, `reason`) surviving re-imports | Private |
| `chronology_warnings` | Unresolved and historical sequence gaps, duplicates, date mismatches, invalid/missing captions | Private |
| `processing_jobs` | Durable worker queue claimed atomically with `FOR UPDATE SKIP LOCKED` | Private |
| `project_settings` | Singleton project configuration (`project_start_date`, `timezone`, `current_edition`, polling, notifications) | Private |
| `audit_logs` | Immutable record of administrative changes (`before_state`, `after_state`, `actor`) | Private |

## Indexing & Chronology Constraints

- `day_number` and `capture_date` are intentionally **non-unique** on `photos` so duplicate-day or conflicting-date exports are preserved for manual inspection instead of crashing or overwriting rows.
- Partial index `photos_public_chronology_idx` accelerates public museum queries (`WHERE publication_status = 'published' AND verification_status = 'verified'`).
- Every foreign key (`source_export_id`, `photo_id`, `import_id`) is explicitly indexed.
