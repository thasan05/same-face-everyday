import assert from "node:assert/strict";
import { spawn } from "node:child_process";
import fs from "node:fs";
import path from "node:path";
import test from "node:test";

const WEB_ROOT = path.resolve(import.meta.dirname, "..");
const REPO_ROOT = path.resolve(WEB_ROOT, "..", "..");
const DATA_DIR = path.join(REPO_ROOT, "data");
const PORT = 3199;
const BASE_URL = `http://127.0.0.1:${PORT}`;

let serverProc;

async function waitForServer(url, timeoutMs = 20000) {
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
  throw new Error(`Server did not respond at ${url} within ${timeoutMs}ms`);
}

test.before(async () => {
  const nextBin = path.join(WEB_ROOT, "node_modules", "next", "dist", "bin", "next");
  serverProc = spawn(process.execPath, [nextBin, "start", "-p", String(PORT), "-H", "127.0.0.1"], {
    cwd: WEB_ROOT,
    env: {
      ...process.env,
      ARCHIVE_DATA_DIR: DATA_DIR,
      ADMIN_PASSPHRASE: "test-admin-passphrase",
      ADMIN_SESSION_SECRET: "test-session-secret-0123456789abcdef",
    },
    stdio: "pipe",
  });
  await waitForServer(`${BASE_URL}/api/public/stats`);
});

test.after(() => {
  if (serverProc && !serverProc.killed) {
    serverProc.kill("SIGTERM");
  }
});

test("public archive API returns 326 ordered verified records without private metadata", async () => {
  const hasDb = fs.existsSync(path.join(DATA_DIR, "archive.db"));
  const res = await fetch(`${BASE_URL}/api/public/archive`);
  assert.equal(res.status, 200);
  const body = await res.json();
  if (!hasDb) {
    assert.equal(Array.isArray(body.photos), true);
    return;
  }

  assert.equal(body.count, 326);
  for (let i = 1; i < body.photos.length; i++) {
    assert.ok(body.photos[i].dayNumber > body.photos[i - 1].dayNumber, "Archive must be ordered by dayNumber");
  }

  const d276 = body.photos.find((p) => p.dayNumber === 276);
  const d288 = body.photos.find((p) => p.dayNumber === 288);
  const d298 = body.photos.find((p) => p.dayNumber === 298);
  assert.equal(d276.captureDate, "2026-10-03");
  assert.equal(d276.caption, "Day 276, September 03.");
  assert.equal(d288.captureDate, "2026-10-15");
  assert.equal(d298.captureDate, "2026-10-25");
  assert.equal(d298.caption, "Day 288, October 25.");
  assert.equal("Device ID" in d276.cameraMetadata, false);
});

test("public routes render 200 and individual day page handles prev/next", async () => {
  for (const route of ["/", "/archive", "/timeline", "/compare", "/evolution", "/wall", "/editions/2026", "/about"]) {
    const res = await fetch(`${BASE_URL}${route}`);
    assert.equal(res.status, 200, `Expected 200 on ${route}`);
    const html = await res.text();
    assert.ok(html.includes("SAME.FACE.EVERYDAY"), `Expected brand title on ${route}`);
    assert.equal(html.includes("39CFAB86-B7CB-4E60-8D3F-E58EF711C443"), false, `Device ID leaked on ${route}`);
  }

  if (fs.existsSync(path.join(DATA_DIR, "archive.db"))) {
    const resDay = await fetch(`${BASE_URL}/archive/day/326`);
    assert.equal(resDay.status, 200);
    const htmlDay = await resDay.text();
    assert.ok(htmlDay.includes("<title>Day 326 (2026-11-22) | SAME.FACE.EVERYDAY</title>"));
    assert.ok(htmlDay.includes("2026-11-22"));

    const resEdition = await fetch(`${BASE_URL}/editions/2026`);
    assert.equal(resEdition.status, 200);
    const htmlEdition = await resEdition.text();
    assert.ok(htmlEdition.includes("<title>2026 Annual Edition | SAME.FACE.EVERYDAY</title>"));
  }
});

test("private originals bucket rejects public access with 403 while public media and range video succeed", async () => {
  const privRes = await fetch(`${BASE_URL}/api/media/originals/17871978600658537.jpg`);
  assert.equal(privRes.status, 403);

  if (fs.existsSync(path.join(DATA_DIR, "buckets", "films", "2026-chronological.mp4"))) {
    const vidRes = await fetch(`${BASE_URL}/api/media/films/2026-chronological.mp4`, {
      headers: { Range: "bytes=0-1023" },
    });
    assert.equal(vidRes.status, 206);
  }
});

test("admin API enforces auth permissions and allows authenticated overview & settings access", async () => {
  const unauth = await fetch(`${BASE_URL}/api/admin/overview`);
  assert.equal(unauth.status, 401);

  const badLogin = await fetch(`${BASE_URL}/api/admin/auth/login`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ passphrase: "wrong" }),
  });
  assert.equal(badLogin.status, 401);

  const login = await fetch(`${BASE_URL}/api/admin/auth/login`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ passphrase: "test-admin-passphrase" }),
  });
  assert.equal(login.status, 200);
  const setCookie = login.headers.get("set-cookie");
  assert.ok(setCookie && setCookie.includes("sameface_admin_session="));

  const cookie = setCookie.split(";")[0];
  const authed = await fetch(`${BASE_URL}/api/admin/overview`, {
    headers: { Cookie: cookie },
  });
  assert.equal(authed.status, 200);
  const payload = await authed.json();
  assert.ok(
    "stats" in payload &&
      "storageUsage" in payload &&
      "settings" in payload &&
      "backupStatus" in payload &&
      "notificationChannel" in payload.settings
  );

  // Validate guarded write endpoints fail closed without corrupting data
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

  const missingPhotoPatch = await fetch(`${BASE_URL}/api/admin/photos/nonexistent_media_id`, {
    method: "PATCH",
    headers: { "Content-Type": "application/json", Cookie: cookie },
    body: JSON.stringify({ dayNumber: 1, reason: "test" }),
  });
  assert.equal(missingPhotoPatch.status, 404);
});
