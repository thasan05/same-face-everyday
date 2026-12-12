import fs from "node:fs";
import path from "node:path";
import crypto from "node:crypto";
import { getPgPool } from "@/lib/pg-pool";
import { makePublicVariants } from "@/lib/image-sanitize";
import { isServerlessRuntime } from "@/lib/runtime";
import type {
  ArchivePhotoPublic,
  ArchiveStatsSummary,
  ChronologyWarningRecord,
  CompositeArtifact,
  ImportRecord,
} from "@sameface/shared-types";

export interface PublicDayDetail {
  photo: ArchivePhotoPublic;
  previousDay: number | null;
  nextDay: number | null;
}

export interface AdminPhotoRecord {
  id: string;
  instagramMediaId: string;
  dayNumber: number | null;
  captureDate: string | null;
  captionDate: string | null;
  publishedAtRaw: string | null;
  originalCaption: string;
  correctedCaption: string | null;
  parsedExtraText: string | null;
  parsingStatus: string;
  verificationStatus: "verified" | "conflict" | "needs_review";
  publicationStatus: "pending" | "published" | "hidden" | "archived";
  sourceFilename: string;
  sha256: string;
  displayUrl: string;
  thumbnailUrl: string;
  alignedUrl: string | null;
  overrideReason: string | null;
}

export interface AdminOverviewPayload {
  stats: ArchiveStatsSummary;
  storageUsage: Record<string, { objectCount: number; totalBytes: number }>;
  imports: ImportRecord[];
  warnings: ChronologyWarningRecord[];
  jobs: Array<{
    id: string;
    jobType: string;
    status: string;
    attempts: number;
    lastError: string | null;
    createdAt: string;
    completedAt: string | null;
  }>;
  settings: {
    projectStartDate: string;
    timezone: string;
    currentEdition: number;
    pollingIntervalSeconds: number;
    gdriveFolderId: string | null;
    autoPublishVerified: boolean;
    notificationChannel: string;
    telegramChatId: string;
    alertEmailTo: string;
  };
  backupStatus: {
    latestFileName: string | null;
    latestSizeBytes: number;
    latestCreatedAt: string | null;
    backupCount: number;
  };
  auditLogs: Array<{
    id: string;
    actor: string;
    action: string;
    entityType: string;
    entityId: string;
    createdAt: string;
  }>;
  photos: AdminPhotoRecord[];
  capabilities: {
    /** True on Vercel: imports and engine jobs are queued for the archive engine on your computer. */
    serverless: boolean;
    /** "cloud" when DATABASE_URL is set (Postgres is the source of truth), else "local". */
    backend: "cloud" | "local";
  };
}

function overviewCapabilities(): AdminOverviewPayload["capabilities"] {
  return { serverless: isServerlessRuntime(), backend: process.env.DATABASE_URL ? "cloud" : "local" };
}

/** Admin-only preview of a photo's private original (used when no public copy exists). */
export function adminOriginalUrl(mediaId: string): string {
  return `/api/admin/original/${encodeURIComponent(mediaId)}`;
}

const PUBLIC_PHOTO_KINDS = ["display", "thumbnail", "aligned"] as const;

export function resolveDataDir(): string {
  if (process.env.ARCHIVE_DATA_DIR) {
    return path.resolve(process.env.ARCHIVE_DATA_DIR);
  }
  const cwd = process.cwd();
  const direct = path.join(cwd, "data");
  if (fs.existsSync(direct)) return direct;
  const upTwo = path.resolve(cwd, "..", "..", "data");
  return upTwo;
}

export function buildMediaUrl(bucket: string, storageKey: string): string {
  const cleanKey = storageKey.replace(/^\/+/, "");
  if (bucket === "originals") {
    return `/api/media/${bucket}/${cleanKey}`;
  }
  const bucketEnvMap: Record<string, string | undefined> = {
    "public-photos": process.env.R2_PUBLIC_BASE_URL,
    processed: process.env.R2_PROCESSED_BASE_URL,
    films: process.env.R2_FILMS_BASE_URL,
    "contact-sheets": process.env.R2_CONTACT_SHEETS_BASE_URL,
  };
  const customBase = bucketEnvMap[bucket]?.replace(/\/+$/, "");
  if (customBase) {
    return `${customBase}/${cleanKey}`;
  }
  const supabaseUrl = process.env.NEXT_PUBLIC_SUPABASE_URL?.replace(/\/+$/, "");
  if (supabaseUrl) {
    return `${supabaseUrl}/storage/v1/object/public/${bucket}/${cleanKey}`;
  }
  return `/api/media/${bucket}/${cleanKey}`;
}

function getSqliteDb() {
  // Node 22.5+ / Node 26 built-in sqlite
  // eslint-disable-next-line @typescript-eslint/no-require-imports
  const { DatabaseSync } = require("node:sqlite") as typeof import("node:sqlite");
  const dataDir = resolveDataDir();
  const dbPath = path.join(dataDir, "archive.db");
  if (!fs.existsSync(dbPath)) {
    return null;
  }
  const db = new DatabaseSync(dbPath);
  db.exec("PRAGMA foreign_keys = ON;");
  return db;
}

function mapAssetUrls(
  assets: Array<{ asset_kind: string; bucket: string; storage_key: string; width: number | null; height: number | null }>
) {
  const disp = assets.find((a) => a.asset_kind === "display");
  const thumb = assets.find((a) => a.asset_kind === "thumbnail");
  const aligned = assets.find((a) => a.asset_kind === "aligned");
  return {
    displayUrl: disp ? buildMediaUrl(disp.bucket, disp.storage_key) : "",
    thumbnailUrl: thumb
      ? buildMediaUrl(thumb.bucket, thumb.storage_key)
      : disp
        ? buildMediaUrl(disp.bucket, disp.storage_key)
        : "",
    alignedUrl: aligned ? buildMediaUrl(aligned.bucket, aligned.storage_key) : null,
    width: disp?.width ?? null,
    height: disp?.height ?? null,
  };
}

type PublicPhotoQuery = {
  year?: number | null;
  month?: number | null;
  search?: string | null;
  dayNumber?: number | null;
};

type AssetRow = {
  photo_id: string;
  asset_kind: string;
  bucket: string;
  storage_key: string;
  width: number | null;
  height: number | null;
};

function groupAssets(rows: AssetRow[]): Map<string, AssetRow[]> {
  const byPhoto = new Map<string, AssetRow[]>();
  for (const a of rows) {
    const pid = String(a.photo_id);
    const list = byPhoto.get(pid) ?? [];
    list.push(a);
    byPhoto.set(pid, list);
  }
  return byPhoto;
}

function toPublicPhoto(r: Record<string, unknown>, assets: AssetRow[], cameraMetadata: Record<string, string>): ArchivePhotoPublic {
  const urls = mapAssetUrls(assets);
  return {
    id: String(r.id),
    instagramMediaId: String(r.instagram_media_id),
    dayNumber: Number(r.day_number),
    captureDate: String(r.capture_date || ""),
    caption: String(r.display_caption || r.original_caption || ""),
    extraText: r.parsed_extra_text ? String(r.parsed_extra_text) : null,
    verificationStatus: r.verification_status as ArchivePhotoPublic["verificationStatus"],
    publicationStatus: r.publication_status as ArchivePhotoPublic["publicationStatus"],
    cameraMetadata,
    ...urls,
  };
}

/**
 * Published, verified photos matching the filters, with only the display/thumbnail/aligned
 * asset rows of those photos (not every asset in the archive).
 */
