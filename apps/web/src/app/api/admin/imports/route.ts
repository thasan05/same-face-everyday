import fs from "node:fs";
import path from "node:path";
import { NextRequest, NextResponse } from "next/server";
import { requireAdminSession } from "@/lib/admin-auth";
import { resolveDataDir } from "@/lib/archive-store";
import { runArchiveEngineCli } from "@/lib/engine-runner";
import { isServerlessRuntime, SERVERLESS_IMPORT_NOTE } from "@/lib/runtime";

export async function POST(req: NextRequest) {
  const auth = await requireAdminSession();
  if (auth instanceof NextResponse) return auth;
  if (isServerlessRuntime()) {
    return NextResponse.json({ error: SERVERLESS_IMPORT_NOTE }, { status: 501 });
  }

  const contentType = req.headers.get("content-type") || "";
  const dataDir = resolveDataDir();
  const uploadsDir = path.join(dataDir, "staging", "uploads");
  fs.mkdirSync(uploadsDir, { recursive: true });

  if (contentType.includes("multipart/form-data")) {
    const form = await req.formData();
    const action = String(form.get("action") || "preview");
    const file = form.get("file");
    if (!(file instanceof File) || file.size === 0) {
      return NextResponse.json({ error: "ZIP export file is required" }, { status: 400 });
    }
    const safeName = path.basename(file.name).replace(/[^a-zA-Z0-9._-]/g, "_");
    const targetPath = path.join(uploadsDir, `${Date.now()}_${safeName}`);
    const bytes = Buffer.from(await file.arrayBuffer());
    fs.writeFileSync(targetPath, bytes);

    try {
      if (action === "import") {
        const stdout = await runArchiveEngineCli(["import", targetPath], 180_000);
        return NextResponse.json({ ok: true, stagedPath: targetPath, result: JSON.parse(stdout) });
      }
      const stdout = await runArchiveEngineCli(["preview", targetPath], 60_000);
      return NextResponse.json({ ok: true, stagedPath: targetPath, preview: JSON.parse(stdout) });
    } catch (err) {
      return NextResponse.json(
        { error: err instanceof Error ? err.message : "Failed to inspect export" },
        { status: 500 }
      );
    }
  }

  const body = (await req.json()) as { stagedPath?: string };
  if (!body.stagedPath) {
    return NextResponse.json({ error: "stagedPath is required" }, { status: 400 });
  }
  const resolved = path.resolve(body.stagedPath);
  if (!resolved.startsWith(path.resolve(uploadsDir) + path.sep) || !fs.existsSync(resolved)) {
    return NextResponse.json({ error: "Staged export path invalid or missing" }, { status: 400 });
  }
  try {
    const stdout = await runArchiveEngineCli(["import", resolved], 180_000);
    return NextResponse.json({ ok: true, result: JSON.parse(stdout) });
  } catch (err) {
    return NextResponse.json(
      { error: err instanceof Error ? err.message : "Failed to run import" },
      { status: 500 }
    );
  }
}
