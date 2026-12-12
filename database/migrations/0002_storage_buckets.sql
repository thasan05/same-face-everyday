-- SAME.FACE.EVERYDAY — Supabase Storage Buckets & Access Policies (0002)
-- originals remains strictly private; public-photos, processed, films, and contact-sheets are
-- public CDN buckets.
--
-- Public buckets serve files by URL without any storage.objects policy. An earlier version of
-- this migration also granted anon SELECT on storage.objects, which let anyone LIST every key
-- (including copies of photos that were later hidden). That policy is dropped here and not
-- recreated. Skipped entirely on plain PostgreSQL (no storage schema), e.g. in CI.

do $$
begin
  if to_regclass('storage.buckets') is null then
    raise notice 'storage schema not found; skipping bucket setup';
    return;
  end if;

  insert into storage.buckets (id, name, public, file_size_limit)
  values
    ('originals', 'originals', false, 52428800),
    ('public-photos', 'public-photos', true, 52428800),
    ('processed', 'processed', true, 52428800),
    ('films', 'films', true, 52428800),
    ('contact-sheets', 'contact-sheets', true, 52428800)
  on conflict (id) do update
  set
    public = excluded.public,
    file_size_limit = excluded.file_size_limit;

  drop policy if exists sameface_public_buckets_read on storage.objects;
end
$$;