async function queryPublicPhotos(q: PublicPhotoQuery): Promise<ArchivePhotoPublic[]> {
  const pool = getPgPool();
  if (pool) {
    const clauses = [
      "p.publication_status = 'published'",
      "p.verification_status = 'verified'",
      "p.day_number IS NOT NULL",
    ];
    const params: Array<string | number> = [];
    if (q.dayNumber) {
      params.push(q.dayNumber);
      clauses.push(`p.day_number = $${params.length}`);
    }
    if (q.year) {
      params.push(String(q.year));
      clauses.push(`to_char(p.capture_date, 'YYYY') = $${params.length}`);
    }
    if (q.month) {
      params.push(String(q.month).padStart(2, "0"));
      clauses.push(`to_char(p.capture_date, 'MM') = $${params.length}`);
    }
    if (q.search?.trim()) {
      params.push(`%${q.search.trim()}%`);
      const idx = params.length;
      clauses.push(
        `(p.original_caption ILIKE $${idx} OR CAST(p.day_number AS TEXT) ILIKE $${idx} OR to_char(p.capture_date, 'YYYY-MM-DD') ILIKE $${idx})`
      );
    }
    const { rows } = await pool.query(
      `
      SELECT p.id, p.instagram_media_id, p.day_number, to_char(p.capture_date, 'YYYY-MM-DD') AS capture_date,
             COALESCE(NULLIF(ov.corrected_caption, ''), p.original_caption) AS display_caption,
             p.parsed_extra_text,
             p.verification_status, p.publication_status,
             COALESCE(pm.camera_metadata, '{}'::jsonb) AS camera_metadata
      FROM public.photos p
      LEFT JOIN public.photo_metadata pm ON pm.photo_id = p.id
      LEFT JOIN public.date_overrides ov ON ov.instagram_media_id = p.instagram_media_id AND ov.active = true
      WHERE ${clauses.join(" AND ")}
      ORDER BY p.day_number ASC, p.capture_date ASC
      `,
      params
    );
    if (rows.length === 0) return [];
    const { rows: assetRows } = await pool.query(
      `
      SELECT photo_id, asset_kind, bucket, storage_key, width, height
      FROM public.photo_assets
      WHERE is_public = true AND asset_kind = ANY($2::text[]) AND photo_id = ANY($1::uuid[])
      `,
      [rows.map((r) => String(r.id)), [...PUBLIC_PHOTO_KINDS]]
    );
    const assetsByPhoto = groupAssets(assetRows as AssetRow[]);
    return rows.map((r) =>
      toPublicPhoto(r, assetsByPhoto.get(String(r.id)) ?? [], (r.camera_metadata || {}) as Record<string, string>)
    );
  }

  const db = getSqliteDb();
  if (!db) return [];
  try {
    const clauses = [
      "p.publication_status = 'published'",
      "p.verification_status = 'verified'",
      "p.day_number IS NOT NULL",
    ];
    const params: Array<string | number> = [];
    if (q.dayNumber) {
      clauses.push("p.day_number = ?");
      params.push(q.dayNumber);
    }
    if (q.year) {
      clauses.push("substr(p.capture_date, 1, 4) = ?");
      params.push(String(q.year));
    }
    if (q.month) {
      clauses.push("substr(p.capture_date, 6, 2) = ?");
      params.push(String(q.month).padStart(2, "0"));
    }
    if (q.search?.trim()) {
      const like = `%${q.search.trim()}%`;
      clauses.push("(p.original_caption LIKE ? OR CAST(p.day_number AS TEXT) LIKE ? OR p.capture_date LIKE ?)");
      params.push(like, like, like);
    }

    const rows = db
      .prepare(
        `
      SELECT p.id, p.instagram_media_id, p.day_number, p.capture_date,
             COALESCE(NULLIF(ov.corrected_caption, ''), p.original_caption) AS display_caption,
             p.parsed_extra_text,
             p.verification_status, p.publication_status,
             COALESCE(pm.camera_metadata, '{}') AS camera_metadata
      FROM photos p
      LEFT JOIN photo_metadata pm ON pm.photo_id = p.id
      LEFT JOIN date_overrides ov ON ov.instagram_media_id = p.instagram_media_id AND ov.active = 1
      WHERE ${clauses.join(" AND ")}
      ORDER BY p.day_number ASC, p.capture_date ASC
    `
      )
      .all(...params) as Array<Record<string, unknown>>;
    if (rows.length === 0) return [];

    const ids = rows.map((r) => String(r.id));
    const assetRows: AssetRow[] = [];
    // Chunk to stay well under SQLite's bound-parameter limit as the archive grows.
    for (let i = 0; i < ids.length; i += 500) {
      const chunk = ids.slice(i, i + 500);
      const found = db
        .prepare(
          `
        SELECT photo_id, asset_kind, bucket, storage_key, width, height
        FROM photo_assets
        WHERE is_public = 1 AND asset_kind IN ('display', 'thumbnail', 'aligned')
          AND photo_id IN (${chunk.map(() => "?").join(", ")})
      `
        )
        .all(...chunk) as AssetRow[];
      assetRows.push(...found);
    }
    const assetsByPhoto = groupAssets(assetRows);
    return rows.map((r) =>
      toPublicPhoto(
        r,
        assetsByPhoto.get(String(r.id)) ?? [],
        JSON.parse(String(r.camera_metadata || "{}")) as Record<string, string>
      )
    );
  } finally {
    db.close();
  }
}

export async function listPublicPhotos(filters?: {
  year?: number | null;
  month?: number | null;
  search?: string | null;
}): Promise<ArchivePhotoPublic[]> {
  return queryPublicPhotos(filters ?? {});
}

async function neighbourDays(dayNumber: number): Promise<{ previousDay: number | null; nextDay: number | null }> {
  const visible = "publication_status = 'published' AND verification_status = 'verified' AND day_number IS NOT NULL";
  const pool = getPgPool();
  if (pool) {
    const { rows } = await pool.query(
      `SELECT
         (SELECT max(day_number) FROM public.photos WHERE ${visible} AND day_number < $1) AS prev,
         (SELECT min(day_number) FROM public.photos WHERE ${visible} AND day_number > $1) AS next`,
      [dayNumber]
    );
    const r = rows[0] ?? {};
    return {
      previousDay: r.prev !== null && r.prev !== undefined ? Number(r.prev) : null,
      nextDay: r.next !== null && r.next !== undefined ? Number(r.next) : null,
    };
  }
  const db = getSqliteDb();
  if (!db) return { previousDay: null, nextDay: null };
  try {
    const r = db
      .prepare(
        `SELECT
           (SELECT max(day_number) FROM photos WHERE ${visible} AND day_number < ?) AS prev,
           (SELECT min(day_number) FROM photos WHERE ${visible} AND day_number > ?) AS next`
      )
      .get(dayNumber, dayNumber) as { prev: number | null; next: number | null } | undefined;
    return { previousDay: r?.prev ?? null, nextDay: r?.next ?? null };
  } finally {
    db.close();
  }
}

export async function getPublicPhotoByDay(dayNumber: number): Promise<PublicDayDetail | null> {
  const [matches, neighbours] = await Promise.all([queryPublicPhotos({ dayNumber }), neighbourDays(dayNumber)]);
  if (matches.length === 0) return null;
  return { photo: matches[0], ...neighbours };
}

