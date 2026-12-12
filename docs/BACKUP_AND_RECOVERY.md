# Backup & Disaster Recovery

## What Must Be Backed Up

1. **`originals` bucket** — byte-for-byte original Instagram photos (immutable source of truth).
2. **PostgreSQL / SQLite database** — `photos`, `date_overrides`, `photo_metadata`, `imports`, `audit_logs`, `project_settings`.
3. **Generated derivatives** (`public-photos`, `processed`, `films`, `contact-sheets`) — optional to archive since all derivatives can be regenerated deterministically from `originals` + database records.

## Automated Backup Creation

```bash
cd services/archive-engine
python cli.py backup /var/backups/sameface/backup-$(date +%F).zip
```

`create_backup_archive` performs an atomic SQLite online snapshot (`sqlite3.Connection.backup`) for local DBs, hashes every bucket object with SHA-256, writes `manifest.json`, and atomically commits the backup archive. With `ARCHIVE_BACKEND=cloud` the ZIP holds `database/tables.json` (every archive table) instead of the SQLite file; keep `pg_dump` as the primary Postgres backup.

For Supabase PostgreSQL in production, combine off-site `pg_dump` snapshots with R2 bucket replication (`rclone sync r2:sameface-originals off_site_remote:sameface-originals`):

```bash
pg_dump "$DATABASE_URL" --format=custom --file="sameface-pg-$(date +%F).dump"
```

## Full Restore & Verification

1. Restore database:
   - Local SQLite + buckets:
     ```bash
     python cli.py restore /var/backups/sameface/backup-YYYY-MM-DD.zip
     ```
     Every object and database file is verified against its manifest SHA-256 prior to replacement.
   - PostgreSQL + R2:
     ```bash
     pg_restore --clean --if-exists --dbname="$DATABASE_URL" sameface-pg-YYYY-MM-DD.dump
     rclone copy off_site_remote:sameface-originals r2:sameface-originals
     ```
2. Regenerate public derivatives if needed:
   ```bash
   python cli.py process --size 768 --fps 12
   ```
