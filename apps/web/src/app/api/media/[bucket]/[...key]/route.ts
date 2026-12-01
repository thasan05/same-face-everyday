import fs from "node:fs";
import path from "node:path";
import { NextRequest, NextResponse } from "next/server";
import { resolveDataDir } from "@/lib/archive-store";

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
    const match = /^bytes=(\d*)-(\d*)$/.exec(range);
    if (match) {
      const start = match[1] ? Number(match[1]) : 0;
      const end = match[2] ? Math.min(Number(match[2]), stat.size - 1) : stat.size - 1;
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
