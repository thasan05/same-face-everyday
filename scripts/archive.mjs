#!/usr/bin/env node
// Runs the Python archive engine (services/archive-engine/cli.py) with the engine's own
// virtual environment, on Windows, macOS or Linux.
//
//   npm run archive                 -> one full cycle (queued admin jobs, Google Drive, processing)
//   npm run archive -- process      -> any cli.py command, e.g. import <zip>, recalculate, backup
//
// The engine reads the repository's .env. Set ARCHIVE_BACKEND=cloud there so it works on the
// same Supabase database and storage as the website.
import { spawnSync } from "node:child_process";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const repoRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const engineDir = path.join(repoRoot, "services", "archive-engine");

function findPython() {
  const candidates = [
    process.env.ARCHIVE_PYTHON,
    path.join(engineDir, ".venv", "Scripts", "python.exe"),
    path.join(engineDir, ".venv", "bin", "python"),
    path.join(repoRoot, ".venv", "Scripts", "python.exe"),
    path.join(repoRoot, ".venv", "bin", "python"),
  ].filter(Boolean);
  for (const c of candidates) {
    if (fs.existsSync(c)) return c;
  }
  return process.platform === "win32" ? "python" : "python3";
}

const args = process.argv.slice(2);
const python = findPython();
const result = spawnSync(python, ["cli.py", ...(args.length ? args : ["cycle"])], {
  cwd: engineDir,
  stdio: "inherit",
  env: { ...process.env, PYTHONUTF8: "1" },
});
if (result.error) {
  console.error(`Could not start Python (${python}): ${result.error.message}`);
  console.error("Create the engine environment first: see docs/LOCAL_SETUP.md");
  process.exit(1);
}
process.exit(result.status ?? 1);
