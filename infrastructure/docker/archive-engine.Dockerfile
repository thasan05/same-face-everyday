FROM python:3.12-slim-bookworm

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    ARCHIVE_DATA_DIR=/var/lib/sameface/data

RUN apt-get update && apt-get install -y --no-install-recommends \
    ffmpeg \
    libgl1 \
    libglib2.0-0 \
    rclone \
    ca-certificates \
  && rm -rf /var/lib/apt/lists/*

WORKDIR /app/services/archive-engine

# Dependencies first so code edits do not reinstall them.
COPY services/archive-engine/pyproject.toml ./
COPY services/archive-engine/ ./
# Migrations are needed by `cli.py db-migrate` and `sync-cloud`.
COPY database/ /app/database/

RUN pip install --no-cache-dir --upgrade pip \
  && pip install --no-cache-dir -e .

RUN mkdir -p /var/lib/sameface/data

CMD ["python", "-m", "collectors.worker"]
