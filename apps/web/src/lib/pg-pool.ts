import { Pool } from "pg";

let pgPool: Pool | null = null;

export function getPgPool(): Pool | null {
  const url = process.env.DATABASE_URL;
  if (!url) return null;
  if (!pgPool) {
    pgPool = new Pool({
      connectionString: url,
      max: process.env.VERCEL ? 5 : 10,
      idleTimeoutMillis: 30_000,
      ssl: url.includes("supabase.") ? { rejectUnauthorized: false } : undefined,
    });
  }
  return pgPool;
}
