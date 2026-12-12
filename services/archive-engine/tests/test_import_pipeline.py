"""TDD tests for persistent storage buckets, repository, and idempotent import pipeline."""

from datetime import date
import hashlib
import json
import sqlite3
import zipfile
from pathlib import Path
import pytest

from storage.buckets import (
    LocalBucketStorage,
    R2StorageBackend,
    create_backup_archive,
    restore_backup_archive,
)
from storage.db import SQLiteArchiveRepository
from importers.pipeline import (
    apply_owner_nov2026_fixes,
    sync_public_assets,
    apply_owner_override,
    preview_import,
    run_import,
)


def _sample_jpeg_bytes(seed: int = 1) -> bytes:
    """Create a valid minimal JPEG with optional fake APP1 Exif header to verify stripping."""
    exif_segment = b"\xff\xe1\x00\x16Exif\x00\x00FAKE_GPS_DEVICE_ID"
    # Minimal 1x1 JPEG bytes via pure markers + scan (using Pillow once installed, or valid minimal)
    try:
        from PIL import Image
        import io

        img = Image.new("RGB", (64, 64), color=(seed * 37 % 255, 100, 180))
        buf = io.BytesIO()
        img.save(buf, format="JPEG", quality=92)
        raw = buf.getvalue()
        return raw[:2] + exif_segment + raw[2:]
    except ImportError:
        return (
            b"\xff\xd8"
            + exif_segment
            + b"\xff\xc0\x00\x0b\x08\x00\x01\x00\x01\x01\x01\x11\x00\xff\xd9"
        )


def _write_test_export_zip(path: Path, posts: list[tuple[str, str, str, bytes]]) -> None:
    """Build a realistic Instagram export ZIP with (media_id, caption, ts_raw, jpg_bytes)."""
    root = "meta-2026-Nov-22/instagram-samefacedaily-2026-11-22-TEST/"
    cards_p1 = []
    with zipfile.ZipFile(path, "w") as zf:
        for media_id, caption, ts_raw, jpg_bytes in posts:
            rel = f"media/posts/202610/{media_id}.jpg"
            zf.writestr(root + rel, jpg_bytes)
            cards_p1.append(
                f'<div class="pam _3-95 _2ph- _a6-g uiBoxWhite noborder">'
                f'<h2 class="_3-95 _2pim _a6-h _a6-i">{caption}</h2>'
                f'<div class="_3-95 _a6-p"><a href="{rel}"><img src="{rel}" /></a>'
                f'<table><tr><td><div class="_a6-q">Device ID</div><div><div class="_a6-q">SECRET-DEVICE</div></div></td></tr></table>'
                f'</div><div class="_3-94 _a6-o">{ts_raw}</div></div>'
            )
        html = f'<html><body><main class="_a706">{"".join(cards_p1)}</main></body></html>'
        zf.writestr(root + "your_instagram_activity/media/posts_1.html", html)


def test_local_bucket_storage_preserves_sha256_and_separates_buckets(tmp_path):
    storage = LocalBucketStorage(tmp_path / "buckets")
    payload = b"immutable-original-bytes"
    expected_sha = hashlib.sha256(payload).hexdigest()

    stored = storage.put_bytes("originals", "raw/123.jpg", payload, content_type="image/jpeg")

    assert stored.sha256 == expected_sha
    assert storage.exists("originals", "raw/123.jpg")
    assert not storage.exists("public-photos", "raw/123.jpg")
    assert storage.get_bytes("originals", "raw/123.jpg") == payload


def test_import_preview_reports_new_duplicates_and_conflicts_without_mutating_db(tmp_path):
    repo = SQLiteArchiveRepository(tmp_path / "archive.db")
    storage = LocalBucketStorage(tmp_path / "buckets")

    zip1 = tmp_path / "export1.zip"
    _write_test_export_zip(
        zip1,
        [
            ("1001", "Day 1, Jan 01.", "Jan 01, 2026 9:00 am", _sample_jpeg_bytes(1)),
            ("1002", "Day 2, Jan 02.", "Jan 02, 2026 9:00 am", _sample_jpeg_bytes(2)),
        ],
    )
    run_import(zip1, repo=repo, storage=storage)

    zip2 = tmp_path / "export2.zip"
    _write_test_export_zip(
        zip2,
        [
            ("1001", "Day 1, Jan 01.", "Jan 01, 2026 9:00 am", _sample_jpeg_bytes(1)),
            ("1002", "Day 2, Jan 02.", "Jan 02, 2026 9:00 am", _sample_jpeg_bytes(2)),
            ("1003", "Day 2, Jan 03.", "Jan 03, 2026 9:00 am", _sample_jpeg_bytes(3)),
        ],
    )

    preview = preview_import(zip2, repo=repo)
    assert preview.existing_count == 2
    assert preview.new_count == 1
    assert preview.duplicate_count == 2
    assert len(preview.conflicting_records) >= 1
    assert len(repo.list_photos()) == 2  # Preview did not write!


