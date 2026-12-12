import { NextRequest, NextResponse } from "next/server";
import {
  ADMIN_COOKIE_MAX_AGE,
  ADMIN_COOKIE_NAME,
  clearLoginFailures,
  loginRetryAfterSeconds,
  recordLoginFailure,
  signSessionToken,
  verifyPassphrase,
} from "@/lib/admin-auth";

function clientKey(req: NextRequest): string {
  const fwd = req.headers.get("x-forwarded-for");
  return (fwd ? fwd.split(",")[0] : req.headers.get("x-real-ip") || "local").trim();
}

export async function POST(req: NextRequest) {
  const key = clientKey(req);
  const retryAfter = loginRetryAfterSeconds(key);
  if (retryAfter > 0) {
    return NextResponse.json(
      { error: `Too many failed attempts. Try again in ${Math.ceil(retryAfter / 60)} minute(s).` },
      { status: 429, headers: { "Retry-After": String(retryAfter) } }
    );
  }
  try {
    const body = (await req.json()) as { passphrase?: string };
    if (!body.passphrase || !verifyPassphrase(body.passphrase)) {
      recordLoginFailure(key);
      return NextResponse.json({ error: "Invalid passphrase" }, { status: 401 });
    }
    clearLoginFailures(key);
    const token = signSessionToken("owner");
    const isHttps =
      req.nextUrl.protocol === "https:" || req.headers.get("x-forwarded-proto") === "https";
    const res = NextResponse.json({ ok: true, actor: "owner" });
    res.cookies.set(ADMIN_COOKIE_NAME, token, {
      httpOnly: true,
      sameSite: "lax",
      secure: isHttps,
      path: "/",
      maxAge: ADMIN_COOKIE_MAX_AGE,
    });
    return res;
  } catch (err) {
    return NextResponse.json(
      { error: err instanceof Error ? err.message : "Authentication failed" },
      { status: 500 }
    );
  }
}
