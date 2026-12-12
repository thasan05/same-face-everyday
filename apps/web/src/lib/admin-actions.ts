import { enqueueAdminJob, removePublicCopies, restorePublicCopies } from "@/lib/archive-store";
import { resolveArchiveEngineRoot, resolvePythonBinary, runArchiveEngineCli } from "@/lib/engine-runner";
import { isServerlessRuntime, SERVERLESS_WORKER_NOTE } from "@/lib/runtime";

export interface FollowUpResult {
  recalculated: boolean;
  queuedJobId: string | null;
  publicCopiesRemoved: number;
  publicCopiesRestored: number;
  note: string | null;
}

/**
 * After an admin edit: drop public copies of photos that are no longer public, then
 * recalculate chronology (which also syncs public copies). Runs the engine directly when
 * it is installed next to the site. On the hosted site it rebuilds the display and thumbnail
 * of a re-published photo itself and queues the recalculation for the archive engine on the
 * owner's computer.
 */
export async function afterAdminPhotoChange(
  mediaId: string,
  publicationStatus: string | undefined,
  actor: string
): Promise<FollowUpResult> {
  let removed = 0;
  if (publicationStatus && publicationStatus !== "published") {
    removed = await removePublicCopies(mediaId);
  }
  const canRunEngine = !isServerlessRuntime() && resolvePythonBinary(resolveArchiveEngineRoot()) !== null;
  if (canRunEngine) {
    try {
      await runArchiveEngineCli(["recalculate"], 120_000);
      return { recalculated: true, queuedJobId: null, publicCopiesRemoved: removed, publicCopiesRestored: 0, note: null };
    } catch (err) {
      const jobId = await enqueueAdminJob("recalculate_chronology", { source: "admin_edit", mediaId }, actor);
      return {
        recalculated: false,
        queuedJobId: jobId,
        publicCopiesRemoved: removed,
        publicCopiesRestored: 0,
        note: `Recalculation queued: ${err instanceof Error ? err.message : "engine error"}`,
      };
    }
  }
  let restored = 0;
  if (publicationStatus === "published") {
    try {
      restored = await restorePublicCopies(mediaId);
    } catch (err) {
      console.error("Could not rebuild public copies on the hosted site", err);
    }
  }
  const jobId = await enqueueAdminJob("recalculate_chronology", { source: "admin_edit", mediaId }, actor);
  return {
    recalculated: false,
    queuedJobId: jobId,
    publicCopiesRemoved: removed,
    publicCopiesRestored: restored,
    note: `Recalculation: ${SERVERLESS_WORKER_NOTE}`,
  };
}
