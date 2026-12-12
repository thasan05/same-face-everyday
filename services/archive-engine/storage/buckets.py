"""Object storage abstraction for the 5 SAME.FACE.EVERYDAY buckets.

Logical buckets:
- originals (private)
- public-photos (approved public display and thumbnails)
- processed (aligned portraits and composites)
- films (rendered video documentaries)
- contact-sheets (generated monthly and annual grids)
"""

from __future__ import annotations

from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
from typing import Protocol
import zipfile


ALLOWED_BUCKETS = (
    "originals",
    "public-photos",
    "processed",
    "films",
    "contact-sheets",
)


@dataclass(frozen=True)
class StoredObject:
    """Metadata returned after persisting an object to a storage bucket."""

    bucket: str
    key: str
    sha256: str
    byte_size: int
    content_type: str


class StorageBackend(Protocol):
    """Storage interface shared across LocalBucketStorage and R2StorageBackend."""

    def put_bytes(
        self,
        bucket: str,
        key: str,
        data: bytes,
        content_type: str = "application/octet-stream",
    ) -> StoredObject: ...

    def get_bytes(self, bucket: str, key: str) -> bytes: ...

    def exists(self, bucket: str, key: str) -> bool: ...

    def delete(self, bucket: str, key: str) -> None: ...

    def list_keys(self, bucket: str, prefix: str = "") -> list[str]: ...

    def bucket_usage(self) -> dict[str, dict[str, int]]: ...


def _validate_bucket_and_key(bucket: str, key: str) -> str:
    if bucket not in ALLOWED_BUCKETS:
        raise ValueError(f"Unsupported bucket {bucket!r}. Allowed: {ALLOWED_BUCKETS}")
    clean = PurePosixPath(key.lstrip("/")).as_posix()
    if not clean or clean == "." or clean.startswith("..") or "/../" in f"/{clean}/":
        raise ValueError(f"Unsafe storage key: {key!r}")
    return clean


class LocalBucketStorage:
    """Local filesystem bucket store mirroring Cloudflare R2 layout."""

    def __init__(self, root_dir: str | Path) -> None:
        self.root_dir = Path(root_dir).resolve()
        for bucket in ALLOWED_BUCKETS:
            (self.root_dir / bucket).mkdir(parents=True, exist_ok=True)

    def _resolve_path(self, bucket: str, key: str) -> Path:
        clean = _validate_bucket_and_key(bucket, key)
        bucket_root = (self.root_dir / bucket).resolve()
        target = (bucket_root / clean).resolve()
        if not str(target).startswith(str(bucket_root)):
            raise ValueError(f"Path traversal blocked for key: {key!r}")
        return target

    def put_bytes(
        self,
        bucket: str,
        key: str,
        data: bytes,
        content_type: str = "application/octet-stream",
    ) -> StoredObject:
        clean_key = _validate_bucket_and_key(bucket, key)
        target = self._resolve_path(bucket, clean_key)
        target.parent.mkdir(parents=True, exist_ok=True)
        tmp = target.with_suffix(target.suffix + ".tmp")
        tmp.write_bytes(data)
        os.replace(tmp, target)
        digest = hashlib.sha256(data).hexdigest()
        return StoredObject(
            bucket=bucket,
            key=clean_key,
            sha256=digest,
            byte_size=len(data),
            content_type=content_type,
        )

    def get_bytes(self, bucket: str, key: str) -> bytes:
        target = self._resolve_path(bucket, key)
        return target.read_bytes()

    def exists(self, bucket: str, key: str) -> bool:
        target = self._resolve_path(bucket, key)
        return target.is_file()

    def delete(self, bucket: str, key: str) -> None:
        target = self._resolve_path(bucket, key)
        if target.exists():
            target.unlink()

    def list_keys(self, bucket: str, prefix: str = "") -> list[str]:
        if bucket not in ALLOWED_BUCKETS:
            raise ValueError(f"Unsupported bucket {bucket!r}")
        bucket_root = self.root_dir / bucket
        keys: list[str] = []
        for file_path in bucket_root.rglob("*"):
            if file_path.is_file() and not file_path.name.endswith(".tmp"):
                rel = file_path.relative_to(bucket_root).as_posix()
                if not prefix or rel.startswith(prefix):
                    keys.append(rel)
        return sorted(keys)

    def bucket_usage(self) -> dict[str, dict[str, int]]:
        usage: dict[str, dict[str, int]] = {}
        for bucket in ALLOWED_BUCKETS:
            bucket_root = self.root_dir / bucket
            count = 0
            total_bytes = 0
            for file_path in bucket_root.rglob("*"):
                if file_path.is_file() and not file_path.name.endswith(".tmp"):
                    count += 1
                    total_bytes += file_path.stat().st_size
            usage[bucket] = {"object_count": count, "total_bytes": total_bytes}
        return usage


