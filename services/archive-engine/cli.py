"""Unified CLI entrypoint for SAME.FACE.EVERYDAY archive engine operations."""

from __future__ import annotations

import argparse
from dataclasses import asdict
from datetime import date
import json
import os
from pathlib import Path

from collectors.worker import build_storage_from_env
from importers.pipeline import (
    apply_owner_nov2026_fixes,
    apply_owner_override,
    preview_import,
    run_import,
)
from processing.face_pipeline import run_archive_processing
from storage.buckets import create_backup_archive, restore_backup_archive
from storage.cloud_sync import sync_local_archive_to_cloud
from storage.db import SQLiteArchiveRepository


def _load_dotenv_if_present(repo_root: Path) -> None:
    env_file = repo_root / ".env"
    if not env_file.is_file():
        return
    for line in env_file.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        os.environ.setdefault(k.strip(), v.strip())


def main(argv: list[str] | None = None) -> int:
    _load_dotenv_if_present(Path(__file__).resolve().parents[2])
    parser = argparse.ArgumentParser(description="SAME.FACE.EVERYDAY Archive Engine CLI")
    parser.add_argument(
        "--data-dir",
        default=os.environ.get("ARCHIVE_DATA_DIR", str(Path(__file__).resolve().parents[2] / "data")),
        help="Archive data directory containing archive.db and local buckets",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_imp = sub.add_parser("import", help="Idempotently import an Instagram ZIP or extracted folder")
    p_imp.add_argument("source", help="Path to export ZIP or folder")
    p_imp.add_argument("--apply-nov2026-fixes", action="store_true", help="Apply verified owner overrides for Day 276, 288, 298")

    p_prev = sub.add_parser("preview", help="Preview an import without modifying the database")
    p_prev.add_argument("source", help="Path to export ZIP or folder")

    sub.add_parser("apply-nov2026-fixes", help="Apply verified owner overrides for Day 276, 288, and 298")

    p_ov = sub.add_parser("override", help="Apply a manual day/date override")
    p_ov.add_argument("--media-id", required=True)
    p_ov.add_argument("--day-number", type=int, required=True)
    p_ov.add_argument("--capture-date", required=True, help="YYYY-MM-DD")
    p_ov.add_argument("--reason", required=True)

    p_proc = sub.add_parser("process", help="Run CV face alignment, composites, contact sheets, and video generation")
    p_proc.add_argument("--size", type=int, default=768)
    p_proc.add_argument("--fps", type=int, default=12)
    p_proc.add_argument("--no-videos", action="store_true")

    p_bk = sub.add_parser("backup", help="Create a checksummed backup ZIP of buckets and DB")
    p_bk.add_argument("dest", help="Output backup ZIP path")

    p_rs = sub.add_parser("restore", help="Restore buckets and DB from a verified backup ZIP")
    p_rs.add_argument("src", help="Input backup ZIP path")

    sub.add_parser("run-worker-once", help="Process all currently queued background jobs and exit")

    p_sync = sub.add_parser("sync-cloud", help="Migrate local SQLite archive and buckets to Postgres + Supabase Storage / R2")
    p_sync.add_argument("--force-upload", action="store_true", help="Re-upload existing remote bucket objects")
    p_sync.add_argument("--no-schema", action="store_true", help="Skip automatic SQL migration check before syncing")

    args = parser.parse_args(argv)
    data_dir = Path(args.data_dir).resolve()
    repo = SQLiteArchiveRepository(data_dir / "archive.db")
    storage = build_storage_from_env(data_dir)

    if args.command == "preview":
        prev = preview_import(args.source, repo=repo)
        print(json.dumps(asdict(prev), indent=2, default=str))
        return 0

    if args.command == "import":
        res = run_import(args.source, repo=repo, storage=storage)
        out: dict[str, object] = {"import": asdict(res)}
        if args.apply_nov2026_fixes:
            out["owner_fixes"] = apply_owner_nov2026_fixes(repo, actor="owner")
        print(json.dumps(out, indent=2, default=str))
        return 0

    if args.command == "apply-nov2026-fixes":
        print(json.dumps(apply_owner_nov2026_fixes(repo, actor="owner"), indent=2, default=str))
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
        print(json.dumps(res, indent=2, default=str))
        return 0

    if args.command == "process":
        res = run_archive_processing(
            repo=repo,
            storage=storage,
            target_size=args.size,
            render_videos=not args.no_videos,
            fps=args.fps,
        )
        print(json.dumps(res, indent=2, default=str))
        return 0

    if args.command == "backup":
        print(json.dumps(create_backup_archive(storage, data_dir / "archive.db", args.dest), indent=2))
        return 0

    if args.command == "restore":
        print(json.dumps(restore_backup_archive(args.src, storage, data_dir / "archive.db"), indent=2))
        return 0

    if args.command == "run-worker-once":
        from collectors.worker import process_one_job, recover_stale_jobs

        recover_stale_jobs(repo)
        count = 0
        while process_one_job(repo, storage, f"cli-{os.getpid()}"):
            count += 1
        print(json.dumps({"jobs_processed": count}))
        return 0

    if args.command == "sync-cloud":
        db_url = os.environ.get("DATABASE_URL")
        if not db_url:
            raise RuntimeError("DATABASE_URL environment variable is required for sync-cloud")
        res = sync_local_archive_to_cloud(
            data_dir=data_dir,
            database_url=db_url,
            storage=storage,
            force_upload=args.force_upload,
            apply_schema=not args.no_schema,
        )
        print(json.dumps(res, indent=2))
        return 0

    return 1


if __name__ == "__main__":
    raise SystemExit(main())
