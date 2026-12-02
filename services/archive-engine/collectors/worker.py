"""Persistent background worker, crash recovery, and scheduled collector CLI."""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
import logging
import os
from pathlib import Path
import signal
import time
from typing import Any, Callable

from importers.pipeline import recalculate_archive_chronology, run_import
from notifications.notifier import NotificationConfig, NotificationDispatcher
from processing.face_pipeline import (
    regenerate_thumbnails,
    reprocess_alignment,
    run_archive_processing,
)
from storage.buckets import LocalBucketStorage, R2StorageBackend, StorageBackend, SupabaseStorageBackend, create_backup_archive
from storage.db import SQLiteArchiveRepository


logger = logging.getLogger("sameface.worker")


def configure_structured_logging(level: str = "INFO") -> None:
    logging.basicConfig(
        level=getattr(logging, level.upper(), logging.INFO),
        format='{"time":"%(asctime)s","level":"%(levelname)s","logger":"%(name)s","msg":"%(message)s"}',
    )


def recover_stale_jobs(repo: SQLiteArchiveRepository, stale_after_seconds: int = 1800) -> int:
    """Requeue jobs stuck in 'processing' after an unclean worker restart."""
    now = datetime.now(timezone.utc)
    recovered = 0
    with repo.transaction() as conn:
        rows = conn.execute(
            "SELECT id, locked_at, attempts, max_attempts FROM processing_jobs WHERE status = 'processing'"
        ).fetchall()
        for r in rows:
            locked_raw = r["locked_at"]
            if not locked_raw:
                is_stale = True
            else:
                locked_dt = datetime.fromisoformat(locked_raw)
                is_stale = (now - locked_dt).total_seconds() >= stale_after_seconds
            if is_stale:
                next_status = "pending" if r["attempts"] < r["max_attempts"] else "failed"
                conn.execute(
                    "UPDATE processing_jobs SET status = ?, locked_by = NULL, locked_at = NULL, last_error = 'Recovered after restart' WHERE id = ?",
                    (next_status, r["id"]),
                )
                recovered += 1
    return recovered


def _run_drive_collection_job(repo: SQLiteArchiveRepository, storage: StorageBackend) -> None:
    from collectors.gdrive import DriveCollectorService, GoogleDriveAPIClient, RcloneDriveClient

    data_dir = repo.db_path.parent
    auth_method = os.environ.get("GDRIVE_AUTH_METHOD", "oauth").lower()
    if auth_method == "rclone":
        client: Any = RcloneDriveClient(os.environ.get("RCLONE_REMOTE_NAME", "gdrive_sameface"))
    else:
        cid = os.environ.get("GDRIVE_CLIENT_ID", "")
        csec = os.environ.get("GDRIVE_CLIENT_SECRET", "")
        rtok = os.environ.get("GDRIVE_REFRESH_TOKEN", "")
        if not (cid and csec and rtok):
            raise RuntimeError("Google Drive OAuth credentials are not configured")
        client = GoogleDriveAPIClient(cid, csec, rtok)

    notif = NotificationDispatcher(
        NotificationConfig(
            telegram_bot_token=os.environ.get("TELEGRAM_BOT_TOKEN", ""),
            telegram_chat_id=os.environ.get("TELEGRAM_CHAT_ID", ""),
            smtp_host=os.environ.get("SMTP_HOST", ""),
            smtp_port=int(os.environ.get("SMTP_PORT", "587") or 587),
            smtp_user=os.environ.get("SMTP_USER", ""),
            smtp_password=os.environ.get("SMTP_PASSWORD", ""),
            email_to=os.environ.get("ALERT_EMAIL_TO", ""),
            log_path=data_dir / "notifications.jsonl",
        )
    )
    DriveCollectorService(client, repo, storage, data_dir / "staging", notifier=notif).collect_once()