export async function getArchiveStats(): Promise<ArchiveStatsSummary> {
  const pool = getPgPool();
  if (pool) {
    const { rows: settingsRows } = await pool.query("SELECT to_char(project_start_date, 'YYYY-MM-DD') AS project_start_date FROM public.project_settings LIMIT 1");
    const { rows: pubPhotos } = await pool.query(
      `
      SELECT day_number, to_char(capture_date, 'YYYY-MM-DD') AS capture_date,
             verification_status, publication_status
      FROM public.photos
      ORDER BY COALESCE(day_number, 999999) ASC
      `
    );
    const published = pubPhotos.filter((p) => p.publication_status === "published" && p.verification_status === "verified");
    const verified = pubPhotos.filter((p) => p.verification_status === "verified");
    const conflicts = pubPhotos.filter((p) => p.verification_status === "conflict");
    const needsReview = pubPhotos.filter((p) => p.verification_status === "needs_review");
    const maxDay = published.reduce((m, p) => Math.max(m, Number(p.day_number ?? 0)), 0);
    const latestDate = published.length > 0 ? String(published[published.length - 1].capture_date) : null;
    const editions = Array.from(
      new Set(published.map((p) => (p.capture_date ? Number(String(p.capture_date).slice(0, 4)) : 2026)))
    ).sort((a, b) => a - b);
    const presentDays = new Set(pubPhotos.map((p) => p.day_number).filter((d): d is number => d !== null));
    const missingDays: number[] = [];
    for (let d = 1; d <= maxDay; d += 1) {
      if (!presentDays.has(d)) missingDays.push(d);
    }
    const byDay = new Map<number, string[]>();
    for (const row of pubPhotos) {
      if (row.day_number !== null) {
        const list = byDay.get(Number(row.day_number)) ?? [];
        list.push(String(row.capture_date || ""));
        byDay.set(Number(row.day_number), list);
      }
    }
    const duplicateDays: Record<string, string[]> = {};
    for (const [d, vals] of byDay.entries()) {
      if (vals.length > 1) duplicateDays[String(d)] = vals;
    }
    return {
      projectStartDate: settingsRows[0]?.project_start_date ?? "2026-01-01",
      currentDayNumber: maxDay,
      latestCaptureDate: latestDate,
      totalVerifiedPhotos: verified.length,
      totalPublishedPhotos: published.length,
      conflictCount: conflicts.length,
      needsReviewCount: needsReview.length,
      missingDays,
      duplicateDays,
      editions: editions.length > 0 ? editions : [2026],
    };
  }

  const db = getSqliteDb();
  if (!db) {
    return {
      projectStartDate: "2026-01-01",
      currentDayNumber: 0,
      latestCaptureDate: null,
      totalVerifiedPhotos: 0,
      totalPublishedPhotos: 0,
      conflictCount: 0,
      needsReviewCount: 0,
      missingDays: [],
      duplicateDays: {},
      editions: [2026],
    };
  }
  try {
    const settings = db.prepare("SELECT project_start_date FROM project_settings LIMIT 1").get() as
      | { project_start_date: string }
      | undefined;
    const pubPhotos = db
      .prepare(
        `
      SELECT day_number, capture_date, verification_status, publication_status
      FROM photos
      ORDER BY COALESCE(day_number, 999999) ASC
    `
      )
      .all() as Array<{
      day_number: number | null;
      capture_date: string | null;
      verification_status: string;
      publication_status: string;
    }>;

    const published = pubPhotos.filter((p) => p.publication_status === "published" && p.verification_status === "verified");
    const verified = pubPhotos.filter((p) => p.verification_status === "verified");
    const conflicts = pubPhotos.filter((p) => p.verification_status === "conflict");
    const needsReview = pubPhotos.filter((p) => p.verification_status === "needs_review");

    const maxDay = published.reduce((m, p) => Math.max(m, p.day_number ?? 0), 0);
    const latestDate = published.length > 0 ? published[published.length - 1].capture_date : null;
    const editionYears = Array.from(
      new Set(
        published
          .map((p) => (p.capture_date ? Number(p.capture_date.slice(0, 4)) : 2026))
          .filter((y) => !Number.isNaN(y))
      )
    ).sort((a, b) => a - b);

    const presentDays = new Set(pubPhotos.map((p) => p.day_number).filter((d): d is number => d !== null));
    const missingDays: number[] = [];
    for (let d = 1; d <= maxDay; d += 1) {
      if (!presentDays.has(d)) missingDays.push(d);
    }

    const byDay = new Map<number, string[]>();
    for (const row of pubPhotos) {
      if (row.day_number !== null) {
        const list = byDay.get(row.day_number) ?? [];
        list.push(String(row.capture_date || ""));
        byDay.set(row.day_number, list);
      }
    }
    const duplicateDays: Record<string, string[]> = {};
    for (const [d, vals] of byDay.entries()) {
      if (vals.length > 1) duplicateDays[String(d)] = vals;
    }

    return {
      projectStartDate: settings?.project_start_date ?? "2026-01-01",
      currentDayNumber: maxDay,
      latestCaptureDate: latestDate,
      totalVerifiedPhotos: verified.length,
      totalPublishedPhotos: published.length,
      conflictCount: conflicts.length,
      needsReviewCount: needsReview.length,
      missingDays,
      duplicateDays,
      editions: editionYears.length > 0 ? editionYears : [2026],
    };
  } finally {
    db.close();
  }
}

export async function listCompositeArtifacts(): Promise<CompositeArtifact[]> {
  const pool = getPgPool();
  if (pool) {
    const { rows } = await pool.query(
      `
      SELECT id, asset_kind, bucket, storage_key, width, height, metadata, created_at
      FROM public.photo_assets
      WHERE is_public = true
        AND asset_kind IN ('rolling_average', 'monthly_composite', 'annual_composite', 'contact_sheet', 'video')
      ORDER BY created_at DESC, storage_key ASC
      `
    );
    return rows.map((r) => {
      const meta = (r.metadata || {}) as Record<string, unknown>;
      return {
        id: String(r.id),
        kind: r.asset_kind as CompositeArtifact["kind"],
        label: String(meta.label || r.storage_key),
        periodKey: String(meta.period_key || ""),
        url: buildMediaUrl(String(r.bucket), String(r.storage_key)),
        width: r.width !== null ? Number(r.width) : null,
        height: r.height !== null ? Number(r.height) : null,
        frameCount: meta.frame_count !== undefined ? Number(meta.frame_count) : null,
        generatedAt: String(r.created_at),
        metadata: meta,
      };
    });
  }

  const db = getSqliteDb();
  if (!db) return [];
  try {
    const rows = db
      .prepare(
        `
      SELECT id, asset_kind, bucket, storage_key, width, height, metadata, created_at
      FROM photo_assets
      WHERE is_public = 1
        AND asset_kind IN ('rolling_average', 'monthly_composite', 'annual_composite', 'contact_sheet', 'video')
      ORDER BY created_at DESC, storage_key ASC
    `
      )
      .all() as Array<Record<string, unknown>>;

    return rows.map((r) => {
      const meta = JSON.parse(String(r.metadata || "{}")) as Record<string, unknown>;
      return {
        id: String(r.id),
        kind: r.asset_kind as CompositeArtifact["kind"],
        label: String(meta.label || r.storage_key),
        periodKey: String(meta.period_key || ""),
        url: buildMediaUrl(String(r.bucket), String(r.storage_key)),
        width: r.width !== null ? Number(r.width) : null,
        height: r.height !== null ? Number(r.height) : null,
        frameCount: meta.frame_count !== undefined ? Number(meta.frame_count) : null,
        generatedAt: String(r.created_at),
        metadata: meta,
      };
    });
  } finally {
    db.close();
  }
}

function calculateLocalBucketUsage(dataDir: string): Record<string, { objectCount: number; totalBytes: number }> {
  const buckets = ["originals", "public-photos", "processed", "films", "contact-sheets"];
  const usage: Record<string, { objectCount: number; totalBytes: number }> = {};
  for (const b of buckets) {
    const root = path.join(dataDir, "buckets", b);
    let count = 0;
    let totalBytes = 0;
    if (fs.existsSync(root)) {
      const stack = [root];
      while (stack.length > 0) {
        const cur = stack.pop()!;
        for (const entry of fs.readdirSync(cur, { withFileTypes: true })) {
          const full = path.join(cur, entry.name);
          if (entry.isDirectory()) {
            stack.push(full);
          } else if (entry.isFile() && !entry.name.endsWith(".tmp")) {
            count += 1;
            totalBytes += fs.statSync(full).size;
          }
        }
      }
    }
    usage[b] = { objectCount: count, totalBytes };
  }
  return usage;
}

function inspectLocalBackupStatus(dataDir: string): AdminOverviewPayload["backupStatus"] {
  const backupDir = path.join(dataDir, "backups");
  if (!fs.existsSync(backupDir)) {
    return { latestFileName: null, latestSizeBytes: 0, latestCreatedAt: null, backupCount: 0 };
  }
  const files = fs
    .readdirSync(backupDir)
    .filter((f) => f.endsWith(".zip"))
    .map((f) => {
      const st = fs.statSync(path.join(backupDir, f));
      return { fileName: f, size: st.size, mtime: st.mtime.toISOString(), ms: st.mtimeMs };
    })
    .sort((a, b) => b.ms - a.ms);
  if (files.length === 0) {
    return { latestFileName: null, latestSizeBytes: 0, latestCreatedAt: null, backupCount: 0 };
  }
  return {
    latestFileName: files[0].fileName,
    latestSizeBytes: files[0].size,
    latestCreatedAt: files[0].mtime,
    backupCount: files.length,
  };
}

