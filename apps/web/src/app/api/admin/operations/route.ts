import { NextRequest, NextResponse } from "next/server";
import { requireAdminSession } from "@/lib/admin-auth";
import { enqueueAdminJob, updateAdminSettings } from "@/lib/archive-store";
import { runArchiveEngineCli } from "@/lib/engine-runner";
import { isServerlessRuntime, SERVERLESS_WORKER_NOTE } from "@/lib/runtime";

export async function POST(req: NextRequest) {
  const auth = await requireAdminSession();
  if (auth instanceof NextResponse) return auth;

  const body = (await req.json()) as {
    jobType?: string;
    payload?: Record<string, unknown>;
    runNow?: boolean;
  };
  if (!body.jobType) {
    return NextResponse.json({ error: "jobType is required" }, { status: 400 });
  }
  const jobId = await enqueueAdminJob(body.jobType, body.payload ?? {}, auth.actor);
  let executedNow = false;
  let workerError: string | null = null;
  if (body.runNow && isServerlessRuntime()) {
    workerError = SERVERLESS_WORKER_NOTE;
  } else if (body.runNow) {
    try {
      await runArchiveEngineCli(["run-worker-once"], 180_000);
      executedNow = true;
    } catch (err) {
      workerError = err instanceof Error ? err.message : "Worker queued";
    }
  }
  return NextResponse.json({ ok: true, jobId, executedNow, workerError });
}

export async function PATCH(req: NextRequest) {
  const auth = await requireAdminSession();
  if (auth instanceof NextResponse) return auth;

  const body = (await req.json()) as {
    projectStartDate?: string;
    timezone?: string;
    currentEdition?: number;
    pollingIntervalSeconds?: number;
    gdriveFolderId?: string | null;
    autoPublishVerified?: boolean;
    notificationChannel?: string;
    telegramChatId?: string;
    alertEmailTo?: string;
  };
  const ok = await updateAdminSettings(body, auth.actor);
  if (!ok) {
    return NextResponse.json({ error: "Settings record unavailable" }, { status: 404 });
  }
  return NextResponse.json({ ok: true });
}