def test_reimport_is_idempotent_and_preserves_owner_overrides_and_original_files(tmp_path):
    repo = SQLiteArchiveRepository(tmp_path / "archive.db")
    storage = LocalBucketStorage(tmp_path / "buckets")

    raw_288a = _sample_jpeg_bytes(10)
    raw_288b = _sample_jpeg_bytes(20)
    zip_path = tmp_path / "nov.zip"
    _write_test_export_zip(
        zip_path,
        [
            ("288a", "Day 288, October 15.", "Oct 14, 2026 9:01 pm", raw_288a),
            ("288b", "Day 288, October 25.", "Oct 24, 2026 11:19 pm", raw_288b),
        ],
    )

    res1 = run_import(zip_path, repo=repo, storage=storage)
    assert res1.records_found == 2
    assert res1.records_added == 2
    assert res1.warnings_count > 0

    # Conflict records are NOT auto-published before resolution
    photos_before = {p["instagram_media_id"]: p for p in repo.list_photos()}
    assert photos_before["288a"]["verification_status"] == "conflict"
    assert photos_before["288a"]["publication_status"] == "pending"
    assert photos_before["288b"]["verification_status"] == "conflict"
    assert photos_before["288b"]["publication_status"] == "pending"

    # Original bytes are stored untouched; unpublished photos get no public copies
    assert storage.get_bytes("originals", "288a.jpg") == raw_288a
    assert not storage.exists("public-photos", "display/288a.jpg")
    assert not storage.exists("public-photos", "thumb/288b.jpg")

    # Owner resolves 288b -> Day 298, Oct 25
    apply_owner_override(
        repo=repo,
        instagram_media_id="288b",
        corrected_day_number=298,
        corrected_capture_date=date(2026, 10, 25),
        reason="Owner fixed Day 288 typo to Day 298",
        actor="owner",
    )

    photos_after_fix = {p["instagram_media_id"]: p for p in repo.list_photos()}
    assert photos_after_fix["288b"]["day_number"] == 298
    assert photos_after_fix["288b"]["capture_date"] == "2026-10-25"
    assert photos_after_fix["288b"]["original_caption"] == "Day 288, October 25."
    assert photos_after_fix["288b"]["verification_status"] == "verified"
    assert photos_after_fix["288b"]["publication_status"] == "published"
    assert photos_after_fix["288a"]["verification_status"] == "verified"
    assert photos_after_fix["288a"]["publication_status"] == "published"

    # Once published, EXIF-free public copies are built from the originals
    sync_res = sync_public_assets(repo, storage)
    assert sync_res["public_copies_created"] == 2
    display_bytes = storage.get_bytes("public-photos", "display/288a.jpg")
    assert b"Exif\x00\x00" not in display_bytes

    # Re-importing the exact same ZIP does not duplicate rows or erase the manual fix
    res2 = run_import(zip_path, repo=repo, storage=storage)
    assert res2.records_added == 0
    assert res2.records_skipped == 2
    assert len(repo.list_photos()) == 2

    # Even a newer ZIP with a new checksum containing the same old typo preserves the manual fix!
    zip_newer = tmp_path / "dec.zip"
    _write_test_export_zip(
        zip_newer,
        [
            ("288a", "Day 288, October 15.", "Oct 14, 2026 9:01 pm", raw_288a),
            ("288b", "Day 288, October 25.", "Oct 24, 2026 11:19 pm", raw_288b),
            ("327", "Day 327, November 23.", "Nov 22, 2026 10:00 pm", _sample_jpeg_bytes(30)),
        ],
    )
    res3 = run_import(zip_newer, repo=repo, storage=storage)
    assert res3.records_added == 1
    assert len(repo.list_photos()) == 3
    final_288b = repo.get_photo_by_media_id("288b")
    assert final_288b is not None
    assert final_288b["day_number"] == 298
    assert final_288b["capture_date"] == "2026-10-25"
    assert final_288b["original_caption"] == "Day 288, October 25."
    assert final_288b["verification_status"] == "verified"

    # Public query never leaks private metadata (Device ID)
    public_288b = repo.get_public_photo_by_day(298)
    assert public_288b is not None
    assert "Device ID" not in public_288b["camera_metadata"]
    assert len(repo.list_audit_logs()) >= 1


