"""Tests for the Postgres backend, backend selection, privacy sync, incremental work and collector config."""

from __future__ import annotations

from datetime import date
import io
import json
import os
from pathlib import Path

import numpy as np
import pytest

from importers.pipeline import (
    apply_owner_override,
    load_override_file,
    run_import,
    sync_public_assets,
)
from storage.buckets import LocalBucketStorage, build_storage
from storage.db import PostgresArchiveRepository, SQLiteArchiveRepository, build_repository
from tests.test_import_pipeline import _sample_jpeg_bytes, _write_test_export_zip

TEST_DATABASE_URL = os.environ.get("TEST_DATABASE_URL", "")
MIGRATIONS = Path(__file__).resolve().parents[3] / "database" / "migrations"


# ---------------------------------------------------------------- helpers


class CountingStorage(LocalBucketStorage):
    def __init__(self, root):
        super().__init__(root)
        self.puts: list[tuple[str, str]] = []

    def put_bytes(self, bucket, key, data, content_type="application/octet-stream"):
        self.puts.append((bucket, key))
        return super().put_bytes(bucket, key, data, content_type=content_type)


def _export(tmp_path: Path, name: str, days: list[int]) -> Path:
    zp = tmp_path / name
    posts = []
    for d in days:
        dt = date.fromordinal(date(2026, 1, 1).toordinal() + d - 1)
        cap = f"Day {d}, {dt.strftime('%B')} {dt.day}."
        posts.append((f"m{d}", cap, f"{dt.strftime('%b %d, %Y')} 9:00 pm", _sample_jpeg_bytes(d)))
    _write_test_export_zip(zp, posts)
    return zp


# ---------------------------------------------------------------- backend selection


def test_local_backend_ignores_cloud_keys_in_env(tmp_path, monkeypatch):
    monkeypatch.delenv("ARCHIVE_BACKEND", raising=False)
    monkeypatch.setenv("NEXT_PUBLIC_SUPABASE_URL", "https://abc.supabase.co")
    monkeypatch.setenv("SUPABASE_SERVICE_ROLE_KEY", "real-looking-key")
    assert isinstance(build_storage(tmp_path), LocalBucketStorage)
    assert isinstance(build_repository(tmp_path), SQLiteArchiveRepository)


def test_cloud_backend_requires_database_url_and_cloud_storage(tmp_path, monkeypatch):
    monkeypatch.setenv("ARCHIVE_BACKEND", "cloud")
    monkeypatch.delenv("DATABASE_URL", raising=False)
    with pytest.raises(RuntimeError, match="DATABASE_URL"):
        build_repository(tmp_path)
    for k in ("R2_ENDPOINT_URL", "R2_ACCESS_KEY_ID", "NEXT_PUBLIC_SUPABASE_URL", "SUPABASE_SERVICE_ROLE_KEY"):
        monkeypatch.delenv(k, raising=False)
    with pytest.raises(RuntimeError, match="ARCHIVE_BACKEND=cloud"):
        build_storage(tmp_path)


def test_settings_seeded_from_env(tmp_path, monkeypatch):
    monkeypatch.setenv("PROJECT_START_DATE", "2027-01-01")
    monkeypatch.setenv("PROJECT_TIMEZONE", "Europe/London")
    monkeypatch.setenv("CURRENT_EDITION", "2027")
    monkeypatch.setenv("GDRIVE_POLL_INTERVAL_SECONDS", "3600")
    monkeypatch.setenv("GDRIVE_FOLDER_ID", "folder-xyz")
    s = SQLiteArchiveRepository(tmp_path / "a.db").get_settings()
    assert s["project_start_date"] == "2027-01-01"
    assert s["timezone"] == "Europe/London"
    assert s["current_edition"] == 2027
    assert s["polling_interval_seconds"] == 3600
    assert s["gdrive_folder_id"] == "folder-xyz"


# ---------------------------------------------------------------- privacy


def test_hiding_a_photo_removes_its_public_copies(tmp_path):
    repo = SQLiteArchiveRepository(tmp_path / "a.db")
    storage = LocalBucketStorage(tmp_path / "buckets")
    run_import(_export(tmp_path, "e.zip", [1, 2]), repo=repo, storage=storage)
    assert storage.exists("public-photos", "display/m1.jpg")

    with repo.transaction() as conn:
        conn.execute("UPDATE photos SET publication_status = 'hidden' WHERE instagram_media_id = 'm1'")
    res = sync_public_assets(repo, storage)
    assert res["public_copies_removed"] == 2
    assert not storage.exists("public-photos", "display/m1.jpg")
    assert not storage.exists("public-photos", "thumb/m1.jpg")
    assert storage.exists("originals", "m1.jpg")
    kinds = {a["asset_kind"] for a in repo.list_assets() if a["storage_key"].startswith(("display/m1", "thumb/m1"))}
    assert kinds == set()

    # Republishing rebuilds them from the original
    with repo.transaction() as conn:
        conn.execute("UPDATE photos SET publication_status = 'published' WHERE instagram_media_id = 'm1'")
    assert sync_public_assets(repo, storage)["public_copies_created"] == 1
    assert storage.exists("public-photos", "display/m1.jpg")


