# Troubleshooting

## 1. Chronology Conflicts After a Monthly Export

- **Symptom:** Newly imported photos stay `pending` with status `conflict` or `needs_review`.
- **Cause:** Duplicate day numbers (e.g., two posts labeled `Day 288`), date typo vs `PROJECT_START_DATE`, or unrecognized caption.
- **Fix:** Open `/admin` -> **Chronology Manager**, review the flagged warning, enter the corrected `day_number` / `capture_date` and reason, and click **Save & Verify**. Never edit HTML exports directly; overrides persist across all future exports.

## 2. Google Drive Collector Fails with Lock Error

- **Symptom:** `Collector lock already held at .../.collector.lock`.
- **Cause:** A previous collector run is still downloading or crashed mid-run.
- **Fix:** Verify no `collectors.gdrive` process is running (`ps aux | grep collectors`), then remove the stale `.collector.lock` file and restart `sameface-collector.service`. Interrupted `.part` downloads automatically resume on the next run.

## 3. Video Generation Skipped or Fails

- **Symptom:** Composites generate, but `videos` list is empty.
- **Cause:** `ffmpeg` is not on `PATH` or `FFMPEG_PATH` is unset.
- **Fix:** Install FFmpeg (`apt install ffmpeg` on Debian/Ubuntu, or `winget install yt-dlp.FFmpeg` on Windows) or set `FFMPEG_PATH` in `.env`, then re-run `python cli.py process`.

## 4. Admin Console Rejects Sign-In in Production

- **Symptom:** `POST /api/admin/auth/login` returns `401` or `500`.
- **Cause:** `ADMIN_PASSPHRASE` or `ADMIN_SESSION_SECRET` is missing in production environment variables.
- **Fix:** Set both `ADMIN_PASSPHRASE` and a 32+ byte `ADMIN_SESSION_SECRET` in Vercel environment configuration and redeploy.
