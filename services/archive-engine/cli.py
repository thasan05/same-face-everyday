"""Unified CLI entrypoint for SAME.FACE.EVERYDAY archive engine operations.

Backend selection (see docs/ARCHITECTURE.md):
  ARCHIVE_BACKEND=local  (default) SQLite data/archive.db + data/buckets folders
  ARCHIVE_BACKEND=cloud  Postgres DATABASE_URL + R2 or Supabase Storage (production)
"""

from __future__ import annotations

import argparse
from dataclasses import asdict
from datetime import date
import json
import os
from pathlib import Path
from typing import Any

from archive_env import ENGINE_ROOT, default_data_dir, load_dotenv_if_present


def _print(obj: object) -> None:
    print(json.dumps(obj, indent=2, default=str))


def main(argv: list[str] | None = None) -> int:
    load_dotenv_if_present()

    from importers.pipeline import (
        NOV2026_FIXES_FILE,
        apply_override_file,
        apply_owner_override,
        preview_import,
        recalculate_archive_chronology,
        run_import,
        sync_public_assets,
    )
    from processing.face_pipeline import run_archive_processing
    from storage.buckets import build_storage, restore_backup_archive
    from storage.db import PostgresArchiveRepository, archive_backend, build_repository

    parser = argparse.ArgumentParser(description="SAME.FACE.EVERYDAY Archive Engine CLI")
    parser.add_argument(
        "--data-dir",
        default=str(default_data_dir()),
        help="Archive data directory (archive.db, local buckets, staging, backups)",
    )
    parser.add_argument(
        "--backend",
        choices=("local", "cloud"),
        default=None,
        help="Override ARCHIVE_BACKEND for this command",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_imp = sub.add_parser("import", help="Idempotently import an Instagram ZIP or extracted folder")
    p_imp.add_argument("source", help="Path to export ZIP or folder")
    p_imp.add_argument("--overrides", help="JSON file of owner overrides to apply after the import")
    p_imp.add_argument(
        "--apply-nov2026-fixes",
        action="store_true",
        help=f"Shortcut for --overrides {NOV2026_FIXES_FILE.relative_to(ENGINE_ROOT)}",
    )

    p_prev = sub.add_parser("preview", help="Preview an import without modifying the database")
    p_prev.add_argument("source", help="Path to export ZIP or folder")

    p_ovf = sub.add_parser("apply-overrides", help="Apply owner overrides from a JSON file")
    p_ovf.add_argument("file", help="JSON file, see overrides/2026-11-owner-fixes.json")
    sub.add_parser("apply-nov2026-fixes", help="Apply overrides/2026-11-owner-fixes.json (Days 276, 288, 298)")

    p_ov = sub.add_parser("override", help="Apply a manual day/date override")
    p_ov.add_argument("--media-id", required=True)
    p_ov.add_argument("--day-number", type=int, required=True)
    p_ov.add_argument("--capture-date", required=True, help="YYYY-MM-DD")
    p_ov.add_argument("--reason", required=True)

    sub.add_parser("recalculate", help="Recalculate chronology and sync public copies with publication status")
    sub.add_parser("sync-public", help="Remove public copies of unpublished photos and rebuild missing ones")

    p_proc = sub.add_parser("process", help="Face alignment, composites, contact sheets and films (incremental)")
    p_proc.add_argument("--size", type=int, default=768)
    p_proc.add_argument("--fps", type=int, default=12)
    p_proc.add_argument("--no-videos", action="store_true")
    p_proc.add_argument("--full", action="store_true", help="Rebuild every output even if its inputs are unchanged")

    p_bk = sub.add_parser("backup", help="Create a checksummed backup ZIP of buckets and database")
    p_bk.add_argument("dest", help="Output backup ZIP path")

    p_rs = sub.add_parser("restore", help="Restore buckets (and the SQLite file in local mode) from a backup ZIP")
    p_rs.add_argument("src", help="Input backup ZIP path")

    sub.add_parser("run-worker-once", help="Process all currently queued background jobs and exit")

    p_cyc = sub.add_parser(
        "cycle",
        help="Everything the archive needs, once: queued admin jobs, Google Drive collection, processing",
    )
    p_cyc.add_argument("--skip-drive", action="store_true", help="Do not poll Google Drive this time")
    p_cyc.add_argument("--full", action="store_true", help="Rebuild all processed outputs instead of only changed ones")

    p_col = sub.add_parser("collect", help="Poll Google Drive once and import new exports (no processing; see cycle)")
    p_col.add_argument("--folder-id", default=None, help="Override the Drive folder for this run")

    sub.add_parser("db-migrate", help="Apply database/migrations/*.sql to DATABASE_URL")

    p_sync = sub.add_parser(
        "sync-cloud",
        help="One-time migration of the local SQLite archive and buckets into Postgres + cloud storage",
    )
    p_sync.add_argument("--force-upload", action="store_true", help="Re-upload existing remote bucket objects")
    p_sync.add_argument("--no-schema", action="store_true", help="Skip automatic SQL migration before syncing")
    p_sync.add_argument(
        "--overwrite",
        action="store_true",
        help="Overwrite rows that already exist in Postgres (default: only insert missing rows)",
    )

    args = parser.parse_args(argv)
    data_dir = Path(args.data_dir).resolve()
    backend = args.backend or archive_backend()

    if args.command == "db-migrate":
        from storage.cloud_sync import apply_migrations

        db_url = os.environ.get("DATABASE_URL", "").strip()
        if not db_url:
            raise RuntimeError("DATABASE_URL is required for db-migrate")
        _print({"applied": apply_migrations(db_url)})
        return 0

    if args.command == "sync-cloud":
        from storage.buckets import build_cloud_storage_from_env
        from storage.cloud_sync import sync_local_archive_to_cloud

        db_url = os.environ.get("DATABASE_URL", "").strip()
        if not db_url:
            raise RuntimeError("DATABASE_URL environment variable is required for sync-cloud")
        cloud_storage = build_cloud_storage_from_env()
        if cloud_storage is None:
            raise RuntimeError("sync-cloud needs R2 or Supabase Storage credentials")
        res = sync_local_archive_to_cloud(
            data_dir=data_dir,
            database_url=db_url,
            storage=cloud_storage,
            force_upload=args.force_upload,
            apply_schema=not args.no_schema,
            overwrite=args.overwrite,
        )
        _print(res)
        return 0

    repo = build_repository(data_dir, backend)
    storage = build_storage(data_dir, backend)

    if args.command == "preview":
        _print(asdict(preview_import(args.source, repo=repo)))
        return 0

    if args.command == "import":
        res = run_import(args.source, repo=repo, storage=storage)
        out: dict[str, object] = {"import": asdict(res)}
        override_file = args.overrides or (str(NOV2026_FIXES_FILE) if args.apply_nov2026_fixes else None)
        if override_file:
            out["owner_fixes"] = apply_override_file(repo, override_file, actor="owner")
            out["public_assets"] = sync_public_assets(repo, storage)
        _print(out)
        return 0

    if args.command in ("apply-overrides", "apply-nov2026-fixes"):
        path = args.file if args.command == "apply-overrides" else str(NOV2026_FIXES_FILE)
        res = apply_override_file(repo, path, actor="owner")
        res["public_assets"] = sync_public_assets(repo, storage)
        _print(res)
        return 0

    if args.command == "override":
        res = apply_owner_override(
            repo=repo,
            instagram_media_id=args.media_id,
            corrected_day_number=args.day_number,
            corrected_capture_date=date.fromisoformat(args.capture_date),
            reason=args.reason,
            actor="owner",
        )
        res["public_assets"] = sync_public_assets(repo, storage)
        _print(res)
        return 0

    if args.command == "recalculate":
        res = recalculate_archive_chronology(repo)
        res["public_assets"] = sync_public_assets(repo, storage)
        _print(res)
        return 0

    if args.command == "sync-public":
        _print(sync_public_assets(repo, storage))
        return 0

    if args.command == "process":
        _print(
            run_archive_processing(
                repo=repo,
                storage=storage,
                target_size=args.size,
                render_videos=not args.no_videos,
                fps=args.fps,
                full=args.full,
            )
        )
        return 0

    if args.command == "backup":
        from collectors.worker import run_backup

        _print(run_backup(repo, storage, args.dest))
        return 0

    if args.command == "restore":
        db_target = None if isinstance(repo, PostgresArchiveRepository) else data_dir / "archive.db"
        res = restore_backup_archive(args.src, storage, db_target)
        if db_target is None:
            res["note"] = "Cloud backend: buckets restored; restore tables from database/tables.json with your Postgres tools"
        _print(res)
        return 0

    if args.command == "run-worker-once":
        from collectors.worker import process_one_job, recover_stale_jobs

        recover_stale_jobs(repo)
        count = 0
        while process_one_job(repo, storage, f"cli-{os.getpid()}"):
            count += 1
        _print({"jobs_processed": count})
        return 0

    if args.command == "cycle":
        return _run_cycle(repo, storage, data_dir, skip_drive=args.skip_drive, full=args.full)

    if args.command == "collect":
        from collectors.gdrive import run_drive_collection

        res = run_drive_collection(repo, storage, data_dir, folder_id=args.folder_id)
        _print(asdict(res))
        return 1 if res.failed else 0

    return 1


def _run_cycle(repo: Any, storage: Any, data_dir: Path, *, skip_drive: bool, full: bool) -> int:
    """One complete archive run, meant for the owner's computer (scheduled task or by hand).

    1. Run jobs queued by the hosted admin (recalculations, Drive polls, processing).
    2. Collect new Instagram exports from Google Drive, if a folder is configured.
    3. Process (align, composites, films) when anything new was imported, or with --full.
    4. Run any jobs that steps 2-3 queued.
    """
    from collectors.gdrive import configured_drive_folder_from_env, run_drive_collection
    from collectors.worker import process_one_job, recover_stale_jobs
    from processing.face_pipeline import run_archive_processing

    worker_id = f"cycle-{os.getpid()}"
    summary: dict[str, Any] = {"jobs_processed": 0, "drive": None, "processing": None, "errors": []}

    def drain() -> None:
        recover_stale_jobs(repo)
        while process_one_job(repo, storage, worker_id):
            summary["jobs_processed"] += 1

    drain()
    imported = 0
    if skip_drive:
        summary["drive"] = "skipped (--skip-drive)"
    else:
        folder = repo.get_settings().get("gdrive_folder_id") or configured_drive_folder_from_env()
        if not folder:
            summary["drive"] = "skipped (no GDRIVE_FOLDER_ID and no Drive folder in admin settings)"
        else:
            try:
                res = run_drive_collection(repo, storage, data_dir)
                imported = res.newly_processed
                summary["drive"] = {
                    "exports_seen": res.exports_seen,
                    "newly_imported": res.newly_processed,
                    "already_imported": res.skipped_already_processed,
                    "failed": res.failed,
                }
                if res.failed:
                    summary["errors"].append("some Drive exports failed; see drive.failed")
            except Exception as exc:  # keep going: queued jobs and processing still matter
                summary["errors"].append(f"drive collection failed: {exc}")
    if imported or full:
        try:
            summary["processing"] = run_archive_processing(repo, storage, full=full)
        except Exception as exc:
            summary["errors"].append(f"processing failed: {exc}")
    else:
        summary["processing"] = "skipped (nothing new imported)"
    drain()
    _print(summary)
    return 1 if summary["errors"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
