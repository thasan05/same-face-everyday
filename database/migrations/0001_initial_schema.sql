-- SAME.FACE.EVERYDAY — Initial PostgreSQL / Supabase Migration (0001)
-- Follows Supabase PostgreSQL best practices:
--   * UUID primary keys + timestamptz timestamps
--   * Indexed foreign keys and partial indexes for public chronology reads
--   * Strict RLS isolating private metadata, originals, and admin/settings tables
--   * Non-unique day_number and capture_date on photos until conflicts resolve

create extension if not exists pgcrypto;

-- 1. Imports: tracks every processed Instagram ZIP / folder export
create table if not exists public.imports (
  id uuid primary key default gen_random_uuid(),
  source_name text not null,
  source_type text not null check (source_type in ('zip', 'directory', 'manual')),
  source_drive_id text,
  source_checksum text not null,
  import_status text not null check (
    import_status in ('pending', 'previewing', 'running', 'completed', 'completed_with_warnings', 'failed')
  ),
  started_at timestamptz not null default now(),
  completed_at timestamptz,
  records_found integer not null default 0,
  records_added integer not null default 0,
  records_skipped integer not null default 0,
  warnings_count integer not null default 0,
  audit_summary jsonb not null default '{}'::jsonb,
  error_details text,
  created_at timestamptz not null default now()
);

create unique index if not exists imports_source_checksum_uniq_idx
  on public.imports (source_checksum)
  where import_status in ('completed', 'completed_with_warnings');

create index if not exists imports_source_drive_id_idx
  on public.imports (source_drive_id)
  where source_drive_id is not null;

-- 2. Photos: chronological archive records (never forces premature uniqueness on day_number/capture_date)
create table if not exists public.photos (
  id uuid primary key default gen_random_uuid(),
  instagram_media_id text not null unique,
  day_number integer check (day_number is null or day_number >= 1),
  capture_date date,
  caption_date date,
  published_at timestamptz,
  published_at_raw text,
  timestamp_provenance text not null default 'instagram_html_export_unlabeled_tz',
  original_caption text not null default '',
  parsed_extra_text text,
  detected_caption_format text,
  parsing_status text not null default 'unrecognized',
  parsing_confidence double precision not null default 0.0,
  parser_version text not null default '1.0.0',
  source_export_id uuid references public.imports(id) on delete set null,
  source_filename text not null,
  sha256 text not null,
  perceptual_hash text,
  verification_status text not null default 'needs_review' check (
    verification_status in ('verified', 'conflict', 'needs_review')
  ),
  publication_status text not null default 'pending' check (
    publication_status in ('pending', 'published', 'hidden', 'archived')
  ),
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);

create index if not exists photos_source_export_id_idx on public.photos (source_export_id);
create index if not exists photos_day_number_idx on public.photos (day_number);
create index if not exists photos_capture_date_idx on public.photos (capture_date);
create index if not exists photos_sha256_idx on public.photos (sha256);

create index if not exists photos_public_chronology_idx
  on public.photos (day_number asc, capture_date asc)
  where publication_status = 'published' and verification_status = 'verified';

-- 3. Photo Assets: original files, public display variants, thumbnails, aligned portraits, composites
create table if not exists public.photo_assets (
  id uuid primary key default gen_random_uuid(),
  photo_id uuid references public.photos(id) on delete cascade,
  asset_kind text not null check (
    asset_kind in (
      'original',
      'display',
      'thumbnail',
      'aligned',
      'rolling_average',
      'monthly_composite',
      'annual_composite',
      'contact_sheet',
      'video'
    )
  ),
  bucket text not null check (
    bucket in ('originals', 'public-photos', 'processed', 'films', 'contact-sheets')
  ),
  storage_key text not null,
  mime_type text not null,
  width integer,
  height integer,
  byte_size bigint not null default 0,
  sha256 text not null,
  is_public boolean not null default false,
  metadata jsonb not null default '{}'::jsonb,
  created_at timestamptz not null default now(),
  unique (bucket, storage_key)
);

create index if not exists photo_assets_photo_id_idx on public.photo_assets (photo_id);
create index if not exists photo_assets_public_kind_idx
  on public.photo_assets (photo_id, asset_kind)
  where is_public = true;

-- 4. Photo Metadata: public camera metadata vs private EXIF/Device/GPS data
create table if not exists public.photo_metadata (
  id uuid primary key default gen_random_uuid(),
  photo_id uuid not null unique references public.photos(id) on delete cascade,
  camera_metadata jsonb not null default '{}'::jsonb,
  private_metadata jsonb not null default '{}'::jsonb,
  creation_time_raw text,
  update_time_raw text,
  publish_mode text,
  has_binary_exif boolean not null default false,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);

-- 5. Date Overrides: non-destructive administrative corrections that survive re-imports
create table if not exists public.date_overrides (
  id uuid primary key default gen_random_uuid(),
  photo_id uuid references public.photos(id) on delete cascade,
  instagram_media_id text not null unique,
  original_day_number integer,
  original_capture_date date,
  corrected_day_number integer check (corrected_day_number is null or corrected_day_number >= 1),
  corrected_capture_date date,
  corrected_caption text,
  reason text not null default '',
  resolved_by text not null default 'owner',
  active boolean not null default true,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);

create index if not exists date_overrides_photo_id_idx on public.date_overrides (photo_id);