export async function getAdminOverview(): Promise<AdminOverviewPayload> {
  const stats = await getArchiveStats();
  const dataDir = resolveDataDir();
  const backupStatus = inspectLocalBackupStatus(dataDir);
  const pool = getPgPool();
  if (pool) {
    const [impRes, warnRes, jobRes, setRes, auditRes, photoRes, assetRes] = await Promise.all([
      pool.query("SELECT * FROM public.imports ORDER BY started_at DESC LIMIT 50"),
      pool.query(
        `SELECT cw.*, p.instagram_media_id FROM public.chronology_warnings cw
         LEFT JOIN public.photos p ON p.id = cw.photo_id
         WHERE cw.resolved = false ORDER BY cw.created_at DESC`
      ),
      pool.query("SELECT * FROM public.processing_jobs ORDER BY created_at DESC LIMIT 30"),
      pool.query("SELECT * FROM public.project_settings LIMIT 1"),
      pool.query("SELECT * FROM public.audit_logs ORDER BY created_at DESC LIMIT 50"),
      pool.query(
        `SELECT p.*, to_char(p.capture_date, 'YYYY-MM-DD') AS capture_date_str,
                to_char(p.caption_date, 'YYYY-MM-DD') AS caption_date_str,
                ov.reason AS override_reason,
                ov.corrected_caption AS corrected_caption
         FROM public.photos p
         LEFT JOIN public.date_overrides ov ON ov.instagram_media_id = p.instagram_media_id AND ov.active = true
         ORDER BY COALESCE(p.day_number, 999999) ASC, p.capture_date ASC`
      ),
      pool.query("SELECT photo_id, asset_kind, bucket, storage_key, width, height, byte_size FROM public.photo_assets"),
    ]);

    const storageUsage: Record<string, { objectCount: number; totalBytes: number }> = {
      originals: { objectCount: 0, totalBytes: 0 },
      "public-photos": { objectCount: 0, totalBytes: 0 },
      processed: { objectCount: 0, totalBytes: 0 },
      films: { objectCount: 0, totalBytes: 0 },
      "contact-sheets": { objectCount: 0, totalBytes: 0 },
    };
    const assetsByPhoto = new Map<string, Array<{ asset_kind: string; bucket: string; storage_key: string; width: number | null; height: number | null }>>();
    for (const a of assetRes.rows) {
      const b = String(a.bucket);
      if (storageUsage[b]) {
        storageUsage[b].objectCount += 1;
        storageUsage[b].totalBytes += Number(a.byte_size || 0);
      }
      if (a.photo_id) {
        const pid = String(a.photo_id);
        const list = assetsByPhoto.get(pid) ?? [];
        list.push(a);
        assetsByPhoto.set(pid, list);
      }
    }
    const rawSettings = setRes.rows[0] ?? {
      project_start_date: "2026-01-01",
      timezone: "Asia/Dhaka",
      current_edition: 2026,
      polling_interval_seconds: 21600,
      gdrive_folder_id: null,
      publication_defaults: { auto_publish_verified: true },
    };
    const pubDef = (rawSettings.publication_defaults || {}) as Record<string, unknown>;
    const notifCfg = (rawSettings.notification_config || {}) as Record<string, unknown>;

    return {
      stats,
      storageUsage,
      backupStatus,
      capabilities: overviewCapabilities(),
      imports: impRes.rows.map((r) => ({
        id: String(r.id),
        sourceName: String(r.source_name),
        sourceType: r.source_type as ImportRecord["sourceType"],
        sourceDriveId: r.source_drive_id ? String(r.source_drive_id) : null,
        sourceChecksum: String(r.source_checksum),
        importStatus: String(r.import_status),
        startedAt: String(r.started_at),
        completedAt: r.completed_at ? String(r.completed_at) : null,
        recordsFound: Number(r.records_found),
        recordsAdded: Number(r.records_added),
        recordsSkipped: Number(r.records_skipped),
        warningsCount: Number(r.warnings_count),
        errorDetails: r.error_details ? String(r.error_details) : null,
      })),
      warnings: warnRes.rows.map((r) => ({
        id: String(r.id),
        importId: r.import_id ? String(r.import_id) : null,
        photoId: r.photo_id ? String(r.photo_id) : null,
        instagramMediaId: r.instagram_media_id ? String(r.instagram_media_id) : null,
        warningType: String(r.warning_type),
        severity: r.severity as ChronologyWarningRecord["severity"],
        message: String(r.message),
        dayNumber: r.day_number !== null ? Number(r.day_number) : null,
        captionDate: r.caption_date ? String(r.caption_date) : null,
        expectedDate: r.expected_date ? String(r.expected_date) : null,
        suggestedDayNumber: r.suggested_day_number !== null ? Number(r.suggested_day_number) : null,
        resolved: Boolean(r.resolved),
        createdAt: String(r.created_at),
      })),
      jobs: jobRes.rows.map((r) => ({
        id: String(r.id),
        jobType: String(r.job_type),
        status: String(r.status),
        attempts: Number(r.attempts),
        lastError: r.last_error ? String(r.last_error) : null,
        createdAt: String(r.created_at),
        completedAt: r.completed_at ? String(r.completed_at) : null,
      })),
      settings: {
        projectStartDate: String(rawSettings.project_start_date).slice(0, 10),
        timezone: String(rawSettings.timezone),
        currentEdition: Number(rawSettings.current_edition),
        pollingIntervalSeconds: Number(rawSettings.polling_interval_seconds),
        gdriveFolderId: rawSettings.gdrive_folder_id ? String(rawSettings.gdrive_folder_id) : null,
        autoPublishVerified: Boolean(pubDef.auto_publish_verified ?? true),
        notificationChannel: String(notifCfg.channel || "telegram"),
        telegramChatId: String(notifCfg.telegram_chat_id || ""),
        alertEmailTo: String(notifCfg.email_to || ""),
      },
      auditLogs: auditRes.rows.map((r) => ({
        id: String(r.id),
        actor: String(r.actor),
        action: String(r.action),
        entityType: String(r.entity_type),
        entityId: String(r.entity_id),
        createdAt: String(r.created_at),
      })),
      photos: photoRes.rows.map((r) => {
        const urls = mapAssetUrls(assetsByPhoto.get(String(r.id)) ?? []);
        return {
          id: String(r.id),
          instagramMediaId: String(r.instagram_media_id),
          dayNumber: r.day_number !== null ? Number(r.day_number) : null,
          captureDate: r.capture_date_str ? String(r.capture_date_str) : null,
          captionDate: r.caption_date_str ? String(r.caption_date_str) : null,
          publishedAtRaw: r.published_at_raw ? String(r.published_at_raw) : null,
          originalCaption: String(r.original_caption || ""),
          correctedCaption: r.corrected_caption ? String(r.corrected_caption) : null,
          parsedExtraText: r.parsed_extra_text ? String(r.parsed_extra_text) : null,
          parsingStatus: String(r.parsing_status),
          verificationStatus: r.verification_status as AdminPhotoRecord["verificationStatus"],
          publicationStatus: r.publication_status as AdminPhotoRecord["publicationStatus"],
          sourceFilename: String(r.source_filename),
          sha256: String(r.sha256),
          displayUrl: urls.displayUrl || adminOriginalUrl(String(r.instagram_media_id)),
          thumbnailUrl: urls.thumbnailUrl || adminOriginalUrl(String(r.instagram_media_id)),
          alignedUrl: urls.alignedUrl,
          overrideReason: r.override_reason ? String(r.override_reason) : null,
        };
      }),
    };
  }

  const storageUsage = calculateLocalBucketUsage(dataDir);
  const db = getSqliteDb();
  if (!db) {
    return {
      stats,
      storageUsage,
      backupStatus,
      capabilities: overviewCapabilities(),
      imports: [],
      warnings: [],
      jobs: [],
      settings: {
        projectStartDate: "2026-01-01",
        timezone: "Asia/Dhaka",
        currentEdition: 2026,
        pollingIntervalSeconds: 21600,
        gdriveFolderId: null,
        autoPublishVerified: true,
        notificationChannel: "telegram",
        telegramChatId: "",
        alertEmailTo: "",
      },
      auditLogs: [],
      photos: [],
    };
  }
  try {
    const imports = (
      db.prepare("SELECT * FROM imports ORDER BY started_at DESC LIMIT 50").all() as Array<Record<string, unknown>>
    ).map((r) => ({
      id: String(r.id),
      sourceName: String(r.source_name),
      sourceType: r.source_type as ImportRecord["sourceType"],
      sourceDriveId: r.source_drive_id ? String(r.source_drive_id) : null,
      sourceChecksum: String(r.source_checksum),
      importStatus: String(r.import_status),
      startedAt: String(r.started_at),
      completedAt: r.completed_at ? String(r.completed_at) : null,
      recordsFound: Number(r.records_found),
      recordsAdded: Number(r.records_added),
      recordsSkipped: Number(r.records_skipped),
      warningsCount: Number(r.warnings_count),
      errorDetails: r.error_details ? String(r.error_details) : null,
    }));

    const warnings = (
      db
        .prepare(
          `
        SELECT cw.*, p.instagram_media_id
        FROM chronology_warnings cw
        LEFT JOIN photos p ON p.id = cw.photo_id
        WHERE cw.resolved = 0
        ORDER BY cw.created_at DESC
      `
        )
        .all() as Array<Record<string, unknown>>
    ).map((r) => ({
      id: String(r.id),
      importId: r.import_id ? String(r.import_id) : null,
      photoId: r.photo_id ? String(r.photo_id) : null,
      instagramMediaId: r.instagram_media_id ? String(r.instagram_media_id) : null,
      warningType: String(r.warning_type),
      severity: r.severity as ChronologyWarningRecord["severity"],
      message: String(r.message),
      dayNumber: r.day_number !== null ? Number(r.day_number) : null,
      captionDate: r.caption_date ? String(r.caption_date) : null,
      expectedDate: r.expected_date ? String(r.expected_date) : null,
      suggestedDayNumber: r.suggested_day_number !== null ? Number(r.suggested_day_number) : null,
      resolved: Boolean(r.resolved),
      createdAt: String(r.created_at),
    }));

    const jobs = (
      db.prepare("SELECT * FROM processing_jobs ORDER BY created_at DESC LIMIT 30").all() as Array<Record<string, unknown>>
    ).map((r) => ({
      id: String(r.id),
      jobType: String(r.job_type),
      status: String(r.status),
      attempts: Number(r.attempts),
      lastError: r.last_error ? String(r.last_error) : null,
      createdAt: String(r.created_at),
      completedAt: r.completed_at ? String(r.completed_at) : null,
    }));

    const rawSettings = db.prepare("SELECT * FROM project_settings LIMIT 1").get() as Record<string, unknown>;
    const pubDefaults = JSON.parse(String(rawSettings.publication_defaults || "{}")) as Record<string, unknown>;
    const notifDefaults = JSON.parse(String(rawSettings.notification_config || "{}")) as Record<string, unknown>;

    const auditLogs = (
      db.prepare("SELECT * FROM audit_logs ORDER BY created_at DESC LIMIT 50").all() as Array<Record<string, unknown>>
    ).map((r) => ({
      id: String(r.id),
      actor: String(r.actor),
      action: String(r.action),
      entityType: String(r.entity_type),
      entityId: String(r.entity_id),
      createdAt: String(r.created_at),
    }));

    const photoRows = db
      .prepare(
        `
      SELECT p.*, ov.reason AS override_reason, ov.corrected_caption AS corrected_caption
      FROM photos p
      LEFT JOIN date_overrides ov ON ov.instagram_media_id = p.instagram_media_id AND ov.active = 1
      ORDER BY COALESCE(p.day_number, 999999) ASC, p.capture_date ASC
    `
      )
      .all() as Array<Record<string, unknown>>;

    const assetRows = db
      .prepare("SELECT photo_id, asset_kind, bucket, storage_key, width, height FROM photo_assets WHERE photo_id IS NOT NULL")
      .all() as Array<{
      photo_id: string;
      asset_kind: string;
      bucket: string;
      storage_key: string;
      width: number | null;
      height: number | null;
    }>;

    const assetsByPhoto = new Map<string, typeof assetRows>();
    for (const a of assetRows) {
      const list = assetsByPhoto.get(a.photo_id) ?? [];
      list.push(a);
      assetsByPhoto.set(a.photo_id, list);
    }

    const photos: AdminPhotoRecord[] = photoRows.map((r) => {
      const urls = mapAssetUrls(assetsByPhoto.get(String(r.id)) ?? []);
      return {
        id: String(r.id),
        instagramMediaId: String(r.instagram_media_id),
        dayNumber: r.day_number !== null ? Number(r.day_number) : null,
        captureDate: r.capture_date ? String(r.capture_date) : null,
        captionDate: r.caption_date ? String(r.caption_date) : null,
        publishedAtRaw: r.published_at_raw ? String(r.published_at_raw) : null,
        originalCaption: String(r.original_caption || ""),
        correctedCaption: r.corrected_caption ? String(r.corrected_caption) : null,
        parsedExtraText: r.parsed_extra_text ? String(r.parsed_extra_text) : null,
        parsingStatus: String(r.parsing_status),
        verificationStatus: r.verification_status as AdminPhotoRecord["verificationStatus"],
        publicationStatus: r.publication_status as AdminPhotoRecord["publicationStatus"],
        sourceFilename: String(r.source_filename),
        sha256: String(r.sha256),
        displayUrl: urls.displayUrl || adminOriginalUrl(String(r.instagram_media_id)),
        thumbnailUrl: urls.thumbnailUrl || adminOriginalUrl(String(r.instagram_media_id)),
        alignedUrl: urls.alignedUrl,
        overrideReason: r.override_reason ? String(r.override_reason) : null,
      };
    });

    return {
      stats,
      storageUsage,
      backupStatus,
      capabilities: overviewCapabilities(),
      imports,
      warnings,
      jobs,
      settings: {
        projectStartDate: String(rawSettings.project_start_date),
        timezone: String(rawSettings.timezone),
        currentEdition: Number(rawSettings.current_edition),
        pollingIntervalSeconds: Number(rawSettings.polling_interval_seconds),
        gdriveFolderId: rawSettings.gdrive_folder_id ? String(rawSettings.gdrive_folder_id) : null,
        autoPublishVerified: Boolean(pubDefaults.auto_publish_verified ?? true),
        notificationChannel: String(notifDefaults.channel || "telegram"),
        telegramChatId: String(notifDefaults.telegram_chat_id || ""),
        alertEmailTo: String(notifDefaults.email_to || ""),
      },
      auditLogs,
      photos,
    };
  } finally {
    db.close();
  }
}