def test_import_rolls_back_transaction_when_storage_fails(tmp_path):
    repo = SQLiteArchiveRepository(tmp_path / "archive.db")

    class FailingStorage(LocalBucketStorage):
        def put_bytes(self, bucket, key, data, content_type="application/octet-stream"):
            if bucket == "public-photos":
                raise OSError("Simulated R2 outage")
            return super().put_bytes(bucket, key, data, content_type=content_type)

    zip_path = tmp_path / "fail.zip"
    _write_test_export_zip(
        zip_path,
        [("999", "Day 1, Jan 01.", "Jan 01, 2026 9:00 am", _sample_jpeg_bytes(9))],
    )

    with pytest.raises(OSError, match="Simulated R2 outage"):
        run_import(zip_path, repo=repo, storage=FailingStorage(tmp_path / "buckets"))

    assert repo.list_photos() == []
    imports = repo.list_imports()
    assert len(imports) == 1
    assert imports[0]["import_status"] == "failed"


def test_backup_and_restore_roundtrip_and_checksum_verification(tmp_path):
    repo = SQLiteArchiveRepository(tmp_path / "archive.db")
    storage = LocalBucketStorage(tmp_path / "buckets")
    zip_path = tmp_path / "src.zip"
    _write_test_export_zip(
        zip_path,
        [("501", "Day 1, Jan 01.", "Jan 01, 2026 9:00 am", _sample_jpeg_bytes(5))],
    )
    run_import(zip_path, repo=repo, storage=storage)

    backup_zip = tmp_path / "backup.zip"
    summary = create_backup_archive(storage, tmp_path / "archive.db", backup_zip)
    assert summary["db_included"] is True
    assert summary["total_objects"] == 3  # original + display + thumb

    restored_storage = LocalBucketStorage(tmp_path / "restored_buckets")
    restored_db = tmp_path / "restored.db"
    res = restore_backup_archive(backup_zip, restored_storage, restored_db)
    assert res["restored_objects"] == 3
    assert res["db_restored"] is True
    assert restored_storage.get_bytes("originals", "501.jpg") == storage.get_bytes("originals", "501.jpg")
    restored_repo = SQLiteArchiveRepository(restored_db)
    assert len(restored_repo.list_photos()) == 1


def test_r2_storage_backend_contract():
    from botocore.exceptions import ClientError

    store: dict[tuple[str, str], bytes] = {}

    class FakeS3Client:
        def put_object(self, Bucket, Key, Body, ContentType=None, Metadata=None):
            store[(Bucket, Key)] = Body

        def get_object(self, Bucket, Key):
            class _Body:
                def __init__(self, data: bytes) -> None:
                    self._data = data

                def read(self) -> bytes:
                    return self._data

            return {"Body": _Body(store[(Bucket, Key)])}

        def head_object(self, Bucket, Key):
            if (Bucket, Key) not in store:
                raise ClientError({"Error": {"Code": "404", "Message": "Not Found"}}, "HeadObject")
            return {"ContentLength": len(store[(Bucket, Key)])}

        def delete_object(self, Bucket, Key):
            store.pop((Bucket, Key), None)

        def get_paginator(self, op):
            class _Pag:
                def paginate(self, Bucket, Prefix=""):
                    items = [
                        {"Key": k, "Size": len(v)}
                        for (b, k), v in store.items()
                        if b == Bucket and k.startswith(Prefix)
                    ]
                    return [{"Contents": items}]

            return _Pag()

    r2 = R2StorageBackend(
        endpoint_url="https://example.r2.cloudflarestorage.com",
        access_key_id="key",
        secret_access_key="secret",
        client=FakeS3Client(),
    )
    r2.put_bytes("public-photos", "display/1.jpg", b"abc", content_type="image/jpeg")
    assert r2.exists("public-photos", "display/1.jpg")
    assert r2.get_bytes("public-photos", "display/1.jpg") == b"abc"
    assert r2.list_keys("public-photos", "display/") == ["display/1.jpg"]
    assert r2.bucket_usage()["public-photos"] == {"object_count": 1, "total_bytes": 3}


