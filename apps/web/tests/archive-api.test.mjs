import assert from "node:assert/strict";
import { spawn } from "node:child_process";
import fs from "node:fs";
import { createRequire } from "node:module";
import os from "node:os";
import path from "node:path";
import test from "node:test";
import { buildFixtureArchive, FILM_BYTES, FIXTURE_DAYS, HIDDEN } from "./fixture-archive.mjs";

const WEB_ROOT = path.resolve(import.meta.dirname, "..");
const REPO_ROOT = path.resolve(WEB_ROOT, "..", "..");
const SCHEMA = path.join(REPO_ROOT, "services", "archive-engine", "storage", "sqlite_schema.sql");
const DATA_DIR = fs.mkdtempSync(path.join(os.tmpdir(), "sameface-web-test-"));
const PORT = 3199;
const BASE_URL = `http://127.0.0.1:${PORT}`;
const PASS = "test-admin-passphrase";

// `next` may be hoisted to the workspace root node_modules; resolve it like Node does.
const require = createRequire(path.join(WEB_ROOT, "package.json"));
const NEXT_BIN = path.join(path.dirname(require.resolve("next/package.json")), "dist", "bin", "next");

let serverProc;
let serverLog = "";

async function waitForServer(url, timeoutMs = 30000) {
  const start = Date.now();
  while (Date.now() - start < timeoutMs) {
    try {
      const res = await fetch(url);
      if (res.status < 500) return;
    } catch {
      // retry
    }
    await new Promise((r) => setTimeout(r, 300));
  }
  throw new Error(`Server did not respond at ${url} within ${timeoutMs}ms\n${serverLog.slice(-2000)}`);
}

async function login(ip = "10.0.0.1") {
  const res = await fetch(`${BASE_URL}/api/admin/auth/login`, {
    method: "POST",
    headers: { "Content-Type": "application/json", "X-Forwarded-For": ip },
    body: JSON.stringify({ passphrase: PASS }),
  });
  assert.equal(res.status, 200);
  return res.headers.get("set-cookie").split(";")[0];
}

test.before(async () => {
  if (!fs.existsSync(path.join(WEB_ROOT, ".next", "BUILD_ID"))) {
    throw new Error("Run `npm run build` before `npm test` (the tests start the production server).");
  }
  buildFixtureArchive(DATA_DIR, SCHEMA);
  const env = { ...process.env, ARCHIVE_DATA_DIR: DATA_DIR, ADMIN_PASSPHRASE: PASS, ADMIN_SESSION_SECRET: "test-session-secret-0123456789abcdef",
    // Hide any archive engine installed on this machine so admin edits take the "queue a job" path.
    ARCHIVE_ENGINE_DIR: path.join(DATA_DIR, "no-engine-here") };
  for (const k of ["DATABASE_URL", "NEXT_PUBLIC_SUPABASE_URL", "SUPABASE_SERVICE_ROLE_KEY", "VERCEL", "R2_PUBLIC_BASE_URL"]) delete env[k];
  serverProc = spawn(process.execPath, [NEXT_BIN, "start", "-p", String(PORT), "-H", "127.0.0.1"], {
    cwd: WEB_ROOT,
    env,
    stdio: "pipe",
  });
  serverProc.stdout.on("data", (d) => (serverLog += d));
  serverProc.stderr.on("data", (d) => (serverLog += d));
  await waitForServer(`${BASE_URL}/api/public/stats`);
});

test.after(() => {
  if (serverProc && !serverProc.killed) serverProc.kill("SIGTERM");
  fs.rmSync(DATA_DIR, { recursive: true, force: true });
});

test("public archive lists only published verified photos, ordered, without private metadata", async () => {
  const res = await fetch(`${BASE_URL}/api/public/archive`);
  assert.equal(res.status, 200);
  const body = await res.json();
  assert.deepEqual(body.photos.map((p) => p.dayNumber), FIXTURE_DAYS.map((d) => d.day));
  assert.ok(!body.photos.some((p) => p.instagramMediaId === HIDDEN.mediaId));
  const d4 = body.photos.find((p) => p.dayNumber === 4);
  assert.equal(d4.caption, "Day 4, January 4 (fixed).");
  assert.equal(d4.captureDate, "2026-01-04");
  assert.ok(d4.displayUrl.endsWith("/display/fx_day4.jpg"));
  assert.equal(JSON.stringify(body).includes("SECRET-DEVICE-ID"), false);
  assert.match(res.headers.get("cache-control") || "", /s-maxage=60/);
});