class R2StorageBackend:
    """Cloudflare R2 S3-compatible object storage backend via boto3."""

    def __init__(
        self,
        endpoint_url: str,
        access_key_id: str,
        secret_access_key: str,
        bucket_map: dict[str, str] | None = None,
        client: object | None = None,
    ) -> None:
        if client is None:
            import boto3

            self._client = boto3.client(
                "s3",
                endpoint_url=endpoint_url,
                aws_access_key_id=access_key_id,
                aws_secret_access_key=secret_access_key,
                region_name="auto",
            )
        else:
            self._client = client

        self._bucket_map = bucket_map or {b: f"sameface-{b}" for b in ALLOWED_BUCKETS}

    def _physical_bucket(self, logical_bucket: str) -> str:
        if logical_bucket not in ALLOWED_BUCKETS:
            raise ValueError(f"Unsupported bucket {logical_bucket!r}")
        return self._bucket_map[logical_bucket]

    def put_bytes(
        self,
        bucket: str,
        key: str,
        data: bytes,
        content_type: str = "application/octet-stream",
    ) -> StoredObject:
        clean_key = _validate_bucket_and_key(bucket, key)
        phys = self._physical_bucket(bucket)
        digest = hashlib.sha256(data).hexdigest()
        self._client.put_object(  # type: ignore[attr-defined]
            Bucket=phys,
            Key=clean_key,
            Body=data,
            ContentType=content_type,
            Metadata={"sha256": digest},
        )
        return StoredObject(
            bucket=bucket,
            key=clean_key,
            sha256=digest,
            byte_size=len(data),
            content_type=content_type,
        )

    def get_bytes(self, bucket: str, key: str) -> bytes:
        clean_key = _validate_bucket_and_key(bucket, key)
        resp = self._client.get_object(Bucket=self._physical_bucket(bucket), Key=clean_key)  # type: ignore[attr-defined]
        return resp["Body"].read()

    def exists(self, bucket: str, key: str) -> bool:
        from botocore.exceptions import ClientError

        clean_key = _validate_bucket_and_key(bucket, key)
        try:
            self._client.head_object(Bucket=self._physical_bucket(bucket), Key=clean_key)  # type: ignore[attr-defined]
            return True
        except ClientError:
            return False

    def delete(self, bucket: str, key: str) -> None:
        clean_key = _validate_bucket_and_key(bucket, key)
        self._client.delete_object(Bucket=self._physical_bucket(bucket), Key=clean_key)  # type: ignore[attr-defined]

    def list_keys(self, bucket: str, prefix: str = "") -> list[str]:
        phys = self._physical_bucket(bucket)
        paginator = self._client.get_paginator("list_objects_v2")  # type: ignore[attr-defined]
        keys: list[str] = []
        for page in paginator.paginate(Bucket=phys, Prefix=prefix):
            for obj in page.get("Contents", []):
                keys.append(obj["Key"])
        return sorted(keys)

    def bucket_usage(self) -> dict[str, dict[str, int]]:
        usage: dict[str, dict[str, int]] = {}
        for bucket in ALLOWED_BUCKETS:
            phys = self._physical_bucket(bucket)
            paginator = self._client.get_paginator("list_objects_v2")  # type: ignore[attr-defined]
            count = 0
            total = 0
            for page in paginator.paginate(Bucket=phys):
                for obj in page.get("Contents", []):
                    count += 1
                    total += int(obj.get("Size", 0))
            usage[bucket] = {"object_count": count, "total_bytes": total}
        return usage


