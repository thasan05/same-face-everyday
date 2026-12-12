/**
 * Where the web app is running decides what admin actions can do directly.
 *
 * On Vercel (serverless) there is no Python, the disk is read-only and request bodies are
 * capped at 4.5 MB. Admin edits that only touch the database and Supabase Storage happen
 * right away; work that needs the Python archive engine (chronology recalculation, face
 * alignment, collages, films, Drive collection, ZIP imports) is put in the processing_jobs
 * queue in Postgres and done the next time the archive engine runs on the owner's computer
 * (`npm run archive` or the scheduled task from scripts/windows).
 */
export function isServerlessRuntime(): boolean {
  return Boolean(process.env.VERCEL || process.env.AWS_LAMBDA_FUNCTION_NAME || process.env.SAMEFACE_SERVERLESS === "true");
}

export const SERVERLESS_WORKER_NOTE =
  "Queued. The archive engine on your computer runs it the next time it starts (npm run archive, or the scheduled task every 6 hours).";

export const SERVERLESS_IMPORT_NOTE =
  "ZIP uploads are not available on the hosted site (4.5 MB request limit, no Python). Put the export in the Google Drive folder and press Poll Google Drive Now, or run `npm run archive -- import <zip>` on your computer.";
