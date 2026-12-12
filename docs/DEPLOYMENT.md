# Production Deployment Guide

Never deploy production services or commit real secrets without explicit owner confirmation.

There is no server to run. Production is three pieces:

| Piece | Where | What it does |
| --- | --- | --- |
| Database + files | **Supabase** (Postgres + Storage) | The one source of truth for photos, settings, jobs and files |
| Website + admin | **Vercel** (deploys automatically from `main`) | Public archive, admin edits, hiding/publishing photos |
| Archive engine | **Your computer** (Windows, macOS or Linux) | Drive collection, imports, face alignment, collages, films, chronology recalculation |

The website cannot run Python, so anything that needs the engine is put in the
`processing_jobs` queue in Postgres and done the next time the engine runs on your computer:
by hand with `npm run archive`, or automatically every 6 hours with the scheduled task
(step 4). Nothing is lost while the computer is off; jobs just wait.

What happens right away on the website, without the engine:
- editing captions, days and dates, publishing and hiding photos
- hiding a photo deletes its public copies immediately
- publishing a photo again rebuilds its display image and thumbnail immediately
- adding a single photo by hand (Admin > Add photo)

What waits for the engine: chronology recalculation after edits, "Run now" jobs, **Poll Google
Drive Now**, new aligned portraits, collages and films.

## 1. Supabase Postgres + Storage

1. Create a Supabase project and record `DATABASE_URL`, `NEXT_PUBLIC_SUPABASE_URL`,
   `NEXT_PUBLIC_SUPABASE_ANON_KEY` and `SUPABASE_SERVICE_ROLE_KEY`.
2. Apply every migration (idempotent; safe to re-run after upgrades):
   ```bash
   npm run archive -- db-migrate
   ```
   This runs `database/migrations/*.sql` in order. `0002` creates the five buckets
   (`originals` private, the other four public) and removes the old policy that let anyone list
   bucket contents.
3. Optional: download the Supabase SSL certificate and set `DATABASE_CA_CERT` on Vercel so the
   site verifies the database certificate.

## 2. Move an existing local archive into Postgres (one time)

If you built the archive locally first (SQLite in `data/`), copy it up once:

```bash
npm run archive -- sync-cloud     # inserts missing rows, uploads missing files
```

`sync-cloud` never overwrites rows that already exist in Postgres, so admin edits made on the
live site are safe. Use `--overwrite` only if you deliberately want the local values to win.
After this, set `ARCHIVE_BACKEND=cloud` in `.env` (step 4) so the engine works on Supabase
directly; `data/archive.db` is then only a local copy for experiments.

## 3. Website (Vercel)

1. The GitHub repository is connected to Vercel, so every push to `main` deploys.
   `vercel.json` installs from the root lockfile (`npm ci`) and builds the `apps/web` workspace.
2. Environment variables (Vercel > Project > Settings > Environment Variables):
   - `DATABASE_URL` (and optionally `DATABASE_CA_CERT`)
   - `NEXT_PUBLIC_SUPABASE_URL`, `SUPABASE_SERVICE_ROLE_KEY` (manual uploads, hiding and
     re-publishing photos)
   - `R2_PUBLIC_BASE_URL` etc. only if you use R2
   - `ADMIN_PASSPHRASE` (strong owner passphrase) and `ADMIN_SESSION_SECRET` (32+ random hex bytes).
     Both are required: production builds have no fallback.
3. ZIP upload is disabled on the hosted admin (Vercel's 4.5 MB request limit and no Python). Put
   exports in the Google Drive folder, or run `npm run archive -- import <zip>` on your computer.

## 4. Archive engine on your computer

1. Install Python 3.11+, Node 22.5+ and FFmpeg (see `docs/LOCAL_SETUP.md`), then create the
   engine environment once:
   ```bash
   cd services/archive-engine
   python -m venv .venv
   .venv\Scripts\pip install -e ".[dev]"      # Windows
   # .venv/bin/pip install -e ".[dev]"        # macOS / Linux
   ```
2. In the repository's `.env` set at least:
   ```env
   ARCHIVE_BACKEND=cloud
   DATABASE_URL=...
   NEXT_PUBLIC_SUPABASE_URL=...
   SUPABASE_SERVICE_ROLE_KEY=...
   GDRIVE_AUTH_METHOD=oauth
   GDRIVE_FOLDER_ID=...
   ```
3. Run everything once by hand:
   ```bash
   npm run archive            # queued jobs + Google Drive + processing, prints a summary
   ```
4. Let Windows do it every 6 hours (and when you sign in, catching up after the computer was off):
   ```bash
   npm run archive:install-task
   ```
   Output goes to `data\logs\archive-cycle.log`. Remove it with `npm run archive:remove-task`.
   On macOS/Linux, add a cron entry such as `0 */6 * * * cd /path/to/repo && npm run archive`.

## Optional: an always-on Linux server

Not needed. If you ever rent one, `infrastructure/` has Docker Compose and `systemd` units that
run the same engine continuously (`collectors.worker` + `cli.py collect`) with
`ARCHIVE_BACKEND=cloud`. The units expect the checkout at `/opt/same-face-everyday`.