export async function applyAdminPhotoUpdate(
  mediaId: string,
  updates: {
    dayNumber?: number | null;
    captureDate?: string | null;
    correctedCaption?: string | null;
    publicationStatus?: "pending" | "published" | "hidden" | "archived";
    verificationStatus?: "verified" | "conflict" | "needs_review";
    reason?: string;
    actor?: string;
  }
): Promise<boolean> {
  const pool = getPgPool();
  if (pool) {
    const client = await pool.connect();
    try {
      await client.query("BEGIN");
      const { rows } = await client.query("SELECT * FROM public.photos WHERE instagram_media_id = $1", [mediaId]);
      const existing = rows[0];
      if (!existing) {
        await client.query("ROLLBACK");
        return false;
      }
      const nextDay = updates.dayNumber !== undefined ? updates.dayNumber : existing.day_number;
      const nextDate = updates.captureDate !== undefined ? updates.captureDate : existing.capture_date;
      const nextPub = updates.publicationStatus ?? existing.publication_status;
      const touchesChronology =
        updates.dayNumber !== undefined || updates.captureDate !== undefined || updates.correctedCaption !== undefined;
      // Only an override (or an explicit choice) changes verification; a publish/hide click keeps it.
      const nextVer = updates.verificationStatus ?? (touchesChronology ? "verified" : existing.verification_status);
      await client.query(
        `UPDATE public.photos SET day_number = $1, capture_date = $2, verification_status = $3, publication_status = $4 WHERE instagram_media_id = $5`,
        [nextDay, nextDate, nextVer, nextPub, mediaId]
      );
      if (updates.dayNumber !== undefined || updates.captureDate !== undefined || updates.correctedCaption !== undefined) {
        await client.query(
          `INSERT INTO public.date_overrides (photo_id, instagram_media_id, original_day_number, original_capture_date, corrected_day_number, corrected_capture_date, corrected_caption, reason, resolved_by, active)
           VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, true)
           ON CONFLICT (instagram_media_id) DO UPDATE SET
             corrected_day_number = EXCLUDED.corrected_day_number,
             corrected_capture_date = EXCLUDED.corrected_capture_date,
             corrected_caption = COALESCE(EXCLUDED.corrected_caption, public.date_overrides.corrected_caption),
             reason = EXCLUDED.reason,
             resolved_by = EXCLUDED.resolved_by,
             active = true`,
          [existing.id, mediaId, existing.day_number, existing.capture_date, nextDay, nextDate, updates.correctedCaption ?? null, updates.reason || "Admin correction", updates.actor || "owner"]
        );
        await client.query(
          `UPDATE public.chronology_warnings SET resolved = true, resolved_at = now(), resolved_by = $1 WHERE photo_id = $2`,
          [updates.actor || "owner", existing.id]
        );
      }
      await client.query(
        `INSERT INTO public.audit_logs (actor, action, entity_type, entity_id, before_state, after_state) VALUES ($1, 'admin_photo_update', 'photos', $2, $3, $4)`,
        [updates.actor || "owner", existing.id, JSON.stringify({ day_number: existing.day_number, capture_date: existing.capture_date }), JSON.stringify({ dayNumber: nextDay, captureDate: nextDate, publicationStatus: nextPub })]
      );
      await client.query("COMMIT");
      return true;
    } catch (e) {
      await client.query("ROLLBACK");
      throw e;
    } finally {
      client.release();
    }
  }

  const db = getSqliteDb();
  if (!db) return false;
  const now = new Date().toISOString();
  try {
    const existing = db
      .prepare("SELECT * FROM photos WHERE instagram_media_id = ?")
      .get(mediaId) as Record<string, unknown> | undefined;
    if (!existing) return false;

    const nextDay = updates.dayNumber !== undefined ? updates.dayNumber : (existing.day_number as number | null);
    const nextDate = updates.captureDate !== undefined ? updates.captureDate : (existing.capture_date as string | null);
    const nextPub = updates.publicationStatus ?? (existing.publication_status as string);
    const touchesChronology =
      updates.dayNumber !== undefined || updates.captureDate !== undefined || updates.correctedCaption !== undefined;
    // Only an override (or an explicit choice) changes verification; a publish/hide click keeps it.
    const nextVer = updates.verificationStatus ?? (touchesChronology ? "verified" : (existing.verification_status as string));

    db.exec("BEGIN IMMEDIATE;");
    db.prepare(
      `
      UPDATE photos
      SET day_number = ?, capture_date = ?, verification_status = ?, publication_status = ?, updated_at = ?
      WHERE instagram_media_id = ?
    `
    ).run(nextDay, nextDate, nextVer, nextPub, now, mediaId);

    if (updates.dayNumber !== undefined || updates.captureDate !== undefined || updates.correctedCaption !== undefined) {
      const ovExisting = db
        .prepare("SELECT id, corrected_caption FROM date_overrides WHERE instagram_media_id = ?")
        .get(mediaId) as { id: string; corrected_caption: string | null } | undefined;
      const nextCorrCap =
        updates.correctedCaption !== undefined ? updates.correctedCaption : (ovExisting?.corrected_caption ?? null);
      if (ovExisting) {
        db.prepare(
          `
          UPDATE date_overrides
          SET corrected_day_number = ?, corrected_capture_date = ?, corrected_caption = ?, reason = ?, resolved_by = ?, active = 1, updated_at = ?
          WHERE instagram_media_id = ?
        `
        ).run(nextDay, nextDate, nextCorrCap, updates.reason || "Admin correction", updates.actor || "owner", now, mediaId);
      } else {
        db.prepare(
          `
          INSERT INTO date_overrides (
            id, photo_id, instagram_media_id, original_day_number, original_capture_date,
            corrected_day_number, corrected_capture_date, corrected_caption, reason, resolved_by, active, created_at, updated_at
          ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?, ?)
        `
        ).run(
          crypto.randomUUID(),
          String(existing.id),
          mediaId,
          existing.day_number as number | null,
          existing.capture_date as string | null,
          nextDay,
          nextDate,
          nextCorrCap,
          updates.reason || "Admin correction",
          updates.actor || "owner",
          now,
          now
        );
      }
      db.prepare("UPDATE chronology_warnings SET resolved = 1, resolved_at = ?, resolved_by = ? WHERE photo_id = ?").run(
        now,
        updates.actor || "owner",
        String(existing.id)
      );
    }

    db.prepare(
      `
      INSERT INTO audit_logs (id, actor, action, entity_type, entity_id, before_state, after_state, metadata, created_at)
      VALUES (?, ?, 'admin_photo_update', 'photos', ?, ?, ?, '{}', ?)
    `
    ).run(
      crypto.randomUUID(),
      updates.actor || "owner",
      String(existing.id),
      JSON.stringify({
        day_number: existing.day_number,
        capture_date: existing.capture_date,
        publication_status: existing.publication_status,
      }),
      JSON.stringify({ day_number: nextDay, capture_date: nextDate, publication_status: nextPub, reason: updates.reason }),
      now
    );

    db.exec("COMMIT;");
    return true;
  } catch (err) {
    db.exec("ROLLBACK;");
    throw err;
  } finally {
    db.close();
  }
}

