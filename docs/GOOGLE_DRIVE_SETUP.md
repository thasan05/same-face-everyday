# Google Drive Automated Collector Setup

Instagram Accounts Center exports monthly ZIP archives (or extracted folders) to a designated Google Drive folder. The archive engine polls this folder every 6 hours without deleting source exports.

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

1. On the Linux VPS, run `rclone config` to create a read-only `drive` remote named `gdrive_sameface`.
2. Configure `.env`:
   ```env
   GDRIVE_AUTH_METHOD=rclone
   RCLONE_REMOTE_NAME=gdrive_sameface
   GDRIVE_FOLDER_ID=InstagramExports
   ```

## Persistent 6-Hour Collection (Linux `systemd`)

Install the provided units from `infrastructure/systemd/`:

```bash
sudo cp infrastructure/systemd/sameface-collector.service /etc/systemd/system/
sudo cp infrastructure/systemd/sameface-collector.timer /etc/systemd/system/
sudo cp infrastructure/systemd/sameface-worker.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now sameface-collector.timer sameface-worker.service
```

Verify next scheduled trigger:

```bash
systemctl list-timers sameface-collector.timer
journalctl -u sameface-collector.service -f
```
