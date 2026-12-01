import { execFile } from "node:child_process";
import fs from "node:fs";
import path from "node:path";
import { promisify } from "node:util";
import { resolveDataDir } from "@/lib/archive-store";

const execFileAsync = promisify(execFile);

export function resolveArchiveEngineRoot(): string {
  if (process.env.ARCHIVE_ENGINE_DIR) {
    return path.resolve(process.env.ARCHIVE_ENGINE_DIR);
  }
  const direct = path.resolve(process.cwd(), "services", "archive-engine");
  if (fs.existsSync(direct)) return direct;
  return path.resolve(process.cwd(), "..", "..", "services", "archive-engine");
}

export function resolvePythonBinary(engineRoot: string): string | null {
  if (process.env.ARCHIVE_ENGINE_PYTHON && fs.existsSync(process.env.ARCHIVE_ENGINE_PYTHON)) {
    return process.env.ARCHIVE_ENGINE_PYTHON;
  }
  const winVenv = path.join(engineRoot, ".venv", "Scripts", "python.exe");
  if (fs.existsSync(winVenv)) return winVenv;
  const nixVenv = path.join(engineRoot, ".venv", "bin", "python");
  if (fs.existsSync(nixVenv)) return nixVenv;
  return null;
}

export async function runArchiveEngineCli(args: string[], timeoutMs = 120_000): Promise<string> {
  const engineRoot = resolveArchiveEngineRoot();
  const py = resolvePythonBinary(engineRoot);
  if (!py) {
    throw new Error("Local archive-engine Python runtime not found; queued for background worker.");
  }
  const dataDir = resolveDataDir();
  const cliPath = path.join(engineRoot, "cli.py");
  const { stdout } = await execFileAsync(py, [cliPath, "--data-dir", dataDir, ...args], {
    cwd: engineRoot,
    timeout: timeoutMs,
    maxBuffer: 10 * 1024 * 1024,
  });
  return stdout;
}
