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

COPY services/archive-engine/pyproject.toml ./
COPY services/archive-engine/ ./

RUN pip install --no-cache-dir --upgrade pip \
  && pip install --no-cache-dir -e .

RUN mkdir -p /var/lib/sameface/data

CMD ["python", "-m", "collectors.worker"]
