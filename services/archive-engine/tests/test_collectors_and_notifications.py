"""TDD tests for Google Drive collector, interrupted-download recovery, worker crash recovery, and notifications."""

import hashlib
import os
from pathlib import Path
import zipfile
import pytest

from collectors.gdrive import DriveCollectorService, DriveExportItem
from collectors.worker import process_one_job, recover_stale_jobs
from notifications.notifier import NotificationConfig, NotificationDispatcher
from storage.buckets import LocalBucketStorage
from storage.db import SQLiteArchiveRepository


def _minimal_jpg() -> bytes:
    from PIL import Image
    import io

    img = Image.new("RGB", (32, 32), color=(120, 140, 160))
    buf = io.BytesIO()
    img.save(buf, format="JPEG")
    return buf.getvalue()


def _create_export_zip(path: Path, media_id: str, caption: str) -> str:
    root = "meta-2026-Dec-22/instagram-samefacedaily-2026-12-22-XYZ/"
    rel = f"media/posts/202612/{media_id}.jpg"
    html = (
        f'<html><body><main class="_a706"><div class="pam _3-95 _2ph- _a6-g uiBoxWhite noborder">'
        f'<h2 class="_3-95 _2pim _a6-h _a6-i">{caption}</h2>'
        f'<div class="_3-95 _a6-p"><img src="{rel}" /></div>'
        f'<div class="_3-94 _a6-o">Dec 22, 2026 9:00 am</div>'
        f"</div></main></body></html>"
    )
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr(root + rel, _minimal_jpg())
        zf.writestr(root + "your_instagram_activity/media/posts_1.html", html)
    return hashlib.md5(path.read_bytes()).hexdigest()


