# Google Drive Automated Collector Setup

Instagram Accounts Center exports monthly ZIP archives (or extracted folders) to a designated Google Drive folder. The archive engine polls this folder every 6 hours without deleting source exports.

The folder comes from **Admin > Settings > Google Drive Export Folder ID**; when that is empty,
`GDRIVE_FOLDER_ID` from `.env` is used.

## Option A: Official Google Drive API (OAuth Refresh Token)

1. In Google Cloud Console, enable the **Google Drive API**.
2. Create an OAuth 2.0 Client ID (Desktop or Web application) with read-only scope `https://www.googleapis.com/auth/drive.readonly`.
3. Obtain a long-lived `refresh_token` via OAuth consent for the Google account receiving Instagram exports.
4. Set environment variables in `.env`:
   ```env
   GDRIVE_AUTH_METHOD=oauth
   GDRIVE_FOLDER_ID=<drive_folder_id_from_url>
   GDRIVE_CLIENT_ID=<oauth_client_id>
   GDRIVE_CLIENT_SECRET=<oauth_client_secret>
   GDRIVE_REFRESH_TOKEN=<oauth_refresh_token>
   GDRIVE_POLL_INTERVAL_SECONDS=21600
   ```

## Option B: `rclone` Remote

1. On the computer that runs the archive engine, run `rclone config` to create a read-only `drive` remote named `gdrive_sameface`.
2. Configure `.env`:
   ```env
   GDRIVE_AUTH_METHOD=rclone
   RCLONE_REMOTE_NAME=gdrive_sameface
   GDRIVE_FOLDER_ID=InstagramExports
   # optional prefix inside the remote
   RCLONE_REMOTE_BASE_PATH=
   ```
   `GDRIVE_FOLDER_ID` is a folder path inside the remote here; files are fetched from
   `gdrive_sameface:InstagramExports/<file>`.

## Notifications

`TELEGRAM_*`, `SMTP_HOST`, `SMTP_PORT`, `SMTP_USER`, `SMTP_PASSWORD`, `ALERT_EMAIL_TO` and
`NOTIFICATION_CHANNEL` (`telegram`, `email`, `both` or `none`) are read by every collector run.

## Run it by hand

```bash
npm run archive                  # queued jobs + Drive collection + processing (cli.py cycle)
npm run archive -- collect       # only poll Drive and import; exit code 1 if an export failed
```

## Every 6 hours on your computer (no server)

```bash
npm run archive:install-task     # Windows scheduled task: every 6 hours and at sign-in
```

The task catches up after the computer was off or asleep, and writes to
`data\logs\archive-cycle.log`. Remove it with `npm run archive:remove-task`. On macOS/Linux use
cron: `0 */6 * * * cd /path/to/repo && npm run archive`.

**Poll Google Drive Now** on the hosted admin queues a collection that runs on the next engine run.
(An always-on Linux server could use `infrastructure/systemd` or Docker instead; not needed.)

Interrupted downloads restart from the beginning on the next run (a complete `.part` file of the
right size is reused); every ZIP is checked against Drive's size and MD5 before import.