export async function updateAdminSettings(
  updates: {
    projectStartDate?: string;
    timezone?: string;
    currentEdition?: number;
    pollingIntervalSeconds?: number;
    gdriveFolderId?: string | null;
    autoPublishVerified?: boolean;
    notificationChannel?: string;
    telegramChatId?: string;
    alertEmailTo?: string;
  },
  actor = "owner"
): Promise<boolean> {
  const pool = getPgPool();
  if (pool) {
    const client = await pool.connect();
    try {
      await client.query("BEGIN");
      const { rows } = await client.query("SELECT * FROM public.project_settings LIMIT 1");
      const row = rows[0];
      if (!row) {
        await client.query("ROLLBACK");
        return false;
      }
      const pubDef = { ...(row.publication_defaults || {}) };
      if (updates.autoPublishVerified !== undefined) pubDef.auto_publish_verified = updates.autoPublishVerified;
      const notifCfg = { ...(row.notification_config || {}) };
      if (updates.notificationChannel !== undefined) notifCfg.channel = updates.notificationChannel;
      if (updates.telegramChatId !== undefined) notifCfg.telegram_chat_id = updates.telegramChatId;
      if (updates.alertEmailTo !== undefined) notifCfg.email_to = updates.alertEmailTo;
      await client.query(
        `UPDATE public.project_settings SET project_start_date = $1, timezone = $2, current_edition = $3, polling_interval_seconds = $4, gdrive_folder_id = $5, publication_defaults = $6, notification_config = $7, updated_at = now() WHERE id = $8`,
        [
          updates.projectStartDate ?? row.project_start_date,
          updates.timezone ?? row.timezone,
          updates.currentEdition ?? row.current_edition,
          updates.pollingIntervalSeconds ?? row.polling_interval_seconds,
          updates.gdriveFolderId !== undefined ? updates.gdriveFolderId : row.gdrive_folder_id,
          JSON.stringify(pubDef),
          JSON.stringify(notifCfg),
          row.id,
        ]
      );
      await client.query(
        `INSERT INTO public.audit_logs (actor, action, entity_type, entity_id, before_state, after_state) VALUES ($1, 'update_settings', 'project_settings', $2, $3, $4)`,
        [actor, row.id, JSON.stringify(row), JSON.stringify(updates)]
      );
      await client.query("COMMIT");
      return true;
    } catch (e) {
      await client.query("ROLLBACK");
      throw e;
    } finally {
      client.release();
    }
  }

  const db = getSqliteDb();
  if (!db) return false;
  const now = new Date().toISOString();
  try {
    const row = db.prepare("SELECT * FROM project_settings LIMIT 1").get() as Record<string, unknown> | undefined;
    if (!row) return false;
    const pubDef = JSON.parse(String(row.publication_defaults || "{}")) as Record<string, unknown>;
    if (updates.autoPublishVerified !== undefined) {
      pubDef.auto_publish_verified = updates.autoPublishVerified;
    }
    const notifCfg = JSON.parse(String(row.notification_config || "{}")) as Record<string, unknown>;
    if (updates.notificationChannel !== undefined) notifCfg.channel = updates.notificationChannel;
    if (updates.telegramChatId !== undefined) notifCfg.telegram_chat_id = updates.telegramChatId;
    if (updates.alertEmailTo !== undefined) notifCfg.email_to = updates.alertEmailTo;

    db.exec("BEGIN IMMEDIATE;");
    db.prepare(
      `
      UPDATE project_settings
      SET project_start_date = ?, timezone = ?, current_edition = ?, polling_interval_seconds = ?,
          gdrive_folder_id = ?, publication_defaults = ?, notification_config = ?, updated_at = ?
      WHERE id = ?
    `
    ).run(
      updates.projectStartDate ?? String(row.project_start_date),
      updates.timezone ?? String(row.timezone),
      updates.currentEdition ?? Number(row.current_edition),
      updates.pollingIntervalSeconds ?? Number(row.polling_interval_seconds),
      updates.gdriveFolderId !== undefined ? updates.gdriveFolderId : (row.gdrive_folder_id as string | null),
      JSON.stringify(pubDef),
      JSON.stringify(notifCfg),
      now,
      String(row.id)
    );
    db.prepare(
      `
      INSERT INTO audit_logs (id, actor, action, entity_type, entity_id, before_state, after_state, metadata, created_at)
      VALUES (?, ?, 'update_settings', 'project_settings', ?, ?, ?, '{}', ?)
    `
    ).run(crypto.randomUUID(), actor, String(row.id), JSON.stringify(row), JSON.stringify(updates), now);
    db.exec("COMMIT;");
    return true;
  } catch (err) {
    db.exec("ROLLBACK;");
    throw err;
  } finally {
    db.close();
  }
}

function supabaseStorageConfig(): { url: string; key: string } | null {
  const url = process.env.NEXT_PUBLIC_SUPABASE_URL?.replace(/\/+$/, "");
  const key = process.env.SUPABASE_SERVICE_ROLE_KEY;
  if (!url || !key || url.includes("YOUR_PROJECT_REF") || key.startsWith("CHANGE_ME")) return null;
  return { url, key };
}

function r2Configured(): boolean {
  const ep = process.env.R2_ENDPOINT_URL ?? "";
  const key = process.env.R2_ACCESS_KEY_ID ?? "";
  return Boolean(ep && key && !ep.includes("YOUR_ACCOUNT_ID") && !key.startsWith("CHANGE_ME"));
}

