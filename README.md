# SAME.FACE.EVERYDAY — THE ARCHIVE

> *"One face. Every day. Time keeps moving."*

Permanent daily self-portrait archive, automated Instagram export collector, non-destructive chronology engine, deterministic computer vision pipeline, and digital museum begun January 1, 2026 (`@samefacedaily`).

## Monorepo Layout

- `apps/web` — Next.js App Router Digital Museum & Owner Admin Console
- `services/archive-engine` — Python 3.11+ caption parser, DOM exporter, idempotent importer, CV face alignment, FFmpeg film renderer, Google Drive collector, and notification dispatcher
- `database` — Supabase PostgreSQL migrations (`0001_initial_schema.sql`) and declarative schema
- `packages/shared-types` — Shared TypeScript contract definitions
- `infrastructure` — Dockerfiles and Linux `systemd` units
- `docs` — Architecture, setup, Drive automation, import format, schema, deployment, backup/recovery, and troubleshooting guides

## Quick Verification

```bash
# 1. Python archive-engine test suite
cd services/archive-engine
pytest -v

# 2. Web app typecheck, build, and end-to-end API/route tests
cd ../../apps/web
npm run typecheck
npm run build
npm test
```

See [docs/LOCAL_SETUP.md](docs/LOCAL_SETUP.md) to run locally, or [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md) for production setup.