test("day API returns neighbours across gaps and 404 for hidden days", async () => {
  const day2 = await (await fetch(`${BASE_URL}/api/public/day/2`)).json();
  assert.equal(day2.previousDay, 1);
  assert.equal(day2.nextDay, 4); // Day 3 is hidden
  assert.equal(day2.photo.captureDate, "2026-01-02");
  assert.equal((await fetch(`${BASE_URL}/api/public/day/3`)).status, 404);
  assert.equal((await fetch(`${BASE_URL}/api/public/day/0`)).status, 400);
});

test("public pages render 200 without leaking private metadata", async () => {
  for (const route of ["/", "/archive", "/timeline", "/compare", "/evolution", "/wall", "/editions/2026", "/about", "/archive/day/2"]) {
    const res = await fetch(`${BASE_URL}${route}`);
    assert.equal(res.status, 200, `Expected 200 on ${route}`);
    const html = await res.text();
    assert.ok(html.includes("SAME.FACE.EVERYDAY"), `Expected brand title on ${route}`);
    assert.equal(html.includes("SECRET-DEVICE-ID"), false, `Device ID leaked on ${route}`);
  }
  const html = await (await fetch(`${BASE_URL}/archive/day/2`)).text();
  assert.ok(html.includes("<title>Day 2 (2026-01-02) | SAME.FACE.EVERYDAY</title>"));
});

test("media route: originals 403, hidden photo copies 404, ranges validated", async () => {
  assert.equal((await fetch(`${BASE_URL}/api/media/originals/fx_day1.jpg`)).status, 403);
  assert.equal((await fetch(`${BASE_URL}/api/media/public-photos/display/fx_day1.jpg`)).status, 200);
  assert.equal((await fetch(`${BASE_URL}/api/media/public-photos/display/${HIDDEN.mediaId}.jpg`)).status, 404);

  const ok = await fetch(`${BASE_URL}/api/media/films/2026-chronological.mp4`, { headers: { Range: "bytes=0-1023" } });
  assert.equal(ok.status, 206);
  assert.equal(ok.headers.get("content-range"), `bytes 0-1023/${FILM_BYTES}`);
  const suffix = await fetch(`${BASE_URL}/api/media/films/2026-chronological.mp4`, { headers: { Range: "bytes=-100" } });
  assert.equal(suffix.status, 206);
  assert.equal((await suffix.arrayBuffer()).byteLength, 100);
  for (const bad of ["bytes=500-10", `bytes=${FILM_BYTES}-`, "bytes=-"]) {
    const res = await fetch(`${BASE_URL}/api/media/films/2026-chronological.mp4`, { headers: { Range: bad } });
    assert.equal(res.status, 416, `Expected 416 for ${bad}`);
  }
});

test("admin API enforces auth and reports capabilities", async () => {
  assert.equal((await fetch(`${BASE_URL}/api/admin/overview`)).status, 401);
  const cookie = await login();
  const payload = await (await fetch(`${BASE_URL}/api/admin/overview`, { headers: { Cookie: cookie } })).json();
  assert.ok("stats" in payload && "storageUsage" in payload && "backupStatus" in payload);
  assert.deepEqual(payload.capabilities, { serverless: false, backend: "local" });
  const hidden = payload.photos.find((p) => p.instagramMediaId === HIDDEN.mediaId);
  assert.ok(hidden);

  const unauthImport = await fetch(`${BASE_URL}/api/admin/imports`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ stagedPath: "C:/invalid/path.zip" }),
  });
  assert.equal(unauthImport.status, 401);
  const badStage = await fetch(`${BASE_URL}/api/admin/imports`, {
    method: "POST",
    headers: { "Content-Type": "application/json", Cookie: cookie },
    body: JSON.stringify({ stagedPath: "C:/Windows/System32/bad.zip" }),
  });
  assert.equal(badStage.status, 400);
  const missing = await fetch(`${BASE_URL}/api/admin/photos/nonexistent_media_id`, {
    method: "PATCH",
    headers: { "Content-Type": "application/json", Cookie: cookie },
    body: JSON.stringify({ dayNumber: 1, reason: "test" }),
  });
  assert.equal(missing.status, 404);

  // Admin can preview a private original; the public cannot.
  assert.equal((await fetch(`${BASE_URL}/api/admin/original/fx_day1`)).status, 401);
  assert.equal((await fetch(`${BASE_URL}/api/admin/original/fx_day1`, { headers: { Cookie: cookie } })).status, 200);
});