async function uploadSupabaseObject(bucket: string, storageKey: string, body: Buffer, contentType: string) {
  const cfg = supabaseStorageConfig();
  if (!cfg) {
    throw new Error("Supabase Storage credentials are not configured for serverless manual upload");
  }
  const cleanKey = storageKey.replace(/^\/+/, "");
  const res = await fetch(`${cfg.url}/storage/v1/object/${bucket}/${cleanKey}`, {
    method: "POST",
    headers: {
      Authorization: `Bearer ${cfg.key}`,
      apikey: cfg.key,
      "Content-Type": contentType,
      "x-upsert": "true",
    },
    body: new Uint8Array(body),
  });
  if (!res.ok) {
    const errText = await res.text();
    throw new Error(`Supabase Storage upload failed for ${bucket}/${cleanKey}: ${res.status} ${errText}`);
  }
}

async function deleteSupabaseObjects(bucket: string, keys: string[]): Promise<boolean> {
  const cfg = supabaseStorageConfig();
  if (!cfg || keys.length === 0) return false;
  const res = await fetch(`${cfg.url}/storage/v1/object/${bucket}`, {
    method: "DELETE",
    headers: { Authorization: `Bearer ${cfg.key}`, apikey: cfg.key, "Content-Type": "application/json" },
    body: JSON.stringify({ prefixes: keys }),
  });
  return res.ok;
}

/** Private original for the admin preview route (never exposed publicly). */
export async function readOriginalForAdmin(mediaId: string): Promise<{ bytes: Buffer; contentType: string } | null> {
  const pool = getPgPool();
  let key: string | null = null;
  if (pool) {
    const { rows } = await pool.query(
      `SELECT a.storage_key FROM public.photo_assets a JOIN public.photos p ON p.id = a.photo_id
       WHERE p.instagram_media_id = $1 AND a.asset_kind = 'original' LIMIT 1`,
      [mediaId]
    );
    key = rows[0] ? String(rows[0].storage_key) : null;
  } else {
    const db = getSqliteDb();
    if (!db) return null;
    try {
      const row = db
        .prepare(
          `SELECT a.storage_key FROM photo_assets a JOIN photos p ON p.id = a.photo_id
           WHERE p.instagram_media_id = ? AND a.asset_kind = 'original' LIMIT 1`
        )
        .get(mediaId) as { storage_key: string } | undefined;
      key = row?.storage_key ?? null;
    } finally {
      db.close();
    }
  }
  if (!key || key.includes("..")) return null;
  const localPath = path.resolve(resolveDataDir(), "buckets", "originals", key);
  if (localPath.startsWith(path.resolve(resolveDataDir(), "buckets", "originals") + path.sep) && fs.existsSync(localPath)) {
    return { bytes: fs.readFileSync(localPath), contentType: "image/jpeg" };
  }
  const cfg = supabaseStorageConfig();
  if (cfg) {
    const res = await fetch(`${cfg.url}/storage/v1/object/authenticated/originals/${key}`, {
      headers: { Authorization: `Bearer ${cfg.key}`, apikey: cfg.key },
    });
    if (res.ok) {
      return { bytes: Buffer.from(await res.arrayBuffer()), contentType: res.headers.get("content-type") || "image/jpeg" };
    }
  }
  return null;
}

/**
 * Remove a photo's display, thumbnail and aligned copies right away (files + asset rows),
 * so hiding a photo also stops its URL from working. The archive engine's sync job does the same
 * for any backend this function cannot reach (for example R2).
 */
export async function removePublicCopies(mediaId: string): Promise<number> {
  const pool = getPgPool();
  if (pool) {
    const { rows } = await pool.query(
      `SELECT a.id, a.bucket, a.storage_key FROM public.photo_assets a JOIN public.photos p ON p.id = a.photo_id
       WHERE p.instagram_media_id = $1 AND a.asset_kind = ANY($2::text[])`,
      [mediaId, [...PUBLIC_PHOTO_KINDS]]
    );
    if (rows.length === 0 || r2Configured()) return 0;
    const byBucket = new Map<string, Array<{ id: string; key: string }>>();
    for (const r of rows) {
      const list = byBucket.get(String(r.bucket)) ?? [];
      list.push({ id: String(r.id), key: String(r.storage_key) });
      byBucket.set(String(r.bucket), list);
    }
    let removed = 0;
    for (const [bucket, items] of byBucket) {
      if (await deleteSupabaseObjects(bucket, items.map((i) => i.key))) {
        await pool.query("DELETE FROM public.photo_assets WHERE id = ANY($1::uuid[])", [items.map((i) => i.id)]);
        removed += items.length;
      }
    }
    return removed;
  }

  const db = getSqliteDb();
  if (!db) return 0;
  try {
    const rows = db
      .prepare(
        `SELECT a.id, a.bucket, a.storage_key FROM photo_assets a JOIN photos p ON p.id = a.photo_id
         WHERE p.instagram_media_id = ? AND a.asset_kind IN ('display', 'thumbnail', 'aligned')`
      )
      .all(mediaId) as Array<{ id: string; bucket: string; storage_key: string }>;
    const bucketsRoot = path.resolve(resolveDataDir(), "buckets");
    for (const r of rows) {
      const full = path.resolve(bucketsRoot, r.bucket, r.storage_key);
      if (full.startsWith(bucketsRoot + path.sep) && fs.existsSync(full)) fs.unlinkSync(full);
      db.prepare("DELETE FROM photo_assets WHERE id = ?").run(r.id);
    }
    return rows.length;
  } finally {
    db.close();
  }
}

/**
 * Rebuild a published photo's display and thumbnail copies on the hosted site (sharp,
 * metadata stripped), so re-publishing a photo shows it again without waiting for the
 * archive engine on the owner's computer. The aligned copy still comes from the engine.
 * Only Postgres + Supabase Storage is handled here; other setups return 0.
 */
export async function restorePublicCopies(mediaId: string): Promise<number> {
  const pool = getPgPool();
  if (!pool || r2Configured() || !supabaseStorageConfig()) return 0;
  const { rows } = await pool.query(
    `SELECT p.id, p.publication_status, p.verification_status,
            ARRAY(SELECT a.asset_kind FROM public.photo_assets a WHERE a.photo_id = p.id) AS kinds
       FROM public.photos p WHERE p.instagram_media_id = $1`,
    [mediaId]
  );
  const photo = rows[0];
  if (!photo || photo.publication_status !== "published" || photo.verification_status !== "verified") return 0;
  const have = new Set<string>((photo.kinds as string[] | null) ?? []);
  if (have.has("display") && have.has("thumbnail")) return 0;
  const original = await readOriginalForAdmin(mediaId);
  if (!original) return 0;
  const { display, thumbnail } = await makePublicVariants(original.bytes);
  const shaOf = (b: Buffer) => crypto.createHash("sha256").update(b).digest("hex");
  const wanted = [
    { kind: "display", key: `display/${mediaId}.jpg`, v: display },
    { kind: "thumbnail", key: `thumb/${mediaId}.jpg`, v: thumbnail },
  ].filter((a) => !have.has(a.kind));
  for (const a of wanted) {
    const bytes = Buffer.from(a.v.bytes);
    await uploadSupabaseObject("public-photos", a.key, bytes, "image/jpeg");
    await pool.query(
      `INSERT INTO public.photo_assets (photo_id, asset_kind, bucket, storage_key, mime_type, width, height, byte_size, sha256, is_public)
       VALUES ($1, $2, 'public-photos', $3, 'image/jpeg', $4, $5, $6, $7, true)
       ON CONFLICT (bucket, storage_key) DO NOTHING`,
      [photo.id, a.kind, a.key, a.v.width, a.v.height, bytes.length, shaOf(bytes)]
    );
  }
  return wanted.length;
}

/** Is this public-photos/processed key a per-photo copy whose photo is not public? */
export async function isUnpublishedPhotoKey(bucket: string, key: string): Promise<boolean> {
  const m = /^(?:display|thumb|aligned)\/(.+)\.jpg$/.exec(key);
  if (!m || (bucket !== "public-photos" && bucket !== "processed")) return false;
  const mediaId = m[1];
  const pool = getPgPool();
  if (pool) {
    const { rows } = await pool.query(
      "SELECT publication_status, verification_status FROM public.photos WHERE instagram_media_id = $1",
      [mediaId]
    );
    const r = rows[0];
    return !r || r.publication_status !== "published" || r.verification_status !== "verified";
  }
  const db = getSqliteDb();
  if (!db) return false;
  try {
    const r = db
      .prepare("SELECT publication_status, verification_status FROM photos WHERE instagram_media_id = ?")
      .get(mediaId) as { publication_status: string; verification_status: string } | undefined;
    return !r || r.publication_status !== "published" || r.verification_status !== "verified";
  } finally {
    db.close();
  }
}

