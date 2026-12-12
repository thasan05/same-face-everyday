import { Pool, type PoolConfig } from "pg";

let pgPool: Pool | null = null;

/**
 * TLS for Postgres. When DATABASE_CA_CERT is set (the Supabase "SSL certificate", PEM text
 * or base64 of it) the server certificate is fully verified. Without it, Supabase
 * connections stay encrypted but unverified, as before, so existing deployments keep working.
 */
function sslConfig(url: string): PoolConfig["ssl"] {
  const caRaw = process.env.DATABASE_CA_CERT?.trim();
  if (caRaw) {
    const ca = caRaw.includes("BEGIN CERTIFICATE") ? caRaw.replace(/\\n/g, "\n") : Buffer.from(caRaw, "base64").toString("utf-8");
    return { ca, rejectUnauthorized: true };
  }
  if (url.includes("supabase.") || /sslmode=require/.test(url)) {
    return { rejectUnauthorized: false };
  }
  return undefined;
}

export function getPgPool(): Pool | null {
  const url = process.env.DATABASE_URL;
  if (!url) return null;
  if (!pgPool) {
    pgPool = new Pool({
      connectionString: url.replace(/([?&])sslmode=[^&]*&?/, "$1").replace(/[?&]$/, ""),
      max: process.env.VERCEL ? 5 : 10,
      idleTimeoutMillis: 30_000,
      ssl: sslConfig(url),
    });
  }
  return pgPool;
}