class SupabaseStorageBackend:
    """Supabase Storage REST backend implementing the 5-bucket public/private contract."""

    def __init__(
        self,
        supabase_url: str,
        service_role_key: str,
        bucket_map: dict[str, str] | None = None,
    ) -> None:
        self.base_url = supabase_url.rstrip("/")
        self.service_role_key = service_role_key
        self._bucket_map = bucket_map or {b: b for b in ALLOWED_BUCKETS}

    def _physical_bucket(self, logical_bucket: str) -> str:
        if logical_bucket not in ALLOWED_BUCKETS:
            raise ValueError(f"Unsupported bucket {logical_bucket!r}")
        return self._bucket_map[logical_bucket]

    def _request(
        self,
        method: str,
        path_url: str,
        data: bytes | None = None,
        headers: dict[str, str] | None = None,
    ) -> tuple[int, bytes]:
        import urllib.error
        import urllib.request

        req_headers = {
            "Authorization": f"Bearer {self.service_role_key}",
            "apikey": self.service_role_key,
        }
        if headers:
            req_headers.update(headers)
        req = urllib.request.Request(f"{self.base_url}{path_url}", data=data, headers=req_headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=60) as resp:
                return int(resp.status), resp.read()
        except urllib.error.HTTPError as exc:
            return int(exc.code), exc.read()

    def ensure_buckets(self) -> None:
        """Create the 5 logical buckets on Supabase Storage if not yet provisioned."""
        for logical in ALLOWED_BUCKETS:
            phys = self._physical_bucket(logical)
            status, _ = self._request("GET", f"/storage/v1/bucket/{phys}")
            if status == 200:
                continue
            payload = json.dumps(
                {
                    "id": phys,
                    "name": phys,
                    "public": logical != "originals",
                    "file_size_limit": 52428800,
                }
            ).encode("utf-8")
            create_status, err_body = self._request(
                "POST",
                "/storage/v1/bucket",
                data=payload,
                headers={"Content-Type": "application/json"},
            )
            if create_status not in (200, 201, 409):
                raise RuntimeError(f"Failed creating Supabase bucket {phys}: {create_status} {err_body.decode('utf-8', 'ignore')}")

    def put_bytes(
        self,
        bucket: str,
        key: str,
        data: bytes,
        content_type: str = "application/octet-stream",
    ) -> StoredObject:
        clean_key = _validate_bucket_and_key(bucket, key)
        phys = self._physical_bucket(bucket)
        digest = hashlib.sha256(data).hexdigest()
        status, body = self._request(
            "POST",
            f"/storage/v1/object/{phys}/{clean_key}",
            data=data,
            headers={"Content-Type": content_type, "x-upsert": "true"},
        )
        if status not in (200, 201):
            raise RuntimeError(f"Supabase upload failed for {bucket}/{clean_key}: {status} {body.decode('utf-8', 'ignore')}")
        return StoredObject(
            bucket=bucket,
            key=clean_key,
            sha256=digest,
            byte_size=len(data),
            content_type=content_type,
        )

    def get_bytes(self, bucket: str, key: str) -> bytes:
        clean_key = _validate_bucket_and_key(bucket, key)
        phys = self._physical_bucket(bucket)
        status, body = self._request("GET", f"/storage/v1/object/authenticated/{phys}/{clean_key}")
        if status != 200:
            raise FileNotFoundError(f"Supabase object not found: {bucket}/{clean_key} ({status})")
        return body

    def exists(self, bucket: str, key: str) -> bool:
        clean_key = _validate_bucket_and_key(bucket, key)
        phys = self._physical_bucket(bucket)
        status, _ = self._request("HEAD", f"/storage/v1/object/authenticated/{phys}/{clean_key}")
        return status == 200

    def delete(self, bucket: str, key: str) -> None:
        clean_key = _validate_bucket_and_key(bucket, key)
        phys = self._physical_bucket(bucket)
        self._request("DELETE", f"/storage/v1/object/{phys}/{clean_key}")

    def list_keys(self, bucket: str, prefix: str = "") -> list[str]:
        phys = self._physical_bucket(bucket)
        out: list[str] = []

        def _walk(cur_prefix: str) -> None:
            offset = 0
            while True:
                body = json.dumps({"prefix": cur_prefix, "limit": 1000, "offset": offset}).encode("utf-8")
                status, resp = self._request(
                    "POST",
                    f"/storage/v1/object/list/{phys}",
                    data=body,
                    headers={"Content-Type": "application/json"},
                )
                if status != 200:
                    break
                items = json.loads(resp.decode("utf-8"))
                if not items:
                    break
                for item in items:
                    name = item.get("name", "")
                    if not name:
                        continue
                    rel = f"{cur_prefix}/{name}" if cur_prefix else name
                    if item.get("id") is None:
                        _walk(rel)
                    else:
                        out.append(rel)
                if len(items) < 1000:
                    break
                offset += 1000

        _walk(prefix.strip("/"))
        return sorted(out)

    def bucket_usage(self) -> dict[str, dict[str, int]]:
        usage: dict[str, dict[str, int]] = {}
        for bucket in ALLOWED_BUCKETS:
            phys = self._physical_bucket(bucket)
            count = 0
            total = 0

            def _walk(cur_prefix: str) -> tuple[int, int]:
                c = 0
                t = 0
                offset = 0
                while True:
                    body = json.dumps({"prefix": cur_prefix, "limit": 1000, "offset": offset}).encode("utf-8")
                    status, resp = self._request(
                        "POST",
                        f"/storage/v1/object/list/{phys}",
                        data=body,
                        headers={"Content-Type": "application/json"},
                    )
                    if status != 200:
                        break
                    items = json.loads(resp.decode("utf-8"))
                    if not items:
                        break
                    for item in items:
                        name = item.get("name", "")
                        if item.get("id") is None and name:
                            sub_c, sub_t = _walk(f"{cur_prefix}/{name}" if cur_prefix else name)
                            c += sub_c
                            t += sub_t
                        elif item.get("id") is not None:
                            c += 1
                            meta = item.get("metadata") or {}
                            t += int(meta.get("size", 0) or 0)
                    if len(items) < 1000:
                        break
                    offset += 1000
                return c, t

            count, total = _walk("")
            usage[bucket] = {"object_count": count, "total_bytes": total}
        return usage