def process_one_job(
    repo: SQLiteArchiveRepository,
    storage: StorageBackend,
    worker_id: str,
    handlers: dict[str, Callable[[dict[str, Any]], None]] | None = None,
) -> bool:
    """Claim and execute a single background processing job idempotently."""
    job = repo.claim_next_job(worker_id)
    if job is None:
        return False

    job_id = job["id"]
    job_type = job["job_type"]
    payload = job["payload"]
    try:
        if handlers and job_type in handlers:
            handlers[job_type](payload)
        elif job_type == "import_archive":
            run_import(payload["source_path"], repo=repo, storage=storage)
        elif job_type == "recalculate_chronology":
            recalculate_archive_chronology(repo)
        elif job_type == "backup_archive":
            ts = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
            dest = payload.get("backup_path") or str(repo.db_path.parent / "backups" / f"backup-{ts}.zip")
            create_backup_archive(storage, repo.db_path, dest)
        elif job_type == "generate_thumbnails":
            regenerate_thumbnails(repo, storage, media_ids=payload.get("media_ids"))
        elif job_type == "reprocess_alignment":
            reprocess_alignment(
                repo,
                storage,
                media_ids=payload.get("media_ids"),
                target_size=int(payload.get("target_size", 768)),
            )
        elif job_type in ("generate_monthly_composites", "generate_annual_composites"):
            run_archive_processing(
                repo,
                storage,
                target_size=int(payload.get("target_size", 768)),
                render_videos=False,
            )
        elif job_type == "render_videos":
            run_archive_processing(
                repo,
                storage,
                target_size=int(payload.get("target_size", 768)),
                render_videos=True,
                fps=int(payload.get("fps", 12)),
            )
        elif job_type == "collect_google_drive":
            _run_drive_collection_job(repo, storage)
        else:
            raise ValueError(f"Unsupported job_type: {job_type!r}")

        repo.complete_job(job_id)
        logger.info("completed job %s (%s)", job_id, job_type)
    except Exception as exc:
        repo.fail_job(job_id, str(exc))
        logger.error("failed job %s (%s): %s", job_id, job_type, exc)
    return True


def build_storage_from_env(data_dir: Path) -> StorageBackend:
    r2_ep = os.environ.get("R2_ENDPOINT_URL", "")
    r2_key = os.environ.get("R2_ACCESS_KEY_ID", "")
    if r2_ep and r2_key and "YOUR_ACCOUNT_ID" not in r2_ep and "CHANGE_ME" not in r2_key:
        return R2StorageBackend(
            endpoint_url=r2_ep,
            access_key_id=r2_key,
            secret_access_key=os.environ["R2_SECRET_ACCESS_KEY"],
            bucket_map={
                "originals": os.environ.get("R2_BUCKET_ORIGINALS", "sameface-originals"),
                "public-photos": os.environ.get("R2_BUCKET_PUBLIC", "sameface-public-photos"),
                "processed": os.environ.get("R2_BUCKET_PROCESSED", "sameface-processed"),
                "films": os.environ.get("R2_BUCKET_FILMS", "sameface-films"),
                "contact-sheets": os.environ.get("R2_BUCKET_CONTACT_SHEETS", "sameface-contact-sheets"),
            },
        )
    sb_url = os.environ.get("NEXT_PUBLIC_SUPABASE_URL", "")
    sb_key = os.environ.get("SUPABASE_SERVICE_ROLE_KEY", "")
    if sb_url and sb_key and "YOUR_PROJECT_REF" not in sb_url and "CHANGE_ME" not in sb_key:
        return SupabaseStorageBackend(
            supabase_url=sb_url,
            service_role_key=sb_key,
        )
    return LocalBucketStorage(data_dir / "buckets")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="SAME.FACE.EVERYDAY autonomous worker & collector runner.")
    parser.add_argument("--data-dir", default=os.environ.get("ARCHIVE_DATA_DIR", "../../data"))
    parser.add_argument("--once", action="store_true", help="Run pending jobs once and exit")
    parser.add_argument("--recover-stale-seconds", type=int, default=1800)
    args = parser.parse_args(argv)

    configure_structured_logging(os.environ.get("ARCHIVE_LOG_LEVEL", "INFO"))
    data_dir = Path(args.data_dir).resolve()
    repo = SQLiteArchiveRepository(data_dir / "archive.db")
    storage = build_storage_from_env(data_dir)
    worker_id = f"worker-{os.getpid()}"

    recovered = recover_stale_jobs(repo, stale_after_seconds=args.recover_stale_seconds)
    if recovered:
        logger.warning("recovered %d stale job(s) from prior run", recovered)

    running = True

    def _stop(signum: int, frame: Any) -> None:
        nonlocal running
        running = False

    signal.signal(signal.SIGINT, _stop)
    signal.signal(signal.SIGTERM, _stop)

    while running:
        did_work = process_one_job(repo, storage, worker_id)
        if args.once and not did_work:
            break
        if not did_work:
            time.sleep(2.0)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