# ---------------------------------------------------------------- incremental import


def test_cumulative_export_does_not_reupload_unchanged_photos(tmp_path):
    repo = SQLiteArchiveRepository(tmp_path / "a.db")
    storage = CountingStorage(tmp_path / "buckets")
    run_import(_export(tmp_path, "nov.zip", [1, 2, 3]), repo=repo, storage=storage)
    assert len(storage.puts) == 9  # 3 x (original, display, thumbnail)

    storage.puts.clear()
    res = run_import(_export(tmp_path, "dec.zip", [1, 2, 3, 4]), repo=repo, storage=storage)
    assert res.records_added == 1
    assert sorted(storage.puts) == [
        ("originals", "m4.jpg"),
        ("public-photos", "display/m4.jpg"),
        ("public-photos", "thumb/m4.jpg"),
    ]
    summary = repo.list_imports()[0]["audit_summary"]
    assert summary["unchanged_photos"] == 3


def test_original_is_never_overwritten_by_different_bytes(tmp_path):
    repo = SQLiteArchiveRepository(tmp_path / "a.db")
    storage = LocalBucketStorage(tmp_path / "buckets")
    run_import(_export(tmp_path, "a.zip", [1]), repo=repo, storage=storage)
    first = storage.get_bytes("originals", "m1.jpg")

    zp = tmp_path / "b.zip"
    _write_test_export_zip(zp, [("m1", "Day 1, January 1.", "Jan 01, 2026 9:00 pm", _sample_jpeg_bytes(99))])
    run_import(zp, repo=repo, storage=storage)
    assert storage.get_bytes("originals", "m1.jpg") == first
    assert repo.list_imports()[0]["audit_summary"]["originals_preserved"] == ["m1"]


# ---------------------------------------------------------------- overrides file


def test_override_file_round_trip(tmp_path):
    f = tmp_path / "ov.json"
    f.write_text(json.dumps({"overrides": [{"media_id": "1", "day_number": 5, "capture_date": "2026-01-05", "reason": "x"}]}))
    items = load_override_file(f)
    assert items[0]["day_number"] == 5 and items[0]["capture_date"] == date(2026, 1, 5)
    shipped = load_override_file(Path(__file__).resolve().parents[1] / "overrides" / "2026-11-owner-fixes.json")
    assert {i["day_number"] for i in shipped} == {276, 288, 298}


# ---------------------------------------------------------------- processing


def test_streamed_moving_average_matches_full_stack():
    import cv2
    from processing.face_pipeline import _decode_rgb_image, _encode_jpeg, _moving_average_frames

    items = []
    yy, xx = np.mgrid[0:64, 0:64]
    for i in range(7):
        arr = np.stack([(xx * 3 + i * 20) % 256, (yy * 2 + i * 10) % 256, np.full_like(xx, 40 * i % 256)], axis=-1)
        arr = arr.astype(np.uint8)
        items.append((i + 1, f"2026-01-{i + 1:02d}", _encode_jpeg(arr, quality=95)))
    streamed = _moving_average_frames(items, window_days=3, size=32)

    stack = [cv2.resize(_decode_rgb_image(b), (32, 32), interpolation=cv2.INTER_AREA).astype(np.float64) for _, _, b in items]
    for idx in range(len(items)):
        lo = max(0, idx - 2)
        expected = np.clip(sum(stack[lo : idx + 1]) / (idx + 1 - lo), 0, 255).astype(np.uint8)
        got = _decode_rgb_image(streamed[idx][2])
        assert np.abs(got.astype(int) - expected.astype(int)).mean() < 4  # JPEG noise only