def _placeholder(value: str) -> bool:
    return not value or "YOUR_" in value or "CHANGE_ME" in value


def build_cloud_storage_from_env() -> StorageBackend | None:
    """R2 when configured, else Supabase Storage when configured, else None."""
    r2_ep = os.environ.get("R2_ENDPOINT_URL", "")
    r2_key = os.environ.get("R2_ACCESS_KEY_ID", "")
    if not _placeholder(r2_ep) and not _placeholder(r2_key):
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
    if not _placeholder(sb_url) and not _placeholder(sb_key):
        return SupabaseStorageBackend(supabase_url=sb_url, service_role_key=sb_key)
    return None


def build_storage(data_dir: str | Path, backend: str | None = None) -> StorageBackend:
    """Pick object storage that matches the database backend.

    `local` always uses the folders under data/buckets, even when cloud keys are present
    in .env, so a local SQLite archive never points at objects it cannot serve.
    `cloud` requires R2 or Supabase Storage credentials.
    """
    from storage.db import archive_backend

    backend = backend or archive_backend()
    if backend == "cloud":
        cloud = build_cloud_storage_from_env()
        if cloud is None:
            raise RuntimeError(
                "ARCHIVE_BACKEND=cloud needs R2_* or NEXT_PUBLIC_SUPABASE_URL + SUPABASE_SERVICE_ROLE_KEY"
            )
        return cloud
    return LocalBucketStorage(Path(data_dir) / "buckets")


