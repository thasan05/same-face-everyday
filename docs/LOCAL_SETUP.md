# Local Setup Guide

## Prerequisites

- **Python 3.11+**
- **Node.js 22.5+** (built-in `node:sqlite` is used in local mode)
- **FFmpeg** (on `PATH`, or set `FFMPEG_PATH`)

## 1. Configure Environment

```bash
cp .env.example .env
```

With `ARCHIVE_BACKEND=local` (the default) the engine keeps everything in `./data/archive.db`
and `./data/buckets/`, even if cloud keys are present in `.env`. Relative paths in `.env`
(`ARCHIVE_DATA_DIR=./data`) are resolved from the repository root.

## 2. Set Up Archive Engine (Python)

```bash
cd services/archive-engine
python -m venv .venv
# Windows: .\.venv\Scripts\activate
# Linux/macOS: source .venv/bin/activate
pip install -e ".[dev]"
pytest -v
```

To also run the Postgres tests, point `TEST_DATABASE_URL` at an empty throwaway database
(the tests drop and recreate its `public` schema).

### Import an Instagram Export Locally

1. Preview without writing anything:
   ```bash
   python cli.py preview /path/to/export.zip
   ```
2. Import (monthly exports are cumulative; photos already archived are skipped quickly):
   ```bash
   python cli.py import /path/to/export.zip --overrides overrides/2026-11-owner-fixes.json
   ```
   Owner corrections live in JSON files under `overrides/`; apply one any time with
   `python cli.py apply-overrides <file>`. (`--apply-nov2026-fixes` still works.)
3. Run face alignment, composites, contact sheets and films (incremental; `--full` rebuilds all):
   ```bash
   python cli.py process --size 768 --fps 12
   ```
4. Other commands: `cycle`, `recalculate`, `sync-public`, `collect`, `backup`, `restore`,
   `run-worker-once`, `db-migrate`, `sync-cloud` (`python cli.py -h`). From the repository root
   the same commands run with the engine's virtual environment as `npm run archive -- <command>`;
   plain `npm run archive` runs `cycle`.

## 3. Run the Next.js Museum & Admin Console

The repository is an npm workspace: install once at the **root**.

```bash
npm install          # at the repository root
npm run dev          # starts apps/web on http://localhost:3000
```

- Public Museum: `http://localhost:3000`
- Admin Console: `http://localhost:3000/admin`. Under `npm run dev` only, the passphrase defaults to
  `sameface-admin` when `ADMIN_PASSPHRASE` is not set. Next.js reads env files from `apps/web`,
  so put `ADMIN_PASSPHRASE` / `DATABASE_URL` in `apps/web/.env.local` if you want them there.
- Leave `DATABASE_URL` unset in `apps/web` to browse the local SQLite archive; set it to browse
  production Postgres.
