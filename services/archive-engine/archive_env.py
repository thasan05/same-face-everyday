"""Environment loading and path resolution shared by the CLI and the worker."""

from __future__ import annotations

import os
from pathlib import Path

ENGINE_ROOT = Path(__file__).resolve().parent
# services/archive-engine -> repository root (holds .env and data/ in a checkout)
REPO_ROOT = ENGINE_ROOT.parents[1] if len(ENGINE_ROOT.parents) > 1 else ENGINE_ROOT


def load_dotenv_if_present(env_file: Path | None = None) -> None:
    """Load KEY=VALUE lines from the repository .env without overriding real env vars."""
    env_file = env_file or REPO_ROOT / ".env"
    if not env_file.is_file():
        return
    for line in env_file.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        v = v.strip()
        if len(v) >= 2 and v[0] == v[-1] and v[0] in ("'", '"'):
            v = v[1:-1]
        os.environ.setdefault(k.strip(), v)


def resolve_repo_path(value: str) -> Path:
    """Relative paths in .env (like ./data) are relative to the repository root, not the cwd."""
    p = Path(value).expanduser()
    return p if p.is_absolute() else (REPO_ROOT / p).resolve()


def default_data_dir() -> Path:
    raw = os.environ.get("ARCHIVE_DATA_DIR", "").strip()
    return resolve_repo_path(raw) if raw else (REPO_ROOT / "data").resolve()


def staging_dir(data_dir: Path) -> Path:
    raw = os.environ.get("ARCHIVE_STAGING_DIR", "").strip()
    return resolve_repo_path(raw) if raw else data_dir / "staging"
