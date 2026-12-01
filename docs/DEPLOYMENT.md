# Production Deployment Guide

Never deploy production services or commit real secrets without explicit owner confirmation.

## 1. Supabase PostgreSQL

1. Create a Supabase project.
2. Apply `database/migrations/0001_initial_schema.sql` using Supabase SQL Editor or `psql "$DATABASE_URL" -f database/migrations/0001_initial_schema.sql`.
3. Record `DATABASE_URL` (transaction/session connection string), `NEXT_PUBLIC_SUPABASE_URL`, `NEXT_PUBLIC_SUPABASE_ANON_KEY`, and `SUPABASE_SERVICE_ROLE_KEY`.

## 2. Cloudflare R2 Storage

Create five buckets:
- `sameface-originals` (**private**, no public bucket policy)
- `sameface-public-photos` (public custom domain mapped to `R2_PUBLIC_BASE_URL`)
- `sameface-processed` (public or proxied)
- `sameface-films` (public or proxied)
- `sameface-contact-sheets` (public or proxied)

Create an R2 API token with read/write permissions scoped to these buckets and populate `R2_ACCOUNT_ID`, `R2_ENDPOINT_URL`, `R2_ACCESS_KEY_ID`, and `R2_SECRET_ACCESS_KEY`.

## 3. Website Hosting (Vercel)

1. Connect the GitHub repository (`apps/web` as root directory).
2. Configure environment variables:
   - `DATABASE_URL`
   - `R2_PUBLIC_BASE_URL`
   - `ADMIN_PASSPHRASE` (strong owner passphrase)
   - `ADMIN_SESSION_SECRET` (32+ random hex bytes)
3. Deploy with `npm run build` (`next build`).

## 4. Independent Archive Engine (Linux VPS)

1. Provision a Linux VPS (Ubuntu/Debian) with `python3.12`, `ffmpeg`, `rclone`, and Docker or `systemd`.
2. Clone the repository into `/opt/same-face-everyday`, populate `.env`, install `services/archive-engine`, and enable `sameface-collector.timer` + `sameface-worker.service` (or run `docker compose -f infrastructure/docker/docker-compose.yml up -d`).
