import fs from "node:fs";
import path from "node:path";
import { NextRequest, NextResponse } from "next/server";
import { isUnpublishedPhotoKey, resolveDataDir } from "@/lib/archive-store";

const PUBLIC_BUCKETS = new Set(["public-photos", "processed", "films", "contact-sheets"]);

const MIME_MAP: Record<string, string> = {
  ".jpg": "image/jpeg",
  ".jpeg": "image/jpeg",
  ".png": "image/png",
  ".webp": "image/webp",
  ".mp4": "video/mp4",
  ".webm": "video/webm",
};

export async function GET(
  req: NextRequest,
  context: { params: Promise<{ bucket: string; key: string[] }> }
) {
  const { bucket, key } = await context.params;
  if (!PUBLIC_BUCKETS.has(bucket)) {
    return NextResponse.json({ error: "Access denied for private bucket" }, { status: 403 });
  }

  const relKey = key.join("/");
  if (!relKey || relKey.includes("..")) {
    return NextResponse.json({ error: "Invalid asset key" }, { status: 400 });
  }

  // Copies of hidden, pending or unverified photos are never served, even by direct URL.
  if (await isUnpublishedPhotoKey(bucket, relKey)) {
    return NextResponse.json({ error: "Asset not found" }, { status: 404 });
  }

  const bucketRoot = path.resolve(resolveDataDir(), "buckets", bucket);
  const fullPath = path.resolve(bucketRoot, relKey);
  if (!fullPath.startsWith(bucketRoot + path.sep)) {
    return NextResponse.json({ error: "Invalid asset key" }, { status: 400 });
  }
  if (!fs.existsSync(fullPath)) {
    const supabaseUrl = process.env.NEXT_PUBLIC_SUPABASE_URL?.replace(/\/+$/, "");
    if (supabaseUrl) {
      return NextResponse.redirect(`${supabaseUrl}/storage/v1/object/public/${bucket}/${relKey}`, 307);
    }
    return NextResponse.json({ error: "Asset not found" }, { status: 404 });
  }

  const stat = fs.statSync(fullPath);
  const ext = path.extname(fullPath).toLowerCase();
  const contentType = MIME_MAP[ext] ?? "application/octet-stream";

  const range = req.headers.get("range");
  if (range && stat.size > 0) {
    const parsed = parseByteRange(range, stat.size);
    if (parsed === "unsatisfiable") {
      return new NextResponse(null, {
        status: 416,
        headers: { "Content-Range": `bytes */${stat.size}`, "Accept-Ranges": "bytes" },
      });
    }
    if (parsed) {
      const { start, end } = parsed;
      const chunkSize = end - start + 1;
      const fd = fs.openSync(fullPath, "r");
      const buffer = Buffer.alloc(chunkSize);
      try {
        fs.readSync(fd, buffer, 0, chunkSize, start);
      } finally {
        fs.closeSync(fd);
      }
      return new NextResponse(buffer, {
        status: 206,
        headers: {
          "Content-Type": contentType,
          "Content-Range": `bytes ${start}-${end}/${stat.size}`,
          "Accept-Ranges": "bytes",
          "Content-Length": String(chunkSize),
          "Cache-Control": "public, max-age=3600",
        },
      });
    }
  }

  const data = fs.readFileSync(fullPath);
  return new NextResponse(data, {
    status: 200,
    headers: {
      "Content-Type": contentType,
      "Content-Length": String(data.length),
      "Accept-Ranges": "bytes",
      "Cache-Control": "public, max-age=3600",
    },
  });
}

/**
 * Parse a single "bytes=start-end" range. Returns null to ignore the header (serve the
 * whole file), or "unsatisfiable" for a range that cannot be served (416).
 */
function parseByteRange(header: string, size: number): { start: number; end: number } | "unsatisfiable" | null {
  const match = /^bytes=(\d*)-(\d*)$/.exec(header.trim());
  if (!match) return null;
  const [, rawStart, rawEnd] = match;
  if (!rawStart && !rawEnd) return "unsatisfiable";
  let start: number;
  let end: number;
  if (!rawStart) {
    // Suffix range: the last N bytes.
    const suffix = Number(rawEnd);
    if (!Number.isSafeInteger(suffix) || suffix === 0) return "unsatisfiable";
    start = Math.max(0, size - suffix);
    end = size - 1;
  } else {
    start = Number(rawStart);
    end = rawEnd ? Math.min(Number(rawEnd), size - 1) : size - 1;
  }
  if (!Number.isSafeInteger(start) || !Number.isSafeInteger(end) || start >= size || start > end) {
    return "unsatisfiable";
  }
  return { start, end };
}