export async function createManualAdminPhoto(input: {
  dayNumber: number;
  captureDate: string;
  caption: string;
  imageBytes: Buffer;
  actor?: string;
}): Promise<{ id: string; instagramMediaId: string }> {
  const mediaId = `manual_${Date.now()}`;
  const sha = crypto.createHash("sha256").update(input.imageBytes).digest("hex");
  // Public copies are re-encoded without any metadata (GPS, device, EXIF), like imports.
  const { display, thumbnail } = await makePublicVariants(input.imageBytes);
  const shaOf = (b: Buffer) => crypto.createHash("sha256").update(b).digest("hex");
  const assets = [
    { kind: "original", bucket: "originals", key: `${mediaId}.jpg`, bytes: input.imageBytes, w: null, h: null, pub: false },
    { kind: "display", bucket: "public-photos", key: `display/${mediaId}.jpg`, bytes: display.bytes, w: display.width, h: display.height, pub: true },
    { kind: "thumbnail", bucket: "public-photos", key: `thumb/${mediaId}.jpg`, bytes: thumbnail.bytes, w: thumbnail.width, h: thumbnail.height, pub: true },
  ] as const;
  const reason = "Manual admin upload: day and date entered by the owner";
  const actor = input.actor || "owner";

  const pool = getPgPool();
  if (pool) {
    if (r2Configured()) {
      throw new Error(
        "Manual upload on the hosted site writes to Supabase Storage, but R2 is configured. Add the photo with the archive engine instead."
      );
    }
    await Promise.all(assets.map((a) => uploadSupabaseObject(a.bucket, a.key, Buffer.from(a.bytes), "image/jpeg")));
    const client = await pool.connect();
    try {
      await client.query("BEGIN");
      const { rows } = await client.query(
        `
        INSERT INTO public.photos (
          instagram_media_id, day_number, capture_date, caption_date,
          timestamp_provenance, original_caption, parsing_status, parsing_confidence,
          source_filename, sha256, verification_status, publication_status
        ) VALUES ($1, $2, $3, $3, 'manual_admin_upload', $4, 'manual', 1.0, $5, $6, 'verified', 'published')
        RETURNING id
      `,
        [mediaId, input.dayNumber, input.captureDate, input.caption, `manual/${mediaId}.jpg`, sha]
      );
      const id = String(rows[0].id);
      for (const a of assets) {
        await client.query(
          `INSERT INTO public.photo_assets (photo_id, asset_kind, bucket, storage_key, mime_type, width, height, byte_size, sha256, is_public)
           VALUES ($1, $2, $3, $4, 'image/jpeg', $5, $6, $7, $8, $9)`,
          [id, a.kind, a.bucket, a.key, a.w, a.h, a.bytes.length, shaOf(Buffer.from(a.bytes)), a.pub]
        );
      }
      await client.query(
        `INSERT INTO public.photo_metadata (photo_id, camera_metadata, private_metadata, has_binary_exif)
         VALUES ($1, '{"Source type":"MANUAL"}'::jsonb, '{}'::jsonb, false)`,
        [id]
      );
      // An override keeps the owner's day/date when chronology is recalculated.
      await client.query(
        `INSERT INTO public.date_overrides (photo_id, instagram_media_id, corrected_day_number, corrected_capture_date, reason, resolved_by, active)
         VALUES ($1, $2, $3, $4, $5, $6, true)`,
        [id, mediaId, input.dayNumber, input.captureDate, reason, actor]
      );
      await client.query(
        `INSERT INTO public.audit_logs (actor, action, entity_type, entity_id, after_state)
         VALUES ($1, 'manual_photo_add', 'photos', $2, $3)`,
        [actor, id, JSON.stringify({ mediaId, dayNumber: input.dayNumber, captureDate: input.captureDate })]
      );
      await client.query("COMMIT");
      return { id, instagramMediaId: mediaId };
    } catch (e) {
      await client.query("ROLLBACK");
      throw e;
    } finally {
      client.release();
    }
  }

  const db = getSqliteDb();
  if (!db) {
    throw new Error("Archive database not initialized");
  }
  const dataDir = resolveDataDir();
  const id = crypto.randomUUID();
  const now = new Date().toISOString();

  for (const a of assets) {
    const target = path.join(dataDir, "buckets", a.bucket, a.key);
    fs.mkdirSync(path.dirname(target), { recursive: true });
    fs.writeFileSync(target, a.bytes);
  }

  try {
    db.exec("BEGIN IMMEDIATE;");
    db.prepare(
      `
      INSERT INTO photos (
        id, instagram_media_id, day_number, capture_date, caption_date,
        published_at_raw, timestamp_provenance, original_caption,
        parsing_status, parsing_confidence, parser_version,
        source_filename, sha256, verification_status, publication_status,
        created_at, updated_at
      ) VALUES (?, ?, ?, ?, ?, NULL, 'manual_admin_upload', ?, 'manual', 1.0, '1.0.0', ?, ?, 'verified', 'published', ?, ?)
    `
    ).run(id, mediaId, input.dayNumber, input.captureDate, input.captureDate, input.caption, `manual/${mediaId}.jpg`, sha, now, now);

    const insertAsset = db.prepare(
      `
      INSERT INTO photo_assets (
        id, photo_id, asset_kind, bucket, storage_key, mime_type,
        width, height, byte_size, sha256, is_public, metadata, created_at
      ) VALUES (?, ?, ?, ?, ?, 'image/jpeg', ?, ?, ?, ?, ?, '{}', ?)
    `
    );
    for (const a of assets) {
      insertAsset.run(crypto.randomUUID(), id, a.kind, a.bucket, a.key, a.w, a.h, a.bytes.length, shaOf(Buffer.from(a.bytes)), a.pub ? 1 : 0, now);
    }

    db.prepare(
      `
      INSERT INTO photo_metadata (id, photo_id, camera_metadata, private_metadata, has_binary_exif, created_at, updated_at)
      VALUES (?, ?, '{"Source type":"MANUAL"}', '{}', 0, ?, ?)
    `
    ).run(crypto.randomUUID(), id, now, now);

    db.prepare(
      `
      INSERT INTO date_overrides (
        id, photo_id, instagram_media_id, original_day_number, original_capture_date,
        corrected_day_number, corrected_capture_date, corrected_caption, reason, resolved_by, active, created_at, updated_at
      ) VALUES (?, ?, ?, NULL, NULL, ?, ?, NULL, ?, ?, 1, ?, ?)
    `
    ).run(crypto.randomUUID(), id, mediaId, input.dayNumber, input.captureDate, reason, actor, now, now);

    db.prepare(
      `
      INSERT INTO audit_logs (id, actor, action, entity_type, entity_id, before_state, after_state, metadata, created_at)
      VALUES (?, ?, 'manual_photo_add', 'photos', ?, NULL, ?, '{}', ?)
    `
    ).run(crypto.randomUUID(), actor, id, JSON.stringify({ mediaId, dayNumber: input.dayNumber, captureDate: input.captureDate }), now);
    db.exec("COMMIT;");
    return { id, instagramMediaId: mediaId };
  } catch (err) {
    db.exec("ROLLBACK;");
    throw err;
  } finally {
    db.close();
  }
}

export async function enqueueAdminJob(jobType: string, payload: Record<string, unknown>, actor = "owner"): Promise<string | null> {
  const pool = getPgPool();
  if (pool) {
    const { rows } = await pool.query(
      `INSERT INTO public.processing_jobs (job_type, status, payload) VALUES ($1, 'pending', $2) RETURNING id`,
      [jobType, JSON.stringify(payload)]
    );
    const id = String(rows[0].id);
    await pool.query(
      `INSERT INTO public.audit_logs (actor, action, entity_type, entity_id, after_state) VALUES ($1, 'enqueue_job', 'processing_jobs', $2, $3)`,
      [actor, id, JSON.stringify({ jobType, payload })]
    );
    return id;
  }

  const db = getSqliteDb();
  if (!db) return null;
  const id = crypto.randomUUID();
  const now = new Date().toISOString();
  try {
    db.exec("BEGIN IMMEDIATE;");
    db.prepare(
      `
      INSERT INTO processing_jobs (id, job_type, status, payload, attempts, max_attempts, created_at, updated_at)
      VALUES (?, ?, 'pending', ?, 0, 3, ?, ?)
    `
    ).run(id, jobType, JSON.stringify(payload), now, now);
    db.prepare(
      `
      INSERT INTO audit_logs (id, actor, action, entity_type, entity_id, before_state, after_state, metadata, created_at)
      VALUES (?, ?, 'enqueue_job', 'processing_jobs', ?, NULL, ?, '{}', ?)
    `
    ).run(crypto.randomUUID(), actor, id, JSON.stringify({ jobType, payload }), now);
    db.exec("COMMIT;");
    return id;
  } catch (err) {
    db.exec("ROLLBACK;");
    throw err;
  } finally {
    db.close();
  }
}