-- 6. Chronology Warnings: duplicates, missing days, date mismatches, parse failures
create table if not exists public.chronology_warnings (
  id uuid primary key default gen_random_uuid(),
  import_id uuid references public.imports(id) on delete cascade,
  photo_id uuid references public.photos(id) on delete cascade,
  warning_type text not null,
  severity text not null check (severity in ('info', 'warning', 'error')),
  message text not null,
  day_number integer,
  caption_date date,
  expected_date date,
  suggested_day_number integer,
  resolved boolean not null default false,
  resolved_at timestamptz,
  resolved_by text,
  created_at timestamptz not null default now()
);

create index if not exists chronology_warnings_import_id_idx on public.chronology_warnings (import_id);
create index if not exists chronology_warnings_photo_id_idx on public.chronology_warnings (photo_id);
create index if not exists chronology_warnings_unresolved_idx
  on public.chronology_warnings (created_at desc)
  where resolved = false;

-- 7. Processing Jobs: persistent background queue using SKIP LOCKED
create table if not exists public.processing_jobs (
  id uuid primary key default gen_random_uuid(),
  job_type text not null,
  status text not null default 'pending' check (
    status in ('pending', 'processing', 'completed', 'failed', 'cancelled')
  ),
  payload jsonb not null default '{}'::jsonb,
  attempts integer not null default 0,
  max_attempts integer not null default 3,
  last_error text,
  locked_by text,
  locked_at timestamptz,
  started_at timestamptz,
  completed_at timestamptz,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);

create index if not exists processing_jobs_pending_idx
  on public.processing_jobs (created_at asc)
  where status = 'pending';

-- 8. Project Settings: singleton configuration row (private to service_role/admin)
create table if not exists public.project_settings (
  id uuid primary key default gen_random_uuid(),
  project_start_date date not null default '2026-01-01',
  timezone text not null default 'Asia/Dhaka',
  current_edition integer not null default 2026,
  polling_interval_seconds integer not null default 21600,
  gdrive_folder_id text,
  storage_config jsonb not null default '{}'::jsonb,
  publication_defaults jsonb not null default '{"auto_publish_verified": true}'::jsonb,
  notification_config jsonb not null default '{}'::jsonb,
  updated_at timestamptz not null default now()
);

-- 9. Audit Logs: immutable trail of administrative edits and approvals
create table if not exists public.audit_logs (
  id uuid primary key default gen_random_uuid(),
  actor text not null,
  action text not null,
  entity_type text not null,
  entity_id text not null,
  before_state jsonb,
  after_state jsonb,
  metadata jsonb not null default '{}'::jsonb,
  created_at timestamptz not null default now()
);

create index if not exists audit_logs_entity_idx on public.audit_logs (entity_type, entity_id, created_at desc);

-- Automatically update updated_at timestamps (fixed search_path per Supabase advisors)
create or replace function public.set_updated_at()
returns trigger
language plpgsql
set search_path = ''
as $$
begin
  new.updated_at = now();
  return new;
end;
$$;

drop trigger if exists photos_set_updated_at on public.photos;
create trigger photos_set_updated_at
  before update on public.photos
  for each row execute function public.set_updated_at();

drop trigger if exists photo_metadata_set_updated_at on public.photo_metadata;
create trigger photo_metadata_set_updated_at
  before update on public.photo_metadata
  for each row execute function public.set_updated_at();

drop trigger if exists date_overrides_set_updated_at on public.date_overrides;
create trigger date_overrides_set_updated_at
  before update on public.date_overrides
  for each row execute function public.set_updated_at();

drop trigger if exists processing_jobs_set_updated_at on public.processing_jobs;
create trigger processing_jobs_set_updated_at
  before update on public.processing_jobs
  for each row execute function public.set_updated_at();

-- Row-Level Security (RLS)
alter table public.imports enable row level security;
alter table public.photos enable row level security;
alter table public.photo_assets enable row level security;
alter table public.photo_metadata enable row level security;
alter table public.date_overrides enable row level security;
alter table public.chronology_warnings enable row level security;
alter table public.processing_jobs enable row level security;
alter table public.project_settings enable row level security;
alter table public.audit_logs enable row level security;

-- Public read access ONLY for published, verified photos and strictly public assets
drop policy if exists photos_public_read on public.photos;
create policy photos_public_read
  on public.photos
  for select
  to anon, authenticated
  using (publication_status = 'published' and verification_status = 'verified');

drop policy if exists photo_assets_public_read on public.photo_assets;
create policy photo_assets_public_read
  on public.photo_assets
  for select
  to anon, authenticated
  using (
    is_public = true
    and bucket in ('public-photos', 'processed', 'films', 'contact-sheets')
    and (
      photo_id is null
      or exists (
        select 1 from public.photos p
        where p.id = photo_assets.photo_id
          and p.publication_status = 'published'
          and p.verification_status = 'verified'
      )
    )
  );

-- Safe public view using caller invoker rights (per Supabase security best practices)
create or replace view public.public_archive_photos
with (security_invoker = true) as
select
  p.id,
  p.instagram_media_id,
  p.day_number,
  p.capture_date,
  coalesce(nullif(do.corrected_caption, ''), p.original_caption) as display_caption,
  p.original_caption,
  p.parsed_extra_text,
  p.verification_status,
  p.publication_status,
  coalesce(pm.camera_metadata, '{}'::jsonb) as camera_metadata
from public.photos p
left join public.photo_metadata pm on pm.photo_id = p.id
left join public.date_overrides do on do.instagram_media_id = p.instagram_media_id and do.active = true
where p.publication_status = 'published'
  and p.verification_status = 'verified';

revoke all on public.public_archive_photos from anon, authenticated;
