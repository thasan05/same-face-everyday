# Troubleshooting

## 1. Chronology Conflicts After a Monthly Export

- **Symptom:** Newly imported photos stay `pending` with status `conflict` or `needs_review`.
- **Cause:** Duplicate day numbers (e.g., two posts labeled `Day 288`), date typo vs `PROJECT_START_DATE`, or unrecognized caption.
- **Fix:** Open `/admin` -> **Chronology Manager**, review the flagged warning, enter the corrected `day_number` / `capture_date` and reason, and click **Save & Verify**. Never edit HTML exports directly; overrides persist across all future exports.

## 2. Google Drive Collector Fails with Lock Error

- **Symptom:** `Collector lock already held at .../.collector.lock`.
- **Cause:** A previous collector run is still downloading or crashed mid-run.
- **Fix:** Verify no `collectors.gdrive` process is running (`ps aux | grep collectors`), then remove the stale `.collector.lock` file and restart `sameface-collector.service`. Interrupted `.part` downloads are fetched again on the next run.

## 3. Video Generation Skipped or Fails

- **Symptom:** Composites generate, but `videos` list is empty.
- **Cause:** `ffmpeg` is not on `PATH` or `FFMPEG_PATH` is unset.
- **Fix:** Install FFmpeg (`apt install ffmpeg` on Debian/Ubuntu, or `winget install yt-dlp.FFmpeg` on Windows) or set `FFMPEG_PATH` in `.env`, then re-run `python cli.py process`.

## 4. Admin Console Rejects Sign-In in Production

- **Symptom:** `POST /api/admin/auth/login` returns `401` or `500`.
- **Cause:** `ADMIN_PASSPHRASE` or `ADMIN_SESSION_SECRET` is missing in production environment variables.
- **Fix:** Set both `ADMIN_PASSPHRASE` and a 32+ byte `ADMIN_SESSION_SECRET` in Vercel environment configuration and redeploy.

## 5. Admin Edits on the Live Site Do Not Show Up in the Engine (or the Other Way Round)

- **Cause:** the engine on your computer runs with `ARCHIVE_BACKEND=local` (SQLite) while the
  site uses Postgres.
- **Fix:** set `ARCHIVE_BACKEND=cloud` in the repository's `.env`, then run `npm run archive`.

## 6. Admin Sign-In Returns 429

- **Cause:** 5 failed sign-ins from the same IP within 15 minutes.
- **Fix:** wait for the time shown, or restart the server process.

## 7. Collector Says "Google Drive folder ID is not configured"

- **Fix:** set the folder in Admin > Settings, or `GDRIVE_FOLDER_ID` in `.env` (placeholder values
  such as `CHANGE_ME` are ignored).

## 8. A Hidden Photo Is Still Reachable by URL

- **Fix:** run `npm run archive -- sync-public` (or the next `npm run archive`).
  It deletes display, thumbnail and aligned copies of every photo that is not published.

## 9. Admin Says "Queued" and Nothing Happens

- **Cause:** the hosted site cannot run Python; engine jobs wait for the archive engine on your
  computer.
- **Fix:** run `npm run archive`, or install the scheduled task once with
  `npm run archive:install-task`. Check `data\logs\archive-cycle.log` for its last run.