def create_backup_archive(
    storage: StorageBackend,
    db_path: Path | None,
    backup_zip_path: str | Path,
    buckets: tuple[str, ...] = ("originals", "public-photos", "processed", "films", "contact-sheets"),
    db_tables: dict[str, list[dict[str, object]]] | None = None,
) -> dict[str, object]:
    """Create a verifiable ZIP backup of bucket objects and database snapshot."""
    target = Path(backup_zip_path)
    target.parent.mkdir(parents=True, exist_ok=True)
    manifest: dict[str, object] = {"buckets": {}, "db_included": False}
    bucket_manifest: dict[str, dict[str, str]] = {}

    tmp_zip = target.with_suffix(".zip.tmp")
    with zipfile.ZipFile(tmp_zip, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        if db_path and db_path.is_file():
            import sqlite3

            snap_path = target.with_suffix(".db.snap")
            src_conn = sqlite3.connect(db_path)
            dst_conn = sqlite3.connect(snap_path)
            try:
                src_conn.backup(dst_conn)
            finally:
                dst_conn.close()
                src_conn.close()
            try:
                db_bytes = snap_path.read_bytes()
            finally:
                if snap_path.exists():
                    snap_path.unlink()
            zf.writestr("database/archive.db", db_bytes)
            manifest["db_included"] = True
            manifest["db_sha256"] = hashlib.sha256(db_bytes).hexdigest()
        elif db_tables is not None:
            # Cloud backend: a JSON export of every archive table.
            tables_bytes = json.dumps(db_tables, indent=1, default=str).encode("utf-8")
            zf.writestr("database/tables.json", tables_bytes)
            manifest["db_tables_included"] = True
            manifest["db_tables_sha256"] = hashlib.sha256(tables_bytes).hexdigest()

        for bucket in buckets:
            bucket_manifest[bucket] = {}
            for key in storage.list_keys(bucket):
                data = storage.get_bytes(bucket, key)
                sha = hashlib.sha256(data).hexdigest()
                zf.writestr(f"buckets/{bucket}/{key}", data)
                bucket_manifest[bucket][key] = sha

        manifest["buckets"] = bucket_manifest
        zf.writestr("manifest.json", json.dumps(manifest, indent=2))

    os.replace(tmp_zip, target)
    return {
        "backup_path": str(target),
        "backup_sha256": hashlib.sha256(target.read_bytes()).hexdigest(),
        "db_included": manifest["db_included"],
        "total_objects": sum(len(v) for v in bucket_manifest.values()),
    }


def restore_backup_archive(
    backup_zip_path: str | Path,
    storage: StorageBackend,
    db_restore_path: Path | None = None,
) -> dict[str, object]:
    """Verify SHA-256 checksums inside a backup archive and restore buckets + DB."""
    src = Path(backup_zip_path)
    restored_objects = 0
    with zipfile.ZipFile(src, "r") as zf:
        manifest = json.loads(zf.read("manifest.json").decode("utf-8"))
        if db_restore_path is not None and manifest.get("db_included"):
            db_bytes = zf.read("database/archive.db")
            actual_db_sha = hashlib.sha256(db_bytes).hexdigest()
            if actual_db_sha != manifest.get("db_sha256"):
                raise ValueError("Database backup checksum mismatch!")
            db_restore_path.parent.mkdir(parents=True, exist_ok=True)
            db_restore_path.write_bytes(db_bytes)

        for bucket, entries in manifest.get("buckets", {}).items():
            for key, expected_sha in entries.items():
                data = zf.read(f"buckets/{bucket}/{key}")
                actual_sha = hashlib.sha256(data).hexdigest()
                if actual_sha != expected_sha:
                    raise ValueError(f"Backup object checksum mismatch for {bucket}/{key}")
                storage.put_bytes(bucket, key, data)
                restored_objects += 1

    return {"restored_objects": restored_objects, "db_restored": bool(db_restore_path and manifest.get("db_included"))}