def test_supabase_storage_backend_contract():
    from storage.buckets import SupabaseStorageBackend

    objects: dict[tuple[str, str], bytes] = {}
    buckets_created: list[dict[str, object]] = []

    class MockSupabase(SupabaseStorageBackend):
        def _request(self, method, path_url, data=None, headers=None):
            if method == "GET" and path_url.startswith("/storage/v1/bucket/"):
                name = path_url.rsplit("/", 1)[-1]
                return (200, b"{}") if any(b["id"] == name for b in buckets_created) else (404, b"not found")
            if method == "POST" and path_url == "/storage/v1/bucket":
                buckets_created.append(json.loads(data.decode("utf-8")))
                return 201, b"{}"
            if method == "POST" and path_url.startswith("/storage/v1/object/list/"):
                bkt = path_url.split("/storage/v1/object/list/", 1)[1]
                req = json.loads(data.decode("utf-8"))
                prefix = req.get("prefix", "")
                out = []
                seen_dirs = set()
                for (bk, k), val in objects.items():
                    if bk != bkt:
                        continue
                    rel = k[len(prefix) + 1 :] if prefix and k.startswith(prefix + "/") else (k if not prefix else None)
                    if not rel:
                        continue
                    if "/" in rel:
                        dname = rel.split("/", 1)[0]
                        if dname not in seen_dirs:
                            seen_dirs.add(dname)
                            out.append({"name": dname, "id": None})
                    else:
                        out.append({"name": rel, "id": rel, "metadata": {"size": len(val)}})
                return 200, json.dumps(out).encode("utf-8")
            if method == "POST" and path_url.startswith("/storage/v1/object/"):
                assert headers and headers.get("x-upsert") == "true"
                rest = path_url.split("/storage/v1/object/", 1)[1]
                bkt, key = rest.split("/", 1)
                objects[(bkt, key)] = data or b""
                return 200, b"{}"
            if method == "GET" and path_url.startswith("/storage/v1/object/authenticated/"):
                rest = path_url.split("/storage/v1/object/authenticated/", 1)[1]
                bkt, key = rest.split("/", 1)
                if (bkt, key) in objects:
                    return 200, objects[(bkt, key)]
                return 404, b""
            if method == "HEAD" and path_url.startswith("/storage/v1/object/authenticated/"):
                rest = path_url.split("/storage/v1/object/authenticated/", 1)[1]
                bkt, key = rest.split("/", 1)
                return (200, b"") if (bkt, key) in objects else (404, b"")
            if method == "DELETE" and path_url.startswith("/storage/v1/object/"):
                rest = path_url.split("/storage/v1/object/", 1)[1]
                bkt, key = rest.split("/", 1)
                objects.pop((bkt, key), None)
                return 200, b"{}"
            return 400, b"bad"

    sb = MockSupabase("https://example.supabase.co", "service-role-secret")
    sb.ensure_buckets()
    priv_bucket = [b for b in buckets_created if b["id"] == "originals"][0]
    pub_bucket = [b for b in buckets_created if b["id"] == "public-photos"][0]
    assert priv_bucket["public"] is False
    assert pub_bucket["public"] is True

    sb.put_bytes("public-photos", "display/1.jpg", b"hello", content_type="image/jpeg")
    assert sb.exists("public-photos", "display/1.jpg") is True
    assert sb.get_bytes("public-photos", "display/1.jpg") == b"hello"
    assert sb.list_keys("public-photos") == ["display/1.jpg"]
    assert sb.bucket_usage()["public-photos"] == {"object_count": 1, "total_bytes": 5}
    sb.delete("public-photos", "display/1.jpg")
    assert sb.exists("public-photos", "display/1.jpg") is False


def test_real_november_export_full_import_and_owner_fixes(tmp_path):
    real_zip = Path(__file__).resolve().parents[3] / "meta-2026-Nov-22-21-55-52-20261201T171932Z-1-001.zip"
    if not real_zip.exists():
        pytest.skip("Private November 2026 export ZIP not present")

    repo = SQLiteArchiveRepository(tmp_path / "archive.db")
    storage = LocalBucketStorage(tmp_path / "buckets")

    res = run_import(real_zip, repo=repo, storage=storage)
    assert res.records_found == 326
    assert res.records_added == 326

    # Before owner fixes: 4 conflicts remain pending
    assert len(repo.list_public_photos()) == 322

    # Apply verified owner fixes for Day 276, Day 288, Day 298
    recalc = apply_owner_nov2026_fixes(repo, actor="owner")
    assert recalc["verified_count"] == 326
    assert recalc["conflict_count"] == 0
    assert recalc["needs_review_count"] == 0
    assert recalc["missing_days"] == []
    assert len(repo.list_public_photos()) == 326

    p276 = repo.get_public_photo_by_day(276)
    p288 = repo.get_public_photo_by_day(288)
    p298 = repo.get_public_photo_by_day(298)
    assert p276 is not None and p276["capture_date"] == "2026-10-03"
    assert p276["original_caption"] == "Day 276, September 03."
    assert p288 is not None and p288["capture_date"] == "2026-10-15"
    assert p298 is not None and p298["capture_date"] == "2026-10-25"
    assert p298["original_caption"] == "Day 288, October 25."

    # Idempotent re-import skips cleanly and preserves all 326 verified records
    res_again = run_import(real_zip, repo=repo, storage=storage)
    assert res_again.idempotent_skip is True
    assert len(repo.list_public_photos()) == 326
