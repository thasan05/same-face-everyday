# SAME.FACE.EVERYDAY — System Architecture

SAME.FACE.EVERYDAY is a decoupled monorepo designed for multi-year autonomous operation without external AI API dependencies at runtime.

## Monorepo Components

- **`apps/web`** — Next.js 15 App Router + TypeScript + Tailwind CSS v4 digital museum and owner admin console.
  - Public routes (`/`, `/archive`, `/archive/day/[day]`, `/timeline`, `/compare`, `/evolution`, `/wall`, `/editions/[year]`, `/about`) read verified, published records only.
  - Admin routes (`/admin`, `/api/admin/*`) sit behind signed HTTP-only HMAC cookie authentication (`src/lib/admin-auth.ts`) and manage chronology overrides, approvals, manual records, processing jobs, and settings.
  - Supports local autonomous operation (`node:sqlite` + local R2-mirror buckets via `/api/media/[bucket]/[...key]` with `originals` strictly forbidden) and production cloud hosting (Supabase PostgreSQL via `DATABASE_URL` + Cloudflare R2 via `R2_PUBLIC_BASE_URL`).
- **`services/archive-engine`** — Independent Python 3.11+ engine handling:
  - `parsers/`: Dual-format caption parser (`caption_parser.py`) and multi-year chronology validation engine (`chronology.py`).
  - `importers/`: DOM-aware Instagram ZIP/folder HTML reader (`instagram_export.py`) and transactional idempotent importer (`pipeline.py`).
  - `storage/`: 5-bucket storage backend (`LocalBucketStorage` / `R2StorageBackend`) and database repositories (`SQLiteArchiveRepository` / `PostgresArchiveRepository`).
  - `processing/`: Conservative eye-landmark face alignment, YCrCb luminance normalization, rolling/monthly/annual arithmetic composites, contact sheets (`face_pipeline.py`), and H.264 MP4 rendering via FFmpeg (`video_pipeline.py`).
  - `collectors/`: Persistent Google Drive collector (`gdrive.py`) supporting official OAuth API and `rclone`, plus crash-recovering background job worker (`worker.py`).
  - `notifications/`: Telegram Bot and SMTP Email event alerting (`notifier.py`).
  - `reports/`: JSON + Markdown export audit and chronology reporting (`audit_report.py`).
- **`database/`** — PostgreSQL/Supabase DDL (`migrations/0001_initial_schema.sql`, `schema.sql`) with Row-Level Security isolating `originals`, `photo_metadata.private_metadata`, `project_settings`, and `audit_logs`.
- **`packages/shared-types`** — Shared TypeScript interfaces synchronizing backend data contracts and frontend components.
- **`infrastructure/`** — Docker Compose definitions and Linux `systemd` units (`sameface-collector.timer`, `sameface-collector.service`, `sameface-worker.service`).

## Core Invariants

1. **Three Independent Timestamps**: `day_number`, `capture_date`, and `published_at` are never conflated.
2. **Non-Destructive Overrides**: `original_caption` and original image bytes (SHA-256 verified) are immutable. Administrative corrections reside in `date_overrides` + `audit_logs` and survive all future re-imports.
3. **Privacy Boundary**: Private EXIF/HTML telemetry (`Device ID`, `Latitude`, `Longitude`) and `originals` buckets are never exposed on public endpoints.
4. **Zero Runtime AI Dependencies**: All parsing, face alignment, arithmetic averaging, and FFmpeg video generation run deterministically on local CPU/VPS hardware.
