-- SAME.FACE.EVERYDAY — Supabase Storage Buckets & Access Policies (0002)
-- originals remains strictly private; public-photos, processed, films, and contact-sheets are public CDN buckets.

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
create policy sameface_public_buckets_read
  on storage.objects
  for select
  to anon, authenticated
  using (bucket_id in ('public-photos', 'processed', 'films', 'contact-sheets'));
