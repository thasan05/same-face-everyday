// Builds a small synthetic archive (SQLite + bucket folders) so the API tests check real
// behaviour in CI without the owner's private data/archive.db.
import crypto from "node:crypto";
import fs from "node:fs";
import path from "node:path";
import { DatabaseSync } from "node:sqlite";

export const FIXTURE_DAYS = [
  { day: 1, date: "2026-01-01", mediaId: "fx_day1", caption: "Day 1, January 1." },
  { day: 2, date: "2026-01-02", mediaId: "fx_day2", caption: "Day 2, January 2." },
  { day: 4, date: "2026-01-04", mediaId: "fx_day4", caption: "Day 4, January 4." },
];
export const HIDDEN = { day: 3, date: "2026-01-03", mediaId: "fx_hidden3", caption: "Day 3, January 3." };
export const FILM_BYTES = 4096;

const uuid = () => crypto.randomUUID();
const sha = (b) => crypto.createHash("sha256").update(b).digest("hex");

export function buildFixtureArchive(dataDir, schemaPath) {
  fs.rmSync(dataDir, { recursive: true, force: true });
  fs.mkdirSync(dataDir, { recursive: true });
  const db = new DatabaseSync(path.join(dataDir, "archive.db"));
  db.exec(fs.readFileSync(schemaPath, "utf-8"));
  const now = new Date().toISOString();
  db.prepare(
    `INSERT INTO project_settings (id, project_start_date, timezone, current_edition, polling_interval_seconds, updated_at)
     VALUES (?, '2026-01-01', 'Asia/Dhaka', 2026, 21600, ?)`
  ).run(uuid(), now);

  const writeObj = (bucket, key, bytes) => {
    const full = path.join(dataDir, "buckets", bucket, key);
    fs.mkdirSync(path.dirname(full), { recursive: true });
    fs.writeFileSync(full, bytes);
  };
  const insertAsset = db.prepare(
    `INSERT INTO photo_assets (id, photo_id, asset_kind, bucket, storage_key, mime_type, width, height, byte_size, sha256, is_public, metadata, created_at)
     VALUES (?, ?, ?, ?, ?, ?, 10, 10, ?, ?, ?, ?, ?)`
  );

  const addPhoto = (p, publication) => {
    const id = uuid();
    const raw = Buffer.from(`fake-jpeg-${p.mediaId}`);
    db.prepare(
      `INSERT INTO photos (id, instagram_media_id, day_number, capture_date, caption_date, original_caption,
         parsing_status, parsing_confidence, source_filename, sha256, verification_status, publication_status, created_at, updated_at)
       VALUES (?, ?, ?, ?, ?, ?, 'parsed', 1.0, ?, ?, 'verified', ?, ?, ?)`
    ).run(id, p.mediaId, p.day, p.date, p.date, p.caption, `media/${p.mediaId}.jpg`, sha(raw), publication, now, now);
    db.prepare(
      `INSERT INTO photo_metadata (id, photo_id, camera_metadata, private_metadata, has_binary_exif, created_at, updated_at)
       VALUES (?, ?, '{"Lens": "Front"}', '{"Device ID": "SECRET-DEVICE-ID"}', 0, ?, ?)`
    ).run(uuid(), id, now, now);
    for (const [kind, bucket, key, pub] of [
      ["original", "originals", `${p.mediaId}.jpg`, 0],
      ["display", "public-photos", `display/${p.mediaId}.jpg`, 1],
      ["thumbnail", "public-photos", `thumb/${p.mediaId}.jpg`, 1],
    ]) {
      writeObj(bucket, key, raw);
      insertAsset.run(uuid(), id, kind, bucket, key, "image/jpeg", raw.length, sha(raw), pub, "{}", now);
    }
    return id;
  };

  for (const p of FIXTURE_DAYS) addPhoto(p, "published");
  // A hidden photo whose public copies still exist on disk (as after an old import).
  addPhoto(HIDDEN, "hidden");

  // Day 4 caption is corrected by an owner override.
  db.prepare(
    `INSERT INTO date_overrides (id, instagram_media_id, corrected_day_number, corrected_capture_date, corrected_caption, reason, resolved_by, active, created_at, updated_at)
     VALUES (?, 'fx_day4', 4, '2026-01-04', 'Day 4, January 4 (fixed).', 'fixture', 'owner', 1, ?, ?)`
  ).run(uuid(), now, now);

  const film = Buffer.alloc(FILM_BYTES, 7);
  writeObj("films", "2026-chronological.mp4", film);
  insertAsset.run(uuid(), null, "video", "films", "2026-chronological.mp4", "video/mp4", film.length, sha(film), 1,
    JSON.stringify({ label: "2026 Chronological Portrait Film", period_key: "2026", variant: "chronological" }), now);
  db.close();
}