class FakeDriveClient:
    """Simulates Google Drive folder listing, transient failures, and chunked/resumed downloads."""

    def __init__(self, remote_zips: dict[str, Path], fail_first_n_lists: int = 0, interrupt_once: bool = False) -> None:
        self.remote_zips = remote_zips
        self.fail_first_n_lists = fail_first_n_lists
        self.interrupt_once = interrupt_once
        self.list_calls = 0
        self.download_calls = 0

    def list_folder(self, folder_id: str) -> list[DriveExportItem]:
        self.list_calls += 1
        if self.list_calls <= self.fail_first_n_lists:
            raise ConnectionError("Google Drive temporarily unavailable (503)")
        items = []
        for drive_id, p in self.remote_zips.items():
            raw = p.read_bytes()
            items.append(
                DriveExportItem(
                    drive_id=drive_id,
                    name=p.name,
                    is_folder=False,
                    mime_type="application/zip",
                    size_bytes=len(raw),
                    md5_checksum=hashlib.md5(raw).hexdigest(),
                    modified_time="2026-12-22T00:00:00Z",
                )
            )
        return items

    def download_file(self, item: DriveExportItem, dest_part_path: Path, resume: bool = True) -> None:
        self.download_calls += 1
        raw = self.remote_zips[item.drive_id].read_bytes()
        dest_part_path.parent.mkdir(parents=True, exist_ok=True)
        if self.interrupt_once and self.download_calls == 1:
            # Write first half and crash mid-download
            dest_part_path.write_bytes(raw[: len(raw) // 2])
            raise TimeoutError("Connection reset mid-download")
        if resume and dest_part_path.exists():
            already = dest_part_path.stat().st_size
            with dest_part_path.open("ab") as fh:
                fh.write(raw[already:])
        else:
            dest_part_path.write_bytes(raw)

    def download_folder(self, item: DriveExportItem, dest_dir: Path) -> None:
        src_dir = self.remote_zips[item.drive_id]
        for file_path in src_dir.rglob("*"):
            if file_path.is_file():
                rel = file_path.relative_to(src_dir)
                target = dest_dir / rel
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(file_path.read_bytes())


def test_collector_recovers_from_drive_outage_and_interrupted_download_and_skips_duplicates(tmp_path):
    repo = SQLiteArchiveRepository(tmp_path / "archive.db")
    repo.update_settings({"gdrive_folder_id": "folder-123"})
    storage = LocalBucketStorage(tmp_path / "buckets")

    remote_zip = tmp_path / "remote" / "meta-2026-Dec-22.zip"
    remote_zip.parent.mkdir(parents=True, exist_ok=True)
    _create_export_zip(remote_zip, "356", "Day 356, December 22.")

    sent_telegram: list[str] = []
    notifier = NotificationDispatcher(
        NotificationConfig(
            telegram_bot_token="fake-token",
            telegram_chat_id="999",
            log_path=tmp_path / "notifications.jsonl",
        ),
        http_post=lambda url, body, headers: sent_telegram.append(body.decode("utf-8")) or 200,
    )

    client = FakeDriveClient({"drv-1": remote_zip}, fail_first_n_lists=1, interrupt_once=True)
    collector = DriveCollectorService(
        drive_client=client,
        repo=repo,
        storage=storage,
        staging_dir=tmp_path / "staging",
        notifier=notifier,
        max_retries=3,
        sleep_fn=lambda _: None,
    )

    res1 = collector.collect_once()
    assert res1.exports_seen == 1
    assert res1.newly_processed == 1
    assert res1.failed == []
    assert len(repo.list_public_photos()) == 1
    assert repo.get_public_photo_by_day(356) is not None
    assert len(sent_telegram) == 3  # export_detected + import_succeeded + chronology_conflict

    # Second run sees already-processed export and skips without downloading again
    dl_before = client.download_calls
    res2 = collector.collect_once()
    assert res2.skipped_already_processed == 1
    assert res2.newly_processed == 0
    assert client.download_calls == dl_before


def test_collector_clears_a_lock_left_by_a_run_that_was_cut_off(tmp_path):
    repo = SQLiteArchiveRepository(tmp_path / "archive.db")
    service = DriveCollectorService(FakeDriveClient({}), repo, LocalBucketStorage(tmp_path / "buckets"), tmp_path / "staging")
    service.lock_path.write_text("123 2026-12-01T00:00:00+00:00\n")
    with pytest.raises(RuntimeError, match="already held"):
        service.collect_once(folder_id="folder")
    old = service.lock_path.stat().st_mtime - 4 * 3600
    os.utime(service.lock_path, (old, old))
    assert service.collect_once(folder_id="folder").exports_seen == 0
    assert not service.lock_path.exists()


def test_collector_handles_invalid_zip_gracefully_and_notifies_failure(tmp_path):
    repo = SQLiteArchiveRepository(tmp_path / "archive.db")
    repo.update_settings({"gdrive_folder_id": "folder-123"})
    storage = LocalBucketStorage(tmp_path / "buckets")

    bad_zip = tmp_path / "remote" / "corrupt-2026.zip"
    bad_zip.parent.mkdir(parents=True, exist_ok=True)
    bad_zip.write_bytes(b"NOT A VALID ZIP")

    events: list[str] = []
    notifier = NotificationDispatcher(
        NotificationConfig(
            telegram_bot_token="fake-token",
            telegram_chat_id="999",
            log_path=tmp_path / "notifications.jsonl",
        ),
        http_post=lambda url, body, headers: events.append(body.decode("utf-8")) or 200,
    )
    client = FakeDriveClient({"drv-bad": bad_zip})
    collector = DriveCollectorService(
        drive_client=client,
        repo=repo,
        storage=storage,
        staging_dir=tmp_path / "staging",
        notifier=notifier,
        max_retries=2,
        sleep_fn=lambda _: None,
    )

    res = collector.collect_once()
    assert len(res.failed) == 1
    assert any("IMPORT_FAILED" in e for e in events)
    assert repo.list_photos() == []


def test_worker_recovers_stale_jobs_after_restart_and_retries_failures(tmp_path):
    repo = SQLiteArchiveRepository(tmp_path / "archive.db")
    storage = LocalBucketStorage(tmp_path / "buckets")

    job_id = repo.enqueue_job("recalculate_chronology", {}, max_attempts=3)
    claimed = repo.claim_next_job("dead-worker")
    assert claimed is not None and claimed["id"] == job_id

    # Simulate stale lock (older than 0s) after unexpected crash
    recovered = recover_stale_jobs(repo, stale_after_seconds=0)
    assert recovered == 1

    # Next worker claims and completes
    did_work = process_one_job(repo, storage, "live-worker")
    assert did_work is True
    jobs = repo.list_jobs()
    assert jobs[0]["status"] == "completed"


def test_collector_handles_extracted_drive_folder_export_and_email_notification(tmp_path):
    repo = SQLiteArchiveRepository(tmp_path / "archive.db")
    repo.update_settings({"gdrive_folder_id": "folder-123"})
    storage = LocalBucketStorage(tmp_path / "buckets")

    # Build extracted folder export on fake Drive
    remote_dir = tmp_path / "remote_folder" / "meta-2026-Dec-22"
    acct = remote_dir / "instagram-samefacedaily-2026-12-22-DIR"
    (acct / "media" / "posts" / "202612").mkdir(parents=True, exist_ok=True)
    (acct / "your_instagram_activity" / "media").mkdir(parents=True, exist_ok=True)
    (acct / "media" / "posts" / "202612" / "357.jpg").write_bytes(_minimal_jpg())
    (acct / "your_instagram_activity" / "media" / "posts_1.html").write_text(
        '<html><body><main class="_a706"><div class="pam _3-95 _2ph- _a6-g uiBoxWhite noborder">'
        '<h2 class="_3-95 _2pim _a6-h _a6-i">Day 357, December 23.</h2>'
        '<div class="_3-95 _a6-p"><img src="media/posts/202612/357.jpg" /></div>'
        '<div class="_3-94 _a6-o">Dec 23, 2026 8:00 am</div>'
        "</div></main></body></html>",
        encoding="utf-8",
    )

    sent_emails: list[str] = []

    class FakeSMTP:
        def __init__(self, host, port):
            self.host = host
            self.port = port

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def starttls(self):
            pass

        def login(self, user, pwd):
            pass

        def send_message(self, msg):
            sent_emails.append(msg["Subject"])

    class FolderDriveClient(FakeDriveClient):
        def list_folder(self, folder_id: str) -> list[DriveExportItem]:
            return [
                DriveExportItem(
                    drive_id="drv-folder-1",
                    name=remote_dir.name,
                    is_folder=True,
                    mime_type="application/vnd.google-apps.folder",
                    modified_time="2026-12-23T00:00:00Z",
                )
            ]

    notifier = NotificationDispatcher(
        NotificationConfig(
            smtp_host="smtp.example.com",
            smtp_port=587,
            smtp_user="u",
            smtp_password="p",
            email_to="owner@example.com",
        ),
        smtp_factory=lambda h, p: FakeSMTP(h, p),
    )

    collector = DriveCollectorService(
        drive_client=FolderDriveClient({"drv-folder-1": remote_dir}),
        repo=repo,
        storage=storage,
        staging_dir=tmp_path / "staging",
        notifier=notifier,
        sleep_fn=lambda _: None,
    )
    res = collector.collect_once()
    assert res.newly_processed == 1
    assert repo.get_public_photo_by_day(357) is not None
    assert any("Imported meta-2026-Dec-22" in s for s in sent_emails)


def test_worker_executes_all_processing_and_backup_job_types(tmp_path):
    repo = SQLiteArchiveRepository(tmp_path / "archive.db")
    storage = LocalBucketStorage(tmp_path / "buckets")

    zip_path = tmp_path / "seed.zip"
    _create_export_zip(zip_path, "1", "Day 1, Jan 01.")
    repo.enqueue_job("import_archive", {"source_path": str(zip_path)})
    assert process_one_job(repo, storage, "w1") is True
    assert len(repo.list_public_photos()) == 1

    for job_type, payload in [
        ("generate_thumbnails", {"media_ids": ["1"]}),
        ("reprocess_alignment", {"media_ids": ["1"], "target_size": 256}),
        ("generate_monthly_composites", {"target_size": 256}),
        ("generate_annual_composites", {"target_size": 256}),
        ("backup_archive", {"backup_path": str(tmp_path / "backups" / "b1.zip")}),
    ]:
        repo.enqueue_job(job_type, payload)
        assert process_one_job(repo, storage, "w1") is True

    jobs = repo.list_jobs()
    assert all(j["status"] == "completed" for j in jobs)
    assert (tmp_path / "backups" / "b1.zip").is_file()
    assert storage.exists("processed", "aligned/1.jpg")
    assert storage.exists("processed", "composites/monthly-2026-01.jpg")
    assert storage.exists("processed", "composites/annual-2026.jpg")