def test_second_process_run_reuses_alignment_and_outputs(tmp_path):
    from processing.face_pipeline import run_archive_processing

    repo = SQLiteArchiveRepository(tmp_path / "a.db")
    storage = LocalBucketStorage(tmp_path / "buckets")
    run_import(_export(tmp_path, "e.zip", [1, 2, 3]), repo=repo, storage=storage)

    first = run_archive_processing(repo, storage, target_size=128, render_videos=False)
    assert first["realigned_count"] == 3
    second = run_archive_processing(repo, storage, target_size=128, render_videos=False)
    assert second["realigned_count"] == 0
    assert second["outputs_unchanged"] >= 4  # rolling, monthly composite + sheet, annual composite + sheet
    forced = run_archive_processing(repo, storage, target_size=128, render_videos=False, full=True)
    assert forced["realigned_count"] == 3


# ---------------------------------------------------------------- collector + notifications


def test_collector_reads_folder_id_from_env(tmp_path, monkeypatch):
    from collectors.gdrive import DriveCollectorService

    seen = {}

    class FakeClient:
        def list_folder(self, folder_id):
            seen["folder"] = folder_id
            return []

    monkeypatch.delenv("GDRIVE_FOLDER_ID", raising=False)
    repo = SQLiteArchiveRepository(tmp_path / "a.db")
    monkeypatch.setenv("GDRIVE_FOLDER_ID", "env-folder-123")
    svc = DriveCollectorService(FakeClient(), repo, LocalBucketStorage(tmp_path / "b"), tmp_path / "staging")
    svc.collect_once()
    assert seen["folder"] == "env-folder-123"

    monkeypatch.setenv("GDRIVE_FOLDER_ID", "CHANGE_ME")
    with pytest.raises(ValueError, match="GDRIVE_FOLDER_ID"):
        svc.collect_once()


def test_rclone_download_uses_folder_path(tmp_path, monkeypatch):
    import subprocess
    from collectors.gdrive import RcloneDriveClient

    calls = []
    monkeypatch.setattr(
        subprocess,
        "check_output",
        lambda *a, **k: json.dumps([{"Path": "export.zip", "Name": "export.zip", "Size": 3, "IsDir": False}]),
    )
    monkeypatch.setattr(subprocess, "check_call", lambda args, **k: calls.append(args) or 0)
    client = RcloneDriveClient("gd")
    item = client.list_folder("Instagram/Exports")[0]
    client.download_file(item, tmp_path / "x.part")
    assert calls[0][2] == "gd:Instagram/Exports/export.zip"


def test_notification_channel_and_smtp_fields_from_env(monkeypatch):
    from notifications.notifier import NotificationConfig

    for k, v in {
        "TELEGRAM_BOT_TOKEN": "t",
        "TELEGRAM_CHAT_ID": "c",
        "SMTP_HOST": "smtp.example.com",
        "SMTP_PORT": "465",
        "SMTP_USER": "u",
        "SMTP_PASSWORD": "p",
        "ALERT_EMAIL_TO": "to@example.com",
    }.items():
        monkeypatch.setenv(k, v)
    monkeypatch.setenv("NOTIFICATION_CHANNEL", "email")
    cfg = NotificationConfig.from_env()
    assert cfg.telegram_bot_token == "" and cfg.smtp_host == "smtp.example.com"
    assert (cfg.smtp_port, cfg.smtp_user, cfg.smtp_password) == (465, "u", "p")
    monkeypatch.setenv("NOTIFICATION_CHANNEL", "telegram_or_email")  # old placeholder = all channels
    cfg = NotificationConfig.from_env()
    assert cfg.telegram_bot_token == "t" and cfg.email_to == "to@example.com"


# ---------------------------------------------------------------- PostgreSQL


@pytest.fixture()
def pg_url():
    if not TEST_DATABASE_URL:
        pytest.skip("TEST_DATABASE_URL not set")
    import psycopg

    with psycopg.connect(TEST_DATABASE_URL, autocommit=True) as conn:
        conn.execute("DROP SCHEMA IF EXISTS public CASCADE")
        conn.execute("CREATE SCHEMA public")
        for role in ("anon", "authenticated"):
            conn.execute(
                f"DO $$ BEGIN IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = '{role}') "
                f"THEN CREATE ROLE {role}; END IF; END $$"
            )
    from storage.cloud_sync import apply_migrations

    applied = apply_migrations(TEST_DATABASE_URL, MIGRATIONS)
    assert applied[0] == "0001_initial_schema.sql"
    return TEST_DATABASE_URL


