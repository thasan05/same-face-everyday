"""Google Drive automated export collector supporting ZIP archives and extracted folders.

Supports both official Google Drive API (OAuth refresh credentials) and rclone remotes.
Guarantees:
- Never deletes original exports from Google Drive
- Uses atomic staging (.part -> final) and interrupted-download recovery
- Verifies ZIP integrity or extracted directory HTML completeness
- Retries transient Drive/network errors with backoff
- Maintains persistent collector state and idempotent database imports
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import subprocess
import time
from typing import Any, Callable, Protocol
import zipfile

from importers.pipeline import ImportRunResult, preview_import, run_import
from notifications.notifier import NotificationDispatcher
from storage.buckets import StorageBackend
from storage.db import SQLiteArchiveRepository


# Longer than any run: the Windows task is stopped after 2 hours.
STALE_LOCK_SECONDS = 3 * 3600


@dataclass(frozen=True)
class DriveExportItem:
    """Represents a ZIP file or folder found inside the configured Drive folder."""

    drive_id: str
    name: str
    is_folder: bool
    mime_type: str
    size_bytes: int = 0
    md5_checksum: str | None = None
    modified_time: str | None = None
    # rclone only: path of the item relative to the remote root, including its folder.
    remote_path: str | None = None


class DriveClient(Protocol):
    """Abstract interface over Google Drive API or rclone."""

    def list_folder(self, folder_id: str) -> list[DriveExportItem]: ...

    def download_file(self, item: DriveExportItem, dest_part_path: Path, resume: bool = True) -> None: ...

    def download_folder(self, item: DriveExportItem, dest_dir: Path) -> None: ...


class GoogleDriveAPIClient:
    """Official Google Drive v3 API client with OAuth refresh token support."""

    def __init__(
        self,
        client_id: str,
        client_secret: str,
        refresh_token: str,
        service: Any | None = None,
    ) -> None:
        if service is None:
            from google.auth.transport.requests import Request
            from google.oauth2.credentials import Credentials
            from googleapiclient.discovery import build

            creds = Credentials(
                token=None,
                refresh_token=refresh_token,
                token_uri="https://oauth2.googleapis.com/token",
                client_id=client_id,
                client_secret=client_secret,
                scopes=["https://www.googleapis.com/auth/drive.readonly"],
            )
            creds.refresh(Request())
            self._service = build("drive", "v3", credentials=creds, cache_discovery=False)
        else:
            self._service = service

    def list_folder(self, folder_id: str) -> list[DriveExportItem]:
        items: list[DriveExportItem] = []
        page_token: str | None = None
        query = f"'{folder_id}' in parents and trashed = false"
        while True:
            resp = (
                self._service.files()
                .list(
                    q=query,
                    fields="nextPageToken, files(id, name, mimeType, size, md5Checksum, modifiedTime)",
                    pageSize=100,
                    pageToken=page_token,
                )
                .execute()
            )
            for f in resp.get("files", []):
                mime = f.get("mimeType", "")
                items.append(
                    DriveExportItem(
                        drive_id=f["id"],
                        name=f["name"],
                        is_folder=(mime == "application/vnd.google-apps.folder"),
                        mime_type=mime,
                        size_bytes=int(f.get("size") or 0),
                        md5_checksum=f.get("md5Checksum"),
                        modified_time=f.get("modifiedTime"),
                    )
                )
            page_token = resp.get("nextPageToken")
            if not page_token:
                break
        return items

    def download_file(self, item: DriveExportItem, dest_part_path: Path, resume: bool = True) -> None:
        """Download a Drive file into `dest_part_path`.

        Always starts from byte 0: MediaIoBaseDownload sets its own Range header from
        its internal progress counter, so appending to a partial file would corrupt it.
        `resume` is kept for interface compatibility; an already-complete .part file
        (matching size) is reused.
        """
        from googleapiclient.http import MediaIoBaseDownload

        dest_part_path.parent.mkdir(parents=True, exist_ok=True)
        if (
            resume
            and item.size_bytes
            and dest_part_path.exists()
            and dest_part_path.stat().st_size == item.size_bytes
        ):
            return
        req = self._service.files().get_media(fileId=item.drive_id)
        with dest_part_path.open("wb") as fh:
            downloader = MediaIoBaseDownload(fh, req, chunksize=8 * 1024 * 1024)
            done = False
            while not done:
                _, done = downloader.next_chunk(num_retries=3)

    def download_folder(self, item: DriveExportItem, dest_dir: Path) -> None:
        dest_dir.mkdir(parents=True, exist_ok=True)
        for child in self.list_folder(item.drive_id):
            if child.is_folder:
                self.download_folder(child, dest_dir / child.name)
            else:
                part = dest_dir / f"{child.name}.part"
                final = dest_dir / child.name
                if final.exists() and child.size_bytes and final.stat().st_size == child.size_bytes:
                    continue
                self.download_file(child, part, resume=True)
                os.replace(part, final)


class RcloneDriveClient:
    """rclone-backed Google Drive reader (read-only; never mutates remote)."""

    def __init__(self, remote_name: str, remote_base_path: str = "", rclone_bin: str = "rclone") -> None:
        self.remote_name = remote_name
        self.remote_base_path = remote_base_path.strip("/")
        self.rclone_bin = rclone_bin

    def _remote_spec(self, folder_or_subpath: str) -> str:
        sub = "/".join(p for p in (self.remote_base_path, folder_or_subpath.strip("/")) if p)
        return f"{self.remote_name}:{sub}"

    def list_folder(self, folder_id: str) -> list[DriveExportItem]:
        spec = self._remote_spec(folder_id)
        out = subprocess.check_output(
            [self.rclone_bin, "lsjson", spec],
            text=True,
            stderr=subprocess.STDOUT,
        )
        entries = json.loads(out)
        items: list[DriveExportItem] = []
        for e in entries:
            items.append(
                DriveExportItem(
                    drive_id=str(e.get("ID") or e["Path"]),
                    name=e["Name"],
                    is_folder=bool(e.get("IsDir")),
                    mime_type=str(e.get("MimeType") or ""),
                    size_bytes=int(e.get("Size") or 0),
                    md5_checksum=(e.get("Hashes") or {}).get("md5"),
                    modified_time=e.get("ModTime"),
                    remote_path="/".join(p for p in (folder_id.strip("/"), str(e["Path"]).strip("/")) if p),
                )
            )
        return items

    def download_file(self, item: DriveExportItem, dest_part_path: Path, resume: bool = True) -> None:
        dest_part_path.parent.mkdir(parents=True, exist_ok=True)
        subprocess.check_call(
            [self.rclone_bin, "copyto", self._remote_spec(item.remote_path or item.name), str(dest_part_path)]
        )

    def download_folder(self, item: DriveExportItem, dest_dir: Path) -> None:
        dest_dir.mkdir(parents=True, exist_ok=True)
        subprocess.check_call(
            [self.rclone_bin, "copy", self._remote_spec(item.remote_path or item.name), str(dest_dir)]
        )


def configured_drive_folder_from_env() -> str:
    """GDRIVE_FOLDER_ID from the environment, ignoring .env.example placeholders."""
    value = os.environ.get("GDRIVE_FOLDER_ID", "").strip()
    if not value or value.startswith("CHANGE_ME") or value.startswith("YOUR_"):
        return ""
    return value


def build_drive_client_from_env() -> "DriveClient":
    """OAuth (default) or rclone, chosen by GDRIVE_AUTH_METHOD."""
    method = os.environ.get("GDRIVE_AUTH_METHOD", "oauth").strip().lower()
    if method == "rclone":
        return RcloneDriveClient(
            os.environ.get("RCLONE_REMOTE_NAME", "gdrive_sameface"),
            remote_base_path=os.environ.get("RCLONE_REMOTE_BASE_PATH", ""),
        )
    cid = os.environ.get("GDRIVE_CLIENT_ID", "")
    csec = os.environ.get("GDRIVE_CLIENT_SECRET", "")
    rtok = os.environ.get("GDRIVE_REFRESH_TOKEN", "")
    if not (cid and csec and rtok):
        raise RuntimeError(
            "Google Drive OAuth credentials are not configured (GDRIVE_CLIENT_ID, "
            "GDRIVE_CLIENT_SECRET, GDRIVE_REFRESH_TOKEN), and GDRIVE_AUTH_METHOD is not 'rclone'"
        )
    return GoogleDriveAPIClient(cid, csec, rtok)


def run_drive_collection(
    repo: SQLiteArchiveRepository,
    storage: StorageBackend,
    data_dir: str | Path,
    folder_id: str | None = None,
) -> "CollectorCycleResult":
    """One collector cycle with env-configured Drive client, notifier and staging folder."""
    from archive_env import staging_dir
    from notifications.notifier import NotificationConfig

    data_dir = Path(data_dir)
    staging = staging_dir(data_dir)
    config = NotificationConfig.from_env(log_path=data_dir / "notifications.jsonl")
    # Admin > Settings can override the alert recipients and channel chosen in .env.
    admin_cfg = repo.get_settings().get("notification_config") or {}
    if isinstance(admin_cfg, dict) and admin_cfg:
        from dataclasses import replace

        channel = str(admin_cfg.get("channel") or "").lower()
        changes: dict[str, Any] = {}
        if admin_cfg.get("telegram_chat_id"):
            changes["telegram_chat_id"] = str(admin_cfg["telegram_chat_id"])
        if admin_cfg.get("email_to"):
            changes["email_to"] = str(admin_cfg["email_to"])
        if channel in ("email", "none"):
            changes["telegram_bot_token"] = ""
        if channel in ("telegram", "none"):
            changes["smtp_host"] = ""
        config = replace(config, **changes)
    notifier = NotificationDispatcher(config)
    service = DriveCollectorService(build_drive_client_from_env(), repo, storage, staging, notifier=notifier)
    return service.collect_once(folder_id=folder_id)


def _is_candidate_export(item: DriveExportItem) -> bool:
    name_low = item.name.lower()
    if not item.is_folder:
        return name_low.endswith(".zip")
    return name_low.startswith("meta-") or name_low.startswith("instagram-") or "samefacedaily" in name_low


def _verify_downloaded_zip(zip_path: Path, expected_md5: str | None = None, expected_size: int = 0) -> None:
    if expected_size and zip_path.stat().st_size != expected_size:
        raise ValueError(
            f"Size mismatch for {zip_path.name}: got {zip_path.stat().st_size}, expected {expected_size}"
        )
    if expected_md5:
        h = hashlib.md5()
        with zip_path.open("rb") as fh:
            for chunk in iter(lambda: fh.read(1024 * 1024), b""):
                h.update(chunk)
        if h.hexdigest().lower() != expected_md5.lower():
            raise ValueError(f"MD5 mismatch for {zip_path.name}")
    with zipfile.ZipFile(zip_path, "r") as zf:
        bad = zf.testzip()
        if bad is not None:
            raise zipfile.BadZipFile(f"Corrupt ZIP entry {bad} in {zip_path.name}")
        names = zf.namelist()
        if not any(n.endswith("posts_1.html") or n.endswith("posts.html") for n in names):
            raise ValueError(f"ZIP {zip_path.name} does not contain Instagram posts HTML files")


def _verify_downloaded_folder(folder_path: Path) -> None:
    html_hits = list(folder_path.rglob("posts_1.html")) + list(folder_path.rglob("posts.html"))
    if not html_hits:
        raise ValueError(f"Export folder {folder_path.name} missing posts_1.html / posts.html")


@dataclass
class CollectorCycleResult:
    """Summary of a single Drive collector polling cycle."""

    exports_seen: int
    newly_processed: int
    skipped_already_processed: int
    failed: list[dict[str, str]] = field(default_factory=list)
    import_results: list[ImportRunResult] = field(default_factory=list)


class DriveCollectorService:
    """Idempotent scheduled collector with file locking, retry, and recovery."""

    def __init__(
        self,
        drive_client: DriveClient,
        repo: SQLiteArchiveRepository,
        storage: StorageBackend,
        staging_dir: str | Path,
        notifier: NotificationDispatcher | None = None,
        max_retries: int = 3,
        sleep_fn: Callable[[float], None] = time.sleep,
    ) -> None:
        self.drive_client = drive_client
        self.repo = repo
        self.storage = storage
        self.staging_dir = Path(staging_dir)
        self.staging_dir.mkdir(parents=True, exist_ok=True)
        self.exports_dir = self.staging_dir / "exports"
        self.exports_dir.mkdir(parents=True, exist_ok=True)
        self.state_path = self.staging_dir / "collector_state.json"
        self.lock_path = self.staging_dir / ".collector.lock"
        self.notifier = notifier
        self.max_retries = max_retries
        self._sleep = sleep_fn

    def _load_state(self) -> dict[str, Any]:
        if not self.state_path.is_file():
            return {"processed_drive_ids": {}}
        return json.loads(self.state_path.read_text(encoding="utf-8"))

    def _save_state(self, state: dict[str, Any]) -> None:
        tmp = self.state_path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(state, indent=2), encoding="utf-8")
        os.replace(tmp, self.state_path)

    def _acquire_lock(self) -> None:
        try:
            fd = os.open(self.lock_path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            with os.fdopen(fd, "w") as fh:
                fh.write(f"{os.getpid()} {datetime.now(timezone.utc).isoformat()}\n")
        except FileExistsError as exc:
            # A run cut off by a shutdown or the task's 2-hour limit leaves its lock behind. Without this,
            # every later run would stop here and no new export would ever be collected.
            if time.time() - self.lock_path.stat().st_mtime > STALE_LOCK_SECONDS:
                self.lock_path.unlink()
                return self._acquire_lock()
            raise RuntimeError(f"Collector lock already held at {self.lock_path}") from exc

    def _release_lock(self) -> None:
        if self.lock_path.exists():
            self.lock_path.unlink()

    def _with_retry(self, fn: Callable[[], Any]) -> Any:
        last_exc: Exception | None = None
        for attempt in range(1, self.max_retries + 1):
            try:
                return fn()
            except Exception as exc:
                last_exc = exc
                if attempt < self.max_retries:
                    self._sleep(float(2 ** (attempt - 1)))
        assert last_exc is not None
        raise last_exc

    def collect_once(self, folder_id: str | None = None) -> CollectorCycleResult:
        settings = self.repo.get_settings()
        target_folder = folder_id or settings.get("gdrive_folder_id") or configured_drive_folder_from_env()
        if not target_folder:
            raise ValueError(
                "Google Drive folder ID is not configured. Set GDRIVE_FOLDER_ID in .env "
                "or the Drive folder in Admin > Settings."
            )

        self._acquire_lock()
        try:
            state = self._load_state()
            processed_map: dict[str, Any] = state.setdefault("processed_drive_ids", {})

            all_items = self._with_retry(lambda: self.drive_client.list_folder(target_folder))
            candidates = [i for i in all_items if _is_candidate_export(i)]

            newly_processed = 0
            skipped = 0
            failed: list[dict[str, str]] = []
            results: list[ImportRunResult] = []

            for item in sorted(candidates, key=lambda x: x.name):
                prior_state = processed_map.get(item.drive_id)
                if prior_state and prior_state.get("modified_time") == item.modified_time:
                    skipped += 1
                    continue

                if self.notifier:
                    self.notifier.notify(
                        "export_detected",
                        f"New export detected: {item.name}",
                        f"Drive ID {item.drive_id} ({item.size_bytes} bytes) queued for verification and import.",
                        {"drive_id": item.drive_id, "name": item.name},
                    )

                try:
                    if item.is_folder:
                        dest = self.exports_dir / item.name
                        self._with_retry(lambda: self.drive_client.download_folder(item, dest))
                        _verify_downloaded_folder(dest)
                    else:
                        final_zip = self.exports_dir / item.name
                        part_zip = self.exports_dir / f"{item.name}.part"

                        def _dl() -> None:
                            self.drive_client.download_file(item, part_zip, resume=True)
                            _verify_downloaded_zip(
                                part_zip,
                                expected_md5=item.md5_checksum,
                                expected_size=item.size_bytes,
                            )
                            os.replace(part_zip, final_zip)

                        self._with_retry(_dl)
                        dest = final_zip

                    preview = preview_import(dest, repo=self.repo)
                    import_res = run_import(
                        dest,
                        repo=self.repo,
                        storage=self.storage,
                        source_drive_id=item.drive_id,
                    )
                    results.append(import_res)
                    newly_processed += 1

                    processed_map[item.drive_id] = {
                        "name": item.name,
                        "modified_time": item.modified_time,
                        "import_id": import_res.import_id,
                        "status": import_res.status,
                        "processed_at": datetime.now(timezone.utc).isoformat(),
                    }
                    self._save_state(state)

                    if self.notifier:
                        self.notifier.notify(
                            "import_succeeded",
                            f"Imported {item.name}",
                            (
                                f"Found {import_res.records_found} posts, added {import_res.records_added}, "
                                f"skipped {import_res.records_skipped}, warnings {import_res.warnings_count}."
                            ),
                            {"import_id": import_res.import_id, "new_records": preview.new_count},
                        )
                        if import_res.warnings_count > 0:
                            self.notifier.notify(
                                "chronology_conflict",
                                f"Chronology review needed after {item.name}",
                                f"{import_res.warnings_count} warning(s) require inspection in the Admin Chronology Manager.",
                                {"import_id": import_res.import_id, "missing_days": preview.missing_days},
                            )
                except Exception as exc:
                    failed.append({"drive_id": item.drive_id, "name": item.name, "error": str(exc)})
                    if self.notifier:
                        self.notifier.notify(
                            "import_failed",
                            f"Export failed: {item.name}",
                            str(exc),
                            {"drive_id": item.drive_id, "name": item.name},
                        )

            return CollectorCycleResult(
                exports_seen=len(candidates),
                newly_processed=newly_processed,
                skipped_already_processed=skipped,
                failed=failed,
                import_results=results,
            )
        finally:
            self._release_lock()
