import crypto from "node:crypto";
import { cookies } from "next/headers";
import { NextResponse } from "next/server";

const COOKIE_NAME = "sameface_admin_session";
const SESSION_TTL_SECONDS = 60 * 60 * 12; // 12 hours

/**
 * Built-in development secrets are allowed only for `next dev`. Any production build
 * (`next start`, Vercel, Docker) must set ADMIN_PASSPHRASE and ADMIN_SESSION_SECRET.
 */
function isStrictHostedEnv(): boolean {
  return Boolean(
    process.env.VERCEL ||
      process.env.REQUIRE_ADMIN_SECRETS === "true" ||
      process.env.NODE_ENV === "production"
  );
}

// ---- Login rate limiting (per client IP, in memory per server instance)
const LOGIN_WINDOW_MS = 15 * 60 * 1000;
const LOGIN_MAX_FAILURES = 5;
const loginFailures = new Map<string, { count: number; firstAt: number }>();

export function loginRetryAfterSeconds(clientKey: string): number {
  const entry = loginFailures.get(clientKey);
  if (!entry) return 0;
  const elapsed = Date.now() - entry.firstAt;
  if (elapsed > LOGIN_WINDOW_MS) {
    loginFailures.delete(clientKey);
    return 0;
  }
  return entry.count >= LOGIN_MAX_FAILURES ? Math.ceil((LOGIN_WINDOW_MS - elapsed) / 1000) : 0;
}

export function recordLoginFailure(clientKey: string): void {
  const now = Date.now();
  const entry = loginFailures.get(clientKey);
  if (!entry || now - entry.firstAt > LOGIN_WINDOW_MS) {
    loginFailures.set(clientKey, { count: 1, firstAt: now });
  } else {
    entry.count += 1;
  }
  if (loginFailures.size > 10_000) {
    for (const [k, v] of loginFailures) {
      if (now - v.firstAt > LOGIN_WINDOW_MS) loginFailures.delete(k);
    }
  }
}

export function clearLoginFailures(clientKey: string): void {
  loginFailures.delete(clientKey);
}

function getSessionSecret(): string | null {
  if (process.env.ADMIN_SESSION_SECRET) {
    return process.env.ADMIN_SESSION_SECRET;
  }
  if (!isStrictHostedEnv()) {
    return "local-dev-session-secret-change-in-prod";
  }
  return null;
}

export function verifyPassphrase(candidate: string): boolean {
  const configured = process.env.ADMIN_PASSPHRASE;
  if (configured) {
    const a = Buffer.from(candidate);
    const b = Buffer.from(configured);
    return a.length === b.length && crypto.timingSafeEqual(a, b);
  }
  if (!isStrictHostedEnv()) {
    const devPass = "sameface-admin";
    const a = Buffer.from(candidate);
    const b = Buffer.from(devPass);
    return a.length === b.length && crypto.timingSafeEqual(a, b);
  }
  return false;
}

export function signSessionToken(actor = "owner"): string {
  const secret = getSessionSecret();
  if (!secret) {
    throw new Error("ADMIN_SESSION_SECRET is required in production");
  }
  const exp = Math.floor(Date.now() / 1000) + SESSION_TTL_SECONDS;
  const payload = Buffer.from(JSON.stringify({ actor, exp })).toString("base64url");
  const sig = crypto.createHmac("sha256", secret).update(payload).digest("base64url");
  return `${payload}.${sig}`;
}

export function verifySessionToken(token: string | undefined | null): { actor: string } | null {
  if (!token) return null;
  const secret = getSessionSecret();
  if (!secret) return null;
  const parts = token.split(".");
  if (parts.length !== 2) return null;
  const [payload, sig] = parts;
  const expected = crypto.createHmac("sha256", secret).update(payload).digest("base64url");
  const sigBuf = Buffer.from(sig);
  const expBuf = Buffer.from(expected);
  if (sigBuf.length !== expBuf.length || !crypto.timingSafeEqual(sigBuf, expBuf)) {
    return null;
  }
  try {
    const decoded = JSON.parse(Buffer.from(payload, "base64url").toString("utf-8")) as {
      actor: string;
      exp: number;
    };
    if (!decoded.exp || decoded.exp < Math.floor(Date.now() / 1000)) {
      return null;
    }
    return { actor: decoded.actor || "owner" };
  } catch {
    return null;
  }
}

export async function getAdminSession(): Promise<{ actor: string } | null> {
  const store = await cookies();
  return verifySessionToken(store.get(COOKIE_NAME)?.value);
}

export async function requireAdminSession(): Promise<{ actor: string } | NextResponse> {
  const session = await getAdminSession();
  if (!session) {
    return NextResponse.json({ error: "Unauthorized: admin session required" }, { status: 401 });
  }
  return session;
}

export const ADMIN_COOKIE_NAME = COOKIE_NAME;
export const ADMIN_COOKIE_MAX_AGE = SESSION_TTL_SECONDS;
