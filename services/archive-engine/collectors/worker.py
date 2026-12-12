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

from archive_env import default_data_dir, load_dotenv_if_present
from importers.pipeline import recalculate_archive_chronology, run_import, sync_public_assets
from processing.face_pipeline import (
    regenerate_thumbnails,
    reprocess_alignment,
    run_archive_processing,
)
from storage.buckets import StorageBackend, build_storage, create_backup_archive
from storage.db import PostgresArchiveRepository, SQLiteArchiveRepository, build_repository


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
    from collectors.gdrive import run_drive_collection

    data_dir = getattr(repo, "data_dir", None) or repo.db_path.parent
    run_drive_collection(repo, storage, data_dir)


def run_backup(repo: SQLiteArchiveRepository, storage: StorageBackend, dest: str | Path) -> dict[str, object]:
    """Backup buckets plus the SQLite file (local) or a JSON export of every table (cloud)."""
    if isinstance(repo, PostgresArchiveRepository):
        return create_backup_archive(storage, None, dest, db_tables=repo.export_tables())
    return create_backup_archive(storage, repo.db_path, dest)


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
            sync_public_assets(repo, storage, media_ids=payload.get("media_ids"))
        elif job_type == "sync_public_assets":
            sync_public_assets(repo, storage, media_ids=payload.get("media_ids"))
        elif job_type == "backup_archive":
            ts = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
            dest = payload.get("backup_path") or str(repo.db_path.parent / "backups" / f"backup-{ts}.zip")
            run_backup(repo, storage, dest)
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
                full=bool(payload.get("full", False)),
            )
        elif job_type == "render_videos":
            run_archive_processing(
                repo,
                storage,
                target_size=int(payload.get("target_size", 768)),
                render_videos=True,
                fps=int(payload.get("fps", 12)),
                full=bool(payload.get("full", False)),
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
    """Storage matching ARCHIVE_BACKEND (kept for older imports; use storage.buckets.build_storage)."""
    return build_storage(data_dir)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="SAME.FACE.EVERYDAY autonomous worker & collector runner.")
    load_dotenv_if_present()
    parser.add_argument("--data-dir", default=str(default_data_dir()))
    parser.add_argument("--once", action="store_true", help="Run pending jobs once and exit")
    parser.add_argument("--recover-stale-seconds", type=int, default=1800)
    parser.add_argument(
        "--poll-drive",
        action="store_true",
        default=os.environ.get("WORKER_POLL_DRIVE", "").lower() in ("1", "true", "yes"),
        help="Also queue a Google Drive collection every polling_interval_seconds (Admin > Settings). "
        "Use this instead of the systemd timer, e.g. under Docker.",
    )
    args = parser.parse_args(argv)

    configure_structured_logging(os.environ.get("ARCHIVE_LOG_LEVEL", "INFO"))
    data_dir = Path(args.data_dir).resolve()
    repo = build_repository(data_dir)
    storage = build_storage(data_dir)
    logger.info("worker started (backend=%s, data_dir=%s)", type(repo).__name__, data_dir)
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

    last_poll = 0.0
    while running:
        if args.poll_drive:
            try:
                interval = int(repo.get_settings().get("polling_interval_seconds") or 21600)
            except Exception:
                interval = 21600
            if time.monotonic() - last_poll >= max(interval, 300):
                repo.enqueue_job("collect_google_drive", {"source": "worker_schedule"}, max_attempts=1)
                last_poll = time.monotonic()
        did_work = process_one_job(repo, storage, worker_id)
        if args.once and not did_work:
            break
        if not did_work:
            time.sleep(2.0)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
