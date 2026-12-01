# Local Setup Guide

## Prerequisites

- **Python 3.11+** (tested on Python 3.15)
- **Node.js 22+** (built-in `node:sqlite` used for local mode; tested on Node 26)
- **FFmpeg** (on `PATH` or installed via WinGet / `apt install ffmpeg`)

## 1. Configure Environment

```bash
cp .env.example .env
```

For local operation without external cloud credentials, defaults store state in `./data/archive.db` and `./data/buckets/`.

## 2. Set Up Archive Engine (Python)

```bash
cd services/archive-engine
python -m venv .venv
# Windows: .\.venv\Scripts\activate
# Linux/macOS: source .venv/bin/activate
pip install -e ".[dev]"
pytest -v
```

### Import an Instagram Export Locally

1. Generate a pre-import audit report:
   ```bash
   python -m reports.audit_report /path/to/export.zip
   ```
2. Import transactionally (and optionally apply verified Nov 2026 overrides):
   ```bash
   python cli.py import /path/to/export.zip --apply-nov2026-fixes
   ```
3. Run facial alignment, composites, contact sheets, and MP4 films:
   ```bash
   python cli.py process --size 768 --fps 12
   ```

## 3. Run the Next.js Museum & Admin Console

```bash
cd apps/web
npm install
npm run dev
```

- Public Museum: `http://localhost:3000`
- Admin Console: `http://localhost:3000/admin` (in non-production dev mode, default passphrase is `sameface-admin` unless `ADMIN_PASSPHRASE` is set in `.env`).
