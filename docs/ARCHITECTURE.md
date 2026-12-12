# SAME.FACE.EVERYDAY — System Architecture

SAME.FACE.EVERYDAY is a decoupled monorepo designed for multi-year autonomous operation without external AI API dependencies at runtime.

## Monorepo Components

- **`apps/web`** — Next.js 15 App Router + TypeScript + Tailwind CSS v4 digital museum and owner admin console.
  - Public routes (`/`, `/archive`, `/archive/day/[day]`, `/timeline`, `/compare`, `/evolution`, `/wall`, `/editions/[year]`, `/about`) read verified, published records only.
  - Admin routes (`/admin`, `/api/admin/*`) sit behind signed HTTP-only HMAC cookie authentication (`src/lib/admin-auth.ts`) and manage chronology overrides, approvals, manual records, processing jobs, and settings.
  - Supports local autonomous operation (`node:sqlite` + local R2-mirror buckets via `/api/media/[bucket]/[...key]` with `originals` strictly forbidden) and production cloud hosting (Supabase PostgreSQL via `DATABASE_URL` + Supabase Storage or Cloudflare R2 via `R2_PUBLIC_BASE_URL`).
- **`services/archive-engine`** — Independent Python 3.11+ engine handling:
  - `parsers/`: Dual-format caption parser (`caption_parser.py`) and multi-year chronology validation engine (`chronology.py`).
  - `importers/`: DOM-aware Instagram ZIP/folder HTML reader (`instagram_export.py`) and transactional idempotent importer (`pipeline.py`).
  - `storage/`: 5-bucket storage backend (`LocalBucketStorage` / `R2StorageBackend` / `SupabaseStorageBackend`) and database repositories (`SQLiteArchiveRepository` / `PostgresArchiveRepository`).
  - `processing/`: Conservative eye-landmark face alignment, YCrCb luminance normalization, rolling/monthly/annual arithmetic composites, contact sheets (`face_pipeline.py`), and H.264 MP4 rendering via FFmpeg (`video_pipeline.py`).
  - `collectors/`: Persistent Google Drive collector (`gdrive.py`) supporting official OAuth API and `rclone`, plus crash-recovering background job worker (`worker.py`).
  - `notifications/`: Telegram Bot and SMTP Email event alerting (`notifier.py`).
  - `reports/`: JSON + Markdown export audit and chronology reporting (`audit_report.py`).
- **`database/`** — PostgreSQL/Supabase DDL (`migrations/0001_initial_schema.sql`, `schema.sql`) with Row-Level Security isolating `originals`, `photo_metadata.private_metadata`, `project_settings`, and `audit_logs`.
- **`packages/shared-types`** — Shared TypeScript interfaces synchronizing backend data contracts and frontend components.
- **`scripts/`** — `archive.mjs` (`npm run archive`: runs the engine with its virtual environment) and `windows/` (scheduled task that runs `cli.py cycle` every 6 hours).
- **`infrastructure/`** — optional Docker Compose and Linux `systemd` units for an always-on server. Not used by the current setup.

## Data Backends (single source of truth)

The engine and the website always work on the **same** database:

| | Local (`ARCHIVE_BACKEND=local`, default) | Production (`ARCHIVE_BACKEND=cloud`) |
|---|---|---|
| Database | SQLite `data/archive.db` (`SQLiteArchiveRepository`) | Supabase Postgres `DATABASE_URL` (`PostgresArchiveRepository`) |
| Files | `data/buckets/<bucket>/` (`LocalBucketStorage`) | R2 if `R2_*` is set, else Supabase Storage |
| Website | `node:sqlite` when `DATABASE_URL` is unset | `pg` when `DATABASE_URL` is set |

- `storage.db.build_repository()` and `storage.buckets.build_storage()` pick both halves from
  `ARCHIVE_BACKEND`, so a local SQLite archive never writes files to the cloud by accident.
- `PostgresArchiveRepository` reuses every SQLite repository method through a small adapter
  (placeholders, row types), so there is one code path; job claiming uses `FOR UPDATE SKIP LOCKED`.
- There is no always-on server. The engine runs on the owner's computer: `cli.py cycle`
  (`npm run archive`, or the scheduled task) runs queued jobs, polls Google Drive, processes new
  photos and runs anything that queued.
- Admin edits on the hosted site write Postgres right away. Hiding a photo deletes its public
  copies; publishing it again rebuilds the display image and thumbnail with `sharp`. The
  `recalculate_chronology` job is queued and done on the next engine run. When the site runs
  next to the engine (local `npm run dev`), it runs `cli.py recalculate` directly.
- `cli.py sync-cloud` is a one-time migration from a local archive into Postgres. It only inserts
  rows Postgres does not have yet; `--overwrite` forces local values.

## Public copies and privacy

- Only photos that are **published and verified** have files in `public-photos` (display,
  thumbnail) and `processed/aligned`. `importers.pipeline.sync_public_assets()` deletes those copies
  (files and rows) when a photo is hidden, archived, pending or unverified, and rebuilds them from
  the original when it is published again. The website also deletes them immediately on hide.
- Manual admin uploads go through the same EXIF strip and 1600/480 px resize as imports (`sharp`).
- The Supabase Storage policy that let anyone *list* public buckets was removed (migration 0002);
  public files are still served by URL.

## Incremental work

- Imports skip photos whose bytes are already archived (monthly exports are cumulative), and never
  overwrite an existing original.
- `cli.py process` re-aligns a portrait only when its original or the target size changed and
  rebuilds a composite, contact sheet or film only when its input frames changed (`--full` forces
  everything). Each output is committed in its own short transaction, and moving-average films are
  streamed so memory stays bounded by the window size.

## Core Invariants

1. **Three Independent Timestamps**: `day_number`, `capture_date`, and `published_at` are never conflated.
2. **Non-Destructive Overrides**: `original_caption` and original image bytes (SHA-256 verified) are immutable. Administrative corrections reside in `date_overrides` + `audit_logs` and survive all future re-imports.
3. **Privacy Boundary**: Private EXIF/HTML telemetry (`Device ID`, `Latitude`, `Longitude`) and `originals` buckets are never exposed on public endpoints.
4. **Zero Runtime AI Dependencies**: All parsing, face alignment, arithmetic averaging, and FFmpeg video generation run deterministically on the owner's own computer.