test("hiding a photo removes its public copies and keeps its verification status", async () => {
  const cookie = await login("10.0.0.2");
  const res = await fetch(`${BASE_URL}/api/admin/photos/fx_day1`, {
    method: "PATCH",
    headers: { "Content-Type": "application/json", Cookie: cookie },
    body: JSON.stringify({ publicationStatus: "hidden" }),
  });
  assert.equal(res.status, 200);
  const body = await res.json();
  assert.equal(body.followUp.publicCopiesRemoved, 2);
  assert.ok(body.followUp.queuedJobId, "recalculation is queued when the engine is not installed");
  assert.equal(fs.existsSync(path.join(DATA_DIR, "buckets", "public-photos", "display", "fx_day1.jpg")), false);
  assert.equal(fs.existsSync(path.join(DATA_DIR, "buckets", "originals", "fx_day1.jpg")), true);

  const overview = await (await fetch(`${BASE_URL}/api/admin/overview`, { headers: { Cookie: cookie } })).json();
  const p = overview.photos.find((x) => x.instagramMediaId === "fx_day1");
  assert.equal(p.publicationStatus, "hidden");
  assert.equal(p.verificationStatus, "verified");
  assert.ok(p.displayUrl.startsWith("/api/admin/original/"));
  const archive = await (await fetch(`${BASE_URL}/api/public/archive`)).json();
  assert.ok(!archive.photos.some((x) => x.instagramMediaId === "fx_day1"));
});

test("manual upload strips EXIF and resizes public copies", async () => {
  const sharp = (await import("sharp")).default;
  const withExif = await sharp({ create: { width: 2400, height: 1800, channels: 3, background: "#884422" } })
    .withExif({ IFD0: { Make: "SecretPhoneMaker", Model: "GPS-Model-X" } })
    .jpeg()
    .toBuffer();
  assert.ok(withExif.includes(Buffer.from("SecretPhoneMaker")));

  const cookie = await login("10.0.0.3");
  const form = new FormData();
  form.append("dayNumber", "5");
  form.append("captureDate", "2026-01-05");
  form.append("caption", "Day 5, January 5.");
  form.append("file", new Blob([withExif], { type: "image/jpeg" }), "phone.jpg");
  const res = await fetch(`${BASE_URL}/api/admin/photos`, { method: "POST", headers: { Cookie: cookie }, body: form });
  assert.equal(res.status, 201);
  const { instagramMediaId } = await res.json();

  const display = fs.readFileSync(path.join(DATA_DIR, "buckets", "public-photos", "display", `${instagramMediaId}.jpg`));
  const thumb = fs.readFileSync(path.join(DATA_DIR, "buckets", "public-photos", "thumb", `${instagramMediaId}.jpg`));
  for (const buf of [display, thumb]) {
    assert.equal(buf.includes(Buffer.from("SecretPhoneMaker")), false);
    assert.equal(buf.includes(Buffer.from("Exif\0\0")), false);
  }
  const meta = await sharp(display).metadata();
  assert.equal(Math.max(meta.width, meta.height), 1600);
  assert.equal(Math.max((await sharp(thumb).metadata()).width, 0), 480);

  const day5 = await (await fetch(`${BASE_URL}/api/public/day/5`)).json();
  assert.equal(day5.photo.instagramMediaId, instagramMediaId);
});

test("admin login is rate limited after repeated failures", async () => {
  const ip = "10.9.9.9";
  for (let i = 0; i < 5; i++) {
    const r = await fetch(`${BASE_URL}/api/admin/auth/login`, {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-Forwarded-For": ip },
      body: JSON.stringify({ passphrase: "wrong" }),
    });
    assert.equal(r.status, 401);
  }
  const blocked = await fetch(`${BASE_URL}/api/admin/auth/login`, {
    method: "POST",
    headers: { "Content-Type": "application/json", "X-Forwarded-For": ip },
    body: JSON.stringify({ passphrase: PASS }),
  });
  assert.equal(blocked.status, 429);
  assert.ok(Number(blocked.headers.get("retry-after")) > 0);
});
