# SAME.FACE.EVERYDAY — THE ARCHIVE

> *"One face. Every day. Time keeps moving."*

Permanent daily self-portrait archive, automated Instagram export collector, non-destructive chronology engine, deterministic computer vision pipeline, and digital museum begun January 1, 2026 (`@samefacedaily`).

## Monorepo Layout

- `apps/web` — Next.js App Router Digital Museum & Owner Admin Console
- `services/archive-engine` — Python 3.11+ caption parser, DOM exporter, idempotent importer, CV face alignment, FFmpeg film renderer, Google Drive collector, and notification dispatcher
- `database` — Supabase PostgreSQL migrations and declarative schema
- `packages/shared-types` — Shared TypeScript contract definitions
- `scripts` — `npm run archive` launcher for the Python engine and the Windows scheduled task
- `infrastructure` — optional Docker / Linux `systemd` files, only for an always-on server (not needed)
- `docs` — Architecture, setup, Drive automation, import format, schema, deployment, backup/recovery, and troubleshooting guides

## Where the data lives

| Mode | Database | Files | Used by |
|------|----------|-------|---------|
| `cloud` (production) | Supabase Postgres (`DATABASE_URL`) | Supabase Storage or R2 | Vercel site + `npm run archive` on your computer with `ARCHIVE_BACKEND=cloud` |
| `local` | SQLite `data/archive.db` | `data/buckets/*` | offline experiments and tests |

No server is needed. Postgres is the single source of truth: the Vercel site writes admin edits
and queues engine jobs there, and the archive engine on your computer (`npm run archive`, or the
Windows scheduled task every 6 hours) does those jobs, collects new exports from Google Drive and
renders the portraits and films. See [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md) and
[docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

## Quick Verification

```bash
# 1. Python archive-engine test suite (set TEST_DATABASE_URL to also test Postgres)
cd services/archive-engine
pip install -e ".[dev]"
pytest -v

# 2. Web app: install once at the repository root (npm workspaces), then build and test
cd ../..
npm ci
npm run typecheck
npm run build
npm test
```

See [docs/LOCAL_SETUP.md](docs/LOCAL_SETUP.md) to run locally, or [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md) for production setup.