def test_postgres_repository_runs_the_whole_pipeline(tmp_path, pg_url):
    repo = PostgresArchiveRepository(pg_url, data_dir=tmp_path)
    storage = LocalBucketStorage(tmp_path / "buckets")
    assert repo.get_settings()["project_start_date"] == "2026-01-01"

    res = run_import(_export(tmp_path, "e.zip", [1, 2, 3]), repo=repo, storage=storage)
    assert res.records_added == 3 and res.status == "completed"
    photos = repo.list_photos()
    assert [p["day_number"] for p in photos] == [1, 2, 3]
    assert all(p["publication_status"] == "published" for p in photos)
    assert repo.get_public_photo_by_day(2)["instagram_media_id"] == "m2"
    assert len(repo.list_assets(["display"])) == 3

    # idempotent re-import
    assert run_import(_export(tmp_path, "e.zip", [1, 2, 3]), repo=repo, storage=storage).idempotent_skip

    # override + recalc + audit
    apply_owner_override(repo, "m3", 3, date(2026, 1, 3), reason="check", actor="owner")
    assert "m3" in repo.list_overrides()
    assert any(a["action"] == "upsert_date_override" for a in repo.list_audit_logs())

    # job queue with SKIP LOCKED
    jid = repo.enqueue_job("recalculate_chronology", {"x": 1})
    job = repo.claim_next_job("w1")
    assert job["id"] == jid and job["payload"] == {"x": 1}
    assert repo.claim_next_job("w2") is None
    repo.complete_job(jid)

    # worker processes an admin-queued job against Postgres
    from collectors.worker import process_one_job

    repo.enqueue_job("sync_public_assets", {})
    assert process_one_job(repo, storage, "w1")
    assert repo.list_jobs()[0]["status"] == "completed"

    # processing writes asset rows in Postgres
    from processing.face_pipeline import run_archive_processing

    out = run_archive_processing(repo, storage, target_size=128, render_videos=False)
    assert out["processed_count"] == 3
    assert repo.get_asset("processed", "composites/annual-2026.jpg") is not None

    tables = repo.export_tables()
    assert len(tables["photos"]) == 3
    repo.close()


def test_sync_cloud_does_not_overwrite_postgres_edits(tmp_path, pg_url):
    import psycopg
    from storage.cloud_sync import sync_local_archive_to_cloud

    local_repo = SQLiteArchiveRepository(tmp_path / "archive.db")
    local_storage = LocalBucketStorage(tmp_path / "buckets")
    run_import(_export(tmp_path, "e.zip", [1, 2]), repo=local_repo, storage=local_storage)
    cloud_storage = LocalBucketStorage(tmp_path / "cloud")

    first = sync_local_archive_to_cloud(tmp_path, pg_url, cloud_storage, apply_schema=False)
    assert first["photos_synced"] == 2 and first["photos_already_in_postgres_kept"] == 0

    with psycopg.connect(pg_url) as conn:
        conn.execute("UPDATE photos SET publication_status = 'hidden' WHERE instagram_media_id = 'm1'")

    second = sync_local_archive_to_cloud(tmp_path, pg_url, cloud_storage, apply_schema=False)
    assert second["photos_already_in_postgres_kept"] == 2
    with psycopg.connect(pg_url) as conn:
        status = conn.execute("SELECT publication_status FROM photos WHERE instagram_media_id = 'm1'").fetchone()[0]
    assert status == "hidden"

    sync_local_archive_to_cloud(tmp_path, pg_url, cloud_storage, apply_schema=False, overwrite=True)
    with psycopg.connect(pg_url) as conn:
        status = conn.execute("SELECT publication_status FROM photos WHERE instagram_media_id = 'm1'").fetchone()[0]
    assert status == "published"


# ---------------------------------------------------------------- cycle (engine on the owner's computer)


def test_cycle_runs_queued_jobs_and_skips_drive_without_folder(tmp_path, monkeypatch, capsys):
    import cli

    monkeypatch.delenv("GDRIVE_FOLDER_ID", raising=False)
    monkeypatch.setattr("archive_env.load_dotenv_if_present", lambda *a, **k: None)
    monkeypatch.setattr(cli, "load_dotenv_if_present", lambda *a, **k: None)
    repo = SQLiteArchiveRepository(tmp_path / "archive.db")
    storage = LocalBucketStorage(tmp_path / "buckets")
    run_import(_export(tmp_path, "e.zip", [1, 2]), repo, storage)
    repo.enqueue_job("recalculate_chronology", {"source": "admin_edit"})

    code = cli.main(["--data-dir", str(tmp_path), "--backend", "local", "cycle"])
    out = json.loads(capsys.readouterr().out)
    assert code == 0, out
    assert out["jobs_processed"] == 1
    assert out["drive"].startswith("skipped")
    assert out["processing"].startswith("skipped")
    assert all(j["status"] == "completed" for j in repo.list_jobs())
