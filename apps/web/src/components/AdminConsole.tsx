"use client";

import React, { useMemo, useState } from "react";
import {
  AlertTriangle,
  Archive,
  Bell,
  CheckCircle2,
  ChevronLeft,
  ChevronRight,
  Database,
  Eye,
  EyeOff,
  Film,
  FolderUp,
  HardDriveDownload,
  LogOut,
  Plus,
  RefreshCw,
  Settings,
  ShieldCheck,
  Sparkles,
  Upload,
} from "lucide-react";
import type { AdminOverviewPayload, AdminPhotoRecord } from "@/lib/archive-store";

type TabId = "overview" | "chronology" | "archive" | "imports" | "processing" | "config";

interface ImportPreviewData {
  source_path: string;
  source_checksum: string | null;
  already_imported: boolean;
  existing_count: number;
  new_count: number;
  duplicate_count: number;
  unmatched_images: string[];
  missing_days: number[];
  conflicting_records: Array<Record<string, unknown>>;
  unrecognized_captions: Array<Record<string, unknown>>;
}

const CHRON_PAGE_SIZE = 50;
const ARCHIVE_PAGE_SIZE = 24;

function formatBytes(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(2)} MB`;
}

export function AdminLoginForm({ isProd }: { isProd: boolean }) {
  const [passphrase, setPassphrase] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setError("");
    try {
      const res = await fetch("/api/admin/auth/login", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ passphrase }),
      });
      if (!res.ok) {
        const data = (await res.json()) as { error?: string };
        setError(data.error || "Sign in failed");
        return;
      }
      window.location.reload();
    } catch {
      setError("Network error while signing in");
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="mx-auto flex min-h-[70dvh] max-w-md items-center px-4">
      <form
        onSubmit={handleSubmit}
        className="w-full rounded-xl border border-[var(--line)] bg-[var(--surface)] p-7 shadow-lg"
      >
        <div className="flex items-center gap-2 text-[var(--accent)]">
          <ShieldCheck className="h-5 w-5" aria-hidden="true" />
          <span className="font-mono-index text-xs font-semibold">ARCHIVE CURATOR ACCESS</span>
        </div>
        <h1 className="font-display mt-3 text-3xl">Admin Console</h1>
        <p className="mt-2 text-xs text-[var(--muted)]">
          Sign in to resolve chronology conflicts, manage imports, queue video processing, and configure Drive automation.
        </p>

        <div className="mt-6">
          <label htmlFor="admin-passphrase" className="mb-1.5 block text-xs font-medium text-[var(--ink)]">
            Admin Passphrase
          </label>
          <input
            id="admin-passphrase"
            type="password"
            autoComplete="current-password"
            required
            value={passphrase}
            onChange={(e) => setPassphrase(e.target.value)}
            placeholder={isProd ? "Configured ADMIN_PASSPHRASE" : "Default dev passphrase: sameface-admin"}
            className="min-h-10 w-full rounded-md border border-[var(--line)] bg-[var(--bg)] px-3 text-sm text-[var(--ink)]"
          />
        </div>

        {error && (
          <p role="alert" className="mt-3 text-xs text-red-400">
            {error}
          </p>
        )}

        <button
          type="submit"
          disabled={busy}
          className="mt-6 min-h-10 w-full rounded-md bg-[var(--ink)] px-4 text-sm font-medium text-[var(--bg)] disabled:opacity-50"
        >
          {busy ? "Verifying..." : "Enter Admin Console"}
        </button>
      </form>
    </div>
  );
}

export function AdminConsole({ initialData }: { initialData: AdminOverviewPayload }) {
  const [data, setData] = useState<AdminOverviewPayload>(initialData);
  const [tab, setTab] = useState<TabId>("overview");
  const [statusMessage, setStatusMessage] = useState("");
  const [searchQuery, setSearchQuery] = useState("");
  const [statusFilter, setStatusFilter] = useState<string>("all");
  const [archivePage, setArchivePage] = useState(0);

  // Chronology manager filter & pagination
  const [chronSearch, setChronSearch] = useState("");
  const [chronFilter, setChronFilter] = useState<"all" | "conflict">("all");
  const [chronPage, setChronPage] = useState(0);

  // Inline chronology edits keyed by instagramMediaId
  const [edits, setEdits] = useState<
    Record<string, { dayNumber: string; captureDate: string; correctedCaption: string; reason: string }>
  >({});

  // Manual upload state
  const [manualDay, setManualDay] = useState("");
  const [manualDate, setManualDate] = useState("");
  const [manualCaption, setManualCaption] = useState("");
  const [manualFile, setManualFile] = useState<File | null>(null);

  // Export ZIP upload & preview state
  const [zipFile, setZipFile] = useState<File | null>(null);
  const [importBusy, setImportBusy] = useState(false);
  const [stagedPath, setStagedPath] = useState<string | null>(null);
  const [importPreview, setImportPreview] = useState<ImportPreviewData | null>(null);

  // Settings form state
  const [cfgStart, setCfgStart] = useState(data.settings.projectStartDate);
  const [cfgTz, setCfgTz] = useState(data.settings.timezone);
  const [cfgEdition, setCfgEdition] = useState(String(data.settings.currentEdition));
  const [cfgPoll, setCfgPoll] = useState(String(data.settings.pollingIntervalSeconds));
  const [cfgDrive, setCfgDrive] = useState(data.settings.gdriveFolderId ?? "");
  const [cfgAutoPub, setCfgAutoPub] = useState(data.settings.autoPublishVerified);
  const [cfgNotifChannel, setCfgNotifChannel] = useState(data.settings.notificationChannel || "all");
  const [cfgTelegramChat, setCfgTelegramChat] = useState(data.settings.telegramChatId ?? "");
  const [cfgEmailTo, setCfgEmailTo] = useState(data.settings.alertEmailTo ?? "");

  const refreshOverview = async () => {
    const res = await fetch("/api/admin/overview");
    if (res.ok) {
      const next = (await res.json()) as AdminOverviewPayload;
      setData(next);
    }
  };

  const handleLogout = async () => {
    await fetch("/api/admin/auth/logout", { method: "POST" });
    window.location.reload();
  };

  const handleSaveChronologyRow = async (photo: AdminPhotoRecord) => {
    const draft = edits[photo.instagramMediaId] ?? {
      dayNumber: photo.dayNumber !== null ? String(photo.dayNumber) : "",
      captureDate: photo.captureDate ?? "",
      correctedCaption: photo.correctedCaption ?? "",
      reason: photo.overrideReason ?? "Admin chronology verification",
    };
    const res = await fetch(`/api/admin/photos/${photo.instagramMediaId}`, {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        dayNumber: draft.dayNumber ? Number(draft.dayNumber) : null,
        captureDate: draft.captureDate || null,
        correctedCaption: draft.correctedCaption.trim() || null,
        verificationStatus: "verified",
        publicationStatus: "published",
        reason: draft.reason || "Manual chronology update",
      }),
    });
    if (res.ok) {
      setStatusMessage(`Saved chronology override for media ${photo.instagramMediaId}`);
      await refreshOverview();
    } else {
      setStatusMessage("Failed to save chronology update");
    }
  };

  const handleApplySuggestedDay = async (w: AdminOverviewPayload["warnings"][number]) => {
    if (!w.suggestedDayNumber) return;
    const target = data.photos.find(
      (p) => (w.photoId && p.id === w.photoId) || (w.instagramMediaId && p.instagramMediaId === w.instagramMediaId)
    );
    if (!target) {
      setStatusMessage("Could not locate matching photo record for suggestion");
      return;
    }
    const res = await fetch(`/api/admin/photos/${target.instagramMediaId}`, {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        dayNumber: w.suggestedDayNumber,
        captureDate: w.expectedDate ?? target.captureDate,
        verificationStatus: "verified",
        publicationStatus: "published",
        reason: `Applied chronology suggestion (${w.warningType})`,
      }),
    });
    if (res.ok) {
      setStatusMessage(`Applied suggested Day ${w.suggestedDayNumber} to media ${target.instagramMediaId}`);
      await refreshOverview();
    } else {
      setStatusMessage("Failed to apply chronology suggestion");
    }
  };

  const handleTogglePublication = async (photo: AdminPhotoRecord, targetStatus: "published" | "hidden") => {
    const res = await fetch(`/api/admin/photos/${photo.instagramMediaId}`, {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        publicationStatus: targetStatus,
        reason: targetStatus === "hidden" ? "Hidden by curator" : "Approved/restored by curator",
      }),
    });
    if (res.ok) {
      setStatusMessage(`Updated ${photo.instagramMediaId} -> ${targetStatus}`);
      await refreshOverview();
    }
  };

  const handleManualAdd = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!manualFile) return;
    const form = new FormData();
    form.append("dayNumber", manualDay);
    form.append("captureDate", manualDate);
    form.append("caption", manualCaption);
    form.append("file", manualFile);
    const res = await fetch("/api/admin/photos", { method: "POST", body: form });
    if (res.ok) {
      setStatusMessage(`Added manual record for Day ${manualDay}`);
      setManualDay("");
      setManualDate("");
      setManualCaption("");
      setManualFile(null);
      await refreshOverview();
    } else {
      const err = (await res.json()) as { error?: string };
      setStatusMessage(err.error || "Manual upload failed");
    }
  };

  const handleQueueJob = async (
    jobType: string,
    payload: Record<string, unknown> = {},
    runNow = true
  ) => {
    setStatusMessage(`Running ${jobType}...`);
    const res = await fetch("/api/admin/operations", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ jobType, payload, runNow }),
    });
    if (res.ok) {
      const j = (await res.json()) as {
        jobId: string;
        executedNow?: boolean;
        workerError?: string | null;
      };
      if (j.executedNow) {
        setStatusMessage(`Completed ${jobType} (${j.jobId.slice(0, 8)})`);
      } else if (j.workerError) {
        setStatusMessage(`Queued ${jobType} (${j.jobId.slice(0, 8)}): ${j.workerError}`);
      } else {
        setStatusMessage(`Queued job ${jobType} (${j.jobId.slice(0, 8)})`);
      }
      await refreshOverview();
    } else {
      setStatusMessage(`Failed to enqueue ${jobType}`);
    }
  };

  const handlePreviewZip = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!zipFile) return;
    setImportBusy(true);
    setStatusMessage(`Inspecting ${zipFile.name}...`);
    try {
      const form = new FormData();
      form.append("action", "preview");
      form.append("file", zipFile);
      const res = await fetch("/api/admin/imports", { method: "POST", body: form });
      const body = (await res.json()) as {
        stagedPath?: string;
        preview?: ImportPreviewData;
        error?: string;
      };
      if (!res.ok || !body.preview) {
        setStatusMessage(body.error || "Export preview failed");
        return;
      }
      setStagedPath(body.stagedPath ?? null);
      setImportPreview(body.preview);
      setStatusMessage(
        `Preview ready: ${body.preview.new_count} new, ${body.preview.existing_count} existing, ${body.preview.conflicting_records.length} conflicts`
      );
    } catch {
      setStatusMessage("Network error inspecting ZIP export");
    } finally {
      setImportBusy(false);
    }
  };

  const handleCommitStagedImport = async () => {
    if (!stagedPath) return;
    setImportBusy(true);
    setStatusMessage("Importing staged Instagram export...");
    try {
      const res = await fetch("/api/admin/imports", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ stagedPath }),
      });
      const body = (await res.json()) as {
        result?: { import?: { records_added?: number; records_skipped?: number; warnings_count?: number } };
        error?: string;
      };
      if (!res.ok) {
        setStatusMessage(body.error || "Commit import failed");
        return;
      }
      const imp = body.result?.import;
      setStatusMessage(
        `Import committed (${imp?.records_added ?? 0} added, ${imp?.records_skipped ?? 0} skipped, ${imp?.warnings_count ?? 0} warnings).`
      );
      setStagedPath(null);
      setImportPreview(null);
      setZipFile(null);
      await refreshOverview();
    } catch {
      setStatusMessage("Network error committing staged export");
    } finally {
      setImportBusy(false);
    }
  };

  const handleSaveSettings = async (e: React.FormEvent) => {
    e.preventDefault();
    const res = await fetch("/api/admin/operations", {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        projectStartDate: cfgStart,
        timezone: cfgTz,
        currentEdition: Number(cfgEdition),
        pollingIntervalSeconds: Number(cfgPoll),
        gdriveFolderId: cfgDrive.trim() || null,
        autoPublishVerified: cfgAutoPub,
        notificationChannel: cfgNotifChannel,
        telegramChatId: cfgTelegramChat.trim(),
        alertEmailTo: cfgEmailTo.trim(),
      }),
    });
    if (res.ok) {
      setStatusMessage("Configuration and notification preferences saved.");
      await refreshOverview();
    }
  };

  const duplicateMediaSet = useMemo(
    () => new Set(Object.values(data.stats.duplicateDays).flat()),
    [data.stats.duplicateDays]
  );

  const filteredPhotos = useMemo(() => {
    const q = searchQuery.trim().toLowerCase();
    return data.photos.filter((p) => {
      if (statusFilter === "conflict" && p.verificationStatus === "verified") return false;
      if (statusFilter === "hidden" && p.publicationStatus !== "hidden") return false;
      if (statusFilter === "published" && p.publicationStatus !== "published") return false;
      if (statusFilter === "duplicates" && !duplicateMediaSet.has(p.instagramMediaId)) return false;
      if (q) {
        const hay =
          `${p.dayNumber ?? ""} ${p.captureDate ?? ""} ${p.originalCaption} ${p.correctedCaption ?? ""} ${p.instagramMediaId}`.toLowerCase();
        if (!hay.includes(q)) return false;
      }
      return true;
    });
  }, [data.photos, searchQuery, statusFilter, duplicateMediaSet]);

  const filteredChronPhotos = useMemo(() => {
    const q = chronSearch.trim().toLowerCase();
    return [...data.photos].reverse().filter((p) => {
      if (
        chronFilter === "conflict" &&
        p.verificationStatus === "verified" &&
        !duplicateMediaSet.has(p.instagramMediaId)
      ) {
        return false;
      }
      if (q) {
        const hay =
          `${p.dayNumber ?? ""} ${p.captureDate ?? ""} ${p.originalCaption} ${p.correctedCaption ?? ""} ${p.instagramMediaId}`.toLowerCase();
        if (!hay.includes(q)) return false;
      }
      return true;
    });
  }, [data.photos, chronSearch, chronFilter, duplicateMediaSet]);

  const totalChronPages = Math.max(1, Math.ceil(filteredChronPhotos.length / CHRON_PAGE_SIZE));
  const safeChronPage = Math.min(chronPage, totalChronPages - 1);
  const pagedChronPhotos = filteredChronPhotos.slice(
    safeChronPage * CHRON_PAGE_SIZE,
    (safeChronPage + 1) * CHRON_PAGE_SIZE
  );

  const totalArchivePages = Math.max(1, Math.ceil(filteredPhotos.length / ARCHIVE_PAGE_SIZE));
  const safeArchivePage = Math.min(archivePage, totalArchivePages - 1);
  const pagedArchivePhotos = filteredPhotos.slice(
    safeArchivePage * ARCHIVE_PAGE_SIZE,
    (safeArchivePage + 1) * ARCHIVE_PAGE_SIZE
  );

  const totalStorageBytes = Object.values(data.storageUsage).reduce((acc, b) => acc + b.totalBytes, 0);
  const pendingImportsCount = data.imports.filter((i) => i.importStatus === "pending" || i.importStatus === "running").length;

  return (
    <div className="mx-auto max-w-7xl px-4 py-10 sm:px-6 lg:px-8">
      {/* Header */}
      <div className="flex flex-wrap items-center justify-between gap-4 border-b border-[var(--line)] pb-6">
        <div>
          <h1 className="font-display text-4xl">Archive Operations Console</h1>
          <p className="mt-1 text-xs text-[var(--muted)]">
            Non-destructive chronology curation, import audits, CV/video processing, and Drive automation settings.
          </p>
        </div>

        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={refreshOverview}
            className="inline-flex min-h-9 items-center gap-1.5 rounded-md border border-[var(--line)] px-3 text-xs hover:border-[var(--accent)]"
          >
            <RefreshCw className="h-3.5 w-3.5" aria-hidden="true" />
            <span>Refresh</span>
          </button>
          <button
            type="button"
            onClick={handleLogout}
            className="inline-flex min-h-9 items-center gap-1.5 rounded-md border border-[var(--line)] px-3 text-xs text-[var(--muted)] hover:text-[var(--ink)]"
          >
            <LogOut className="h-3.5 w-3.5" aria-hidden="true" />
            <span>Sign out</span>
          </button>
        </div>
      </div>

      {statusMessage && (
        <div
          role="status"
          aria-live="polite"
          className="mt-4 flex items-center justify-between rounded-lg border border-[var(--accent)]/40 bg-[var(--surface)] px-4 py-2.5 text-xs text-[var(--ink)]"
        >
          <span>{statusMessage}</span>
          <button type="button" onClick={() => setStatusMessage("")} className="text-[var(--muted)] hover:text-[var(--ink)]">
            Dismiss
          </button>
        </div>
      )}

      {/* Navigation Tabs */}
      <div role="tablist" aria-label="Admin sections" className="mt-6 flex flex-wrap gap-2 border-b border-[var(--line)] pb-4">
        {(
          [
            ["overview", "Overview"],
            ["chronology", "Chronology Manager"],
            ["archive", "Archive Manager"],
            ["imports", "Import Manager"],
            ["processing", "Processing & Backups"],
            ["config", "Configuration"],
          ] as Array<[TabId, string]>
        ).map(([id, label]) => (
          <button
            key={id}
            role="tab"
            type="button"
            aria-selected={tab === id}
            onClick={() => setTab(id)}
            className={`min-h-9 rounded-md border px-3.5 text-xs font-medium ${
              tab === id
                ? "border-[var(--ink)] bg-[var(--ink)] text-[var(--bg)]"
                : "border-[var(--line)] bg-transparent text-[var(--muted)] hover:text-[var(--ink)]"
            }`}
          >
            {label}
          </button>
        ))}
      </div>

      {/* TAB: OVERVIEW */}
      {tab === "overview" && (
        <div className="mt-8 space-y-8">
          <dl className="grid grid-cols-2 gap-4 md:grid-cols-4">
            <div className="rounded-xl border border-[var(--line)] bg-[var(--surface)] p-4">
              <dt className="text-xs text-[var(--muted)]">Verified Photographs</dt>
              <dd className="font-mono-index mt-1 text-2xl font-semibold">{data.stats.totalVerifiedPhotos}</dd>
            </div>
            <div className="rounded-xl border border-[var(--line)] bg-[var(--surface)] p-4">
              <dt className="text-xs text-[var(--muted)]">Latest Project Day</dt>
              <dd className="font-mono-index mt-1 text-2xl font-semibold">Day {data.stats.currentDayNumber}</dd>
            </div>
            <div className="rounded-xl border border-[var(--line)] bg-[var(--surface)] p-4">
              <dt className="text-xs text-[var(--muted)]">Latest Capture Date</dt>
              <dd className="font-mono-index mt-1 text-xl font-semibold">{data.stats.latestCaptureDate ?? "—"}</dd>
            </div>
            <div className="rounded-xl border border-[var(--line)] bg-[var(--surface)] p-4">
              <dt className="text-xs text-[var(--muted)]">Storage Usage</dt>
              <dd className="font-mono-index mt-1 text-xl font-semibold">{formatBytes(totalStorageBytes)}</dd>
            </div>
            <div className="rounded-xl border border-[var(--line)] bg-[var(--surface)] p-4">
              <dt className="text-xs text-[var(--muted)]">Missing Days</dt>
              <dd className="font-mono-index mt-1 text-sm font-medium">
                {data.stats.missingDays.length > 0 ? data.stats.missingDays.join(", ") : "None"}
              </dd>
            </div>
            <div className="rounded-xl border border-[var(--line)] bg-[var(--surface)] p-4">
              <dt className="text-xs text-[var(--muted)]">Duplicate Days</dt>
              <dd className="font-mono-index mt-1 text-sm font-medium">
                {Object.keys(data.stats.duplicateDays).length > 0
                  ? Object.keys(data.stats.duplicateDays).join(", ")
                  : "None"}
              </dd>
            </div>
            <div className="rounded-xl border border-[var(--line)] bg-[var(--surface)] p-4">
              <dt className="text-xs text-[var(--muted)]">Pending Imports</dt>
              <dd className="font-mono-index mt-1 text-xl font-semibold">{pendingImportsCount}</dd>
            </div>
            <div className="rounded-xl border border-[var(--line)] bg-[var(--surface)] p-4">
              <dt className="text-xs text-[var(--muted)]">Queued / Active Jobs</dt>
              <dd className="font-mono-index mt-1 text-xl font-semibold">
                {data.jobs.filter((j) => j.status === "pending" || j.status === "processing").length}
              </dd>
            </div>
          </dl>

          {/* Backup Status Card */}
          <section className="flex flex-wrap items-center justify-between gap-4 rounded-xl border border-[var(--line)] bg-[var(--surface)] p-5">
            <div>
              <h2 className="flex items-center gap-2 text-sm font-medium">
                <HardDriveDownload className="h-4 w-4 text-[var(--accent)]" aria-hidden="true" />
                <span>Verified Backup Archive Status</span>
              </h2>
              <p className="font-mono-index mt-1 text-xs text-[var(--muted)]">
                {data.backupStatus.backupCount > 0
                  ? `${data.backupStatus.backupCount} backups stored · Latest: ${data.backupStatus.latestFileName} (${formatBytes(data.backupStatus.latestSizeBytes)})`
                  : "No ZIP backups created yet — click Run Backup Now to archive database & buckets."}
              </p>
            </div>
            <button
              type="button"
              onClick={() => handleQueueJob("backup_archive", {}, true)}
              className="inline-flex min-h-9 items-center gap-1.5 rounded-md bg-[var(--ink)] px-3.5 text-xs font-medium text-[var(--bg)]"
            >
              <Database className="h-3.5 w-3.5" aria-hidden="true" />
              <span>Run Backup Now</span>
            </button>
          </section>

          {/* Bucket Storage Breakdown */}
          <section className="rounded-xl border border-[var(--line)] bg-[var(--surface)] p-5">
            <h2 className="flex items-center gap-2 text-sm font-medium">
              <Database className="h-4 w-4 text-[var(--accent)]" aria-hidden="true" />
              <span>Bucket Storage Allocation</span>
            </h2>
            <div className="mt-4 grid grid-cols-1 gap-3 sm:grid-cols-5">
              {Object.entries(data.storageUsage).map(([bucket, info]) => (
                <div key={bucket} className="rounded-lg border border-[var(--line)] bg-[var(--bg)] p-3">
                  <div className="font-mono-index text-xs font-semibold">{bucket}</div>
                  <div className="font-mono-index mt-1 text-xs text-[var(--muted)]">
                    {info.objectCount} objects · {formatBytes(info.totalBytes)}
                  </div>
                </div>
              ))}
            </div>
          </section>

          {/* Active Chronology Warnings */}
          <section className="rounded-xl border border-[var(--line)] bg-[var(--surface)] p-5">
            <h2 className="flex items-center gap-2 text-sm font-medium">
              {data.warnings.length === 0 ? (
                <CheckCircle2 className="h-4 w-4 text-emerald-500" aria-hidden="true" />
              ) : (
                <AlertTriangle className="h-4 w-4 text-amber-400" aria-hidden="true" />
              )}
              <span>Unresolved Chronology Warnings ({data.warnings.length})</span>
            </h2>
            {data.warnings.length === 0 ? (
              <p className="mt-3 text-xs text-[var(--muted)]">
                All documented days are verified without missing gaps or duplicate conflicts.
              </p>
            ) : (
              <ul className="mt-3 space-y-2 text-xs">
                {data.warnings.map((w) => (
                  <li
                    key={w.id}
                    className="flex flex-wrap items-center justify-between gap-2 rounded border border-[var(--line)] bg-[var(--bg)] p-3"
                  >
                    <div>
                      <span className="font-mono-index font-semibold text-amber-400">[{w.warningType}]</span>{" "}
                      {w.message}
                    </div>
                    {w.suggestedDayNumber && (w.photoId || w.instagramMediaId) && (
                      <button
                        type="button"
                        onClick={() => handleApplySuggestedDay(w)}
                        className="inline-flex items-center gap-1 rounded border border-[var(--accent)] px-2.5 py-1 text-[11px] font-medium text-[var(--ink)] hover:bg-[var(--accent)]/15"
                      >
                        <Sparkles className="h-3 w-3" aria-hidden="true" />
                        <span>Apply Day {w.suggestedDayNumber}</span>
                      </button>
                    )}
                  </li>
                ))}
              </ul>
            )}
          </section>
        </div>
      )}

      {/* TAB: CHRONOLOGY MANAGER */}
      {tab === "chronology" && (
        <div className="mt-8 space-y-6">
          <div className="rounded-xl border border-[var(--line)] bg-[var(--surface)] p-4 text-xs text-[var(--muted)]">
            Original captions are immutable and preserved permanently. Edits below write to{" "}
            <code className="font-mono-index">date_overrides</code> and <code className="font-mono-index">audit_logs</code>{" "}
            so corrections survive all future Instagram exports.
          </div>

          {data.warnings.length > 0 && (
            <section className="rounded-xl border border-amber-500/40 bg-[var(--surface)] p-4">
              <h2 className="flex items-center gap-2 text-xs font-semibold text-amber-400">
                <AlertTriangle className="h-4 w-4" aria-hidden="true" />
                <span>Pending Chronology Warnings ({data.warnings.length})</span>
              </h2>
              <ul className="mt-2 space-y-2 text-xs">
                {data.warnings.map((w) => (
                  <li key={w.id} className="flex flex-wrap items-center justify-between gap-2 rounded bg-[var(--bg)] p-2.5">
                    <span>
                      <strong className="font-mono-index text-amber-400">[{w.warningType}]</strong> {w.message}
                    </span>
                    {w.suggestedDayNumber && (w.photoId || w.instagramMediaId) && (
                      <button
                        type="button"
                        onClick={() => handleApplySuggestedDay(w)}
                        className="inline-flex items-center gap-1 rounded border border-[var(--accent)] px-2.5 py-1 text-[11px] font-medium text-[var(--ink)] hover:bg-[var(--accent)]/15"
                      >
                        <Sparkles className="h-3 w-3" aria-hidden="true" />
                        <span>Apply Day {w.suggestedDayNumber}</span>
                      </button>
                    )}
                  </li>
                ))}
              </ul>
            </section>
          )}

          <div className="flex flex-wrap items-center gap-3">
            <input
              type="search"
              value={chronSearch}
              onChange={(e) => {
                setChronSearch(e.target.value);
                setChronPage(0);
              }}
              placeholder="Search day #, date, caption, or media ID..."
              aria-label="Filter chronology rows"
              className="min-h-9 flex-1 rounded-md border border-[var(--line)] bg-[var(--surface)] px-3 text-xs"
            />
            <div className="inline-flex rounded-md border border-[var(--line)] bg-[var(--surface)] p-0.5">
              {(
                [
                  ["all", `All (${data.photos.length})`],
                  ["conflict", "Conflicts / Duplicates"],
                ] as const
              ).map(([val, label]) => (
                <button
                  key={val}
                  type="button"
                  onClick={() => {
                    setChronFilter(val);
                    setChronPage(0);
                  }}
                  className={`min-h-8 rounded px-3 text-xs font-medium ${
                    chronFilter === val
                      ? "bg-[var(--ink)] text-[var(--bg)]"
                      : "text-[var(--muted)] hover:text-[var(--ink)]"
                  }`}
                >
                  {label}
                </button>
              ))}
            </div>
          </div>

          <div className="overflow-x-auto rounded-xl border border-[var(--line)] bg-[var(--surface)]">
            <table className="w-full text-left text-xs">
              <thead className="border-b border-[var(--line)] bg-[var(--bg)] text-[var(--muted)]">
                <tr>
                  <th className="px-3 py-3">Thumb</th>
                  <th className="px-3 py-3">Day #</th>
                  <th className="px-3 py-3">Capture Date</th>
                  <th className="px-3 py-3">Original Caption (Immutable)</th>
                  <th className="px-3 py-3">Display Caption Override</th>
                  <th className="px-3 py-3">Status</th>
                  <th className="px-3 py-3">Override Note</th>
                  <th className="px-3 py-3">Action</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-[var(--line)]">
                {pagedChronPhotos.map((p) => {
                  const cur = edits[p.instagramMediaId] ?? {
                    dayNumber: p.dayNumber !== null ? String(p.dayNumber) : "",
                    captureDate: p.captureDate ?? "",
                    correctedCaption: p.correctedCaption ?? "",
                    reason: p.overrideReason ?? "",
                  };
                  return (
                    <tr key={p.id} className="hover:bg-[var(--bg)]/40">
                      <td className="px-3 py-2">
                        <img
                          src={p.thumbnailUrl}
                          alt={`Day ${p.dayNumber ?? "?"}`}
                          width={40}
                          height={40}
                          className="h-10 w-10 rounded object-cover"
                        />
                      </td>
                      <td className="px-3 py-2">
                        <input
                          type="number"
                          aria-label={`Day number for ${p.instagramMediaId}`}
                          value={cur.dayNumber}
                          onChange={(e) =>
                            setEdits((prev) => ({
                              ...prev,
                              [p.instagramMediaId]: { ...cur, dayNumber: e.target.value },
                            }))
                          }
                          className="font-mono-index w-20 rounded border border-[var(--line)] bg-[var(--bg)] px-2 py-1"
                        />
                      </td>
                      <td className="px-3 py-2">
                        <input
                          type="date"
                          aria-label={`Capture date for ${p.instagramMediaId}`}
                          value={cur.captureDate}
                          onChange={(e) =>
                            setEdits((prev) => ({
                              ...prev,
                              [p.instagramMediaId]: { ...cur, captureDate: e.target.value },
                            }))
                          }
                          className="font-mono-index rounded border border-[var(--line)] bg-[var(--bg)] px-2 py-1"
                        />
                      </td>
                      <td className="max-w-xs truncate px-3 py-2">{p.originalCaption}</td>
                      <td className="px-3 py-2">
                        <input
                          type="text"
                          aria-label={`Display caption override for ${p.instagramMediaId}`}
                          value={cur.correctedCaption}
                          placeholder="Optional public caption"
                          onChange={(e) =>
                            setEdits((prev) => ({
                              ...prev,
                              [p.instagramMediaId]: { ...cur, correctedCaption: e.target.value },
                            }))
                          }
                          className="w-44 rounded border border-[var(--line)] bg-[var(--bg)] px-2 py-1"
                        />
                      </td>
                      <td className="px-3 py-2">
                        <span
                          className={`font-mono-index inline-block rounded px-2 py-0.5 text-[11px] ${
                            p.verificationStatus === "verified"
                              ? "bg-emerald-500/15 text-emerald-400"
                              : "bg-amber-500/15 text-amber-400"
                          }`}
                        >
                          {p.verificationStatus}
                        </span>
                      </td>
                      <td className="px-3 py-2">
                        <input
                          type="text"
                          aria-label={`Override reason for ${p.instagramMediaId}`}
                          value={cur.reason}
                          placeholder="Reason for correction"
                          onChange={(e) =>
                            setEdits((prev) => ({
                              ...prev,
                              [p.instagramMediaId]: { ...cur, reason: e.target.value },
                            }))
                          }
                          className="w-40 rounded border border-[var(--line)] bg-[var(--bg)] px-2 py-1"
                        />
                      </td>
                      <td className="px-3 py-2">
                        <button
                          type="button"
                          onClick={() => handleSaveChronologyRow(p)}
                          className="rounded bg-[var(--ink)] px-3 py-1.5 text-[11px] font-medium text-[var(--bg)]"
                        >
                          Save & Verify
                        </button>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>

          <div className="flex flex-wrap items-center justify-between gap-2 text-xs text-[var(--muted)]">
            <span className="font-mono-index">
              Showing {pagedChronPhotos.length} of {filteredChronPhotos.length} matching records (Page{" "}
              {safeChronPage + 1} of {totalChronPages})
            </span>
            <div className="flex items-center gap-2">
              <button
                type="button"
                disabled={safeChronPage <= 0}
                onClick={() => setChronPage((p) => Math.max(0, p - 1))}
                className="inline-flex min-h-8 items-center gap-1 rounded border border-[var(--line)] px-2.5 disabled:opacity-40"
              >
                <ChevronLeft className="h-3.5 w-3.5" aria-hidden="true" />
                <span>Prev</span>
              </button>
              <button
                type="button"
                disabled={safeChronPage >= totalChronPages - 1}
                onClick={() => setChronPage((p) => Math.min(totalChronPages - 1, p + 1))}
                className="inline-flex min-h-8 items-center gap-1 rounded border border-[var(--line)] px-2.5 disabled:opacity-40"
              >
                <span>Next</span>
                <ChevronRight className="h-3.5 w-3.5" aria-hidden="true" />
              </button>
            </div>
          </div>
        </div>
      )}

      {/* TAB: ARCHIVE MANAGER */}
      {tab === "archive" && (
        <div className="mt-8 space-y-8">
          {/* Manual record add */}
          <form
            onSubmit={handleManualAdd}
            className="grid grid-cols-1 gap-3 rounded-xl border border-[var(--line)] bg-[var(--surface)] p-4 sm:grid-cols-5"
          >
            <div className="sm:col-span-5 flex items-center gap-2 text-xs font-medium">
              <Plus className="h-4 w-4 text-[var(--accent)]" aria-hidden="true" />
              <span>Add Manual Photograph Record</span>
            </div>
            <input
              type="number"
              required
              min={1}
              placeholder="Day #"
              value={manualDay}
              onChange={(e) => setManualDay(e.target.value)}
              className="font-mono-index min-h-9 rounded border border-[var(--line)] bg-[var(--bg)] px-3 text-xs"
            />
            <input
              type="date"
              required
              value={manualDate}
              onChange={(e) => setManualDate(e.target.value)}
              className="font-mono-index min-h-9 rounded border border-[var(--line)] bg-[var(--bg)] px-3 text-xs"
            />
            <input
              type="text"
              placeholder="Caption"
              value={manualCaption}
              onChange={(e) => setManualCaption(e.target.value)}
              className="min-h-9 rounded border border-[var(--line)] bg-[var(--bg)] px-3 text-xs"
            />
            <input
              type="file"
              accept="image/jpeg,image/png,image/webp"
              required
              onChange={(e) => setManualFile(e.target.files?.[0] ?? null)}
              className="min-h-9 text-xs"
            />
            <button
              type="submit"
              className="inline-flex min-h-9 items-center justify-center gap-1.5 rounded bg-[var(--ink)] px-3 text-xs font-medium text-[var(--bg)]"
            >
              <Upload className="h-3.5 w-3.5" aria-hidden="true" />
              <span>Upload</span>
            </button>
          </form>

          {/* Search & status filter */}
          <div className="flex flex-wrap items-center gap-3">
            <input
              type="search"
              value={searchQuery}
              onChange={(e) => {
                setSearchQuery(e.target.value);
                setArchivePage(0);
              }}
              placeholder="Filter by day, date, caption, media ID..."
              className="min-h-9 flex-1 rounded-md border border-[var(--line)] bg-[var(--surface)] px-3 text-xs"
            />
            <select
              value={statusFilter}
              onChange={(e) => {
                setStatusFilter(e.target.value);
                setArchivePage(0);
              }}
              aria-label="Filter archive status"
              className="min-h-9 rounded-md border border-[var(--line)] bg-[var(--surface)] px-3 text-xs"
            >
              <option value="all">All Statuses ({data.photos.length})</option>
              <option value="published">Published</option>
              <option value="hidden">Hidden</option>
              <option value="conflict">Conflicts / Review</option>
              <option value="duplicates">Duplicate Days</option>
            </select>
          </div>

          <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-3">
            {pagedArchivePhotos.map((p) => (
              <div
                key={p.id}
                className="flex gap-3 rounded-xl border border-[var(--line)] bg-[var(--surface)] p-3"
              >
                <img
                  src={p.thumbnailUrl}
                  alt={`Day ${p.dayNumber ?? "?"}`}
                  width={80}
                  height={80}
                  loading="lazy"
                  className="h-20 w-20 shrink-0 rounded-md object-cover"
                />
                <div className="min-w-0 flex-1">
                  <div className="font-mono-index text-xs font-semibold">
                    Day {p.dayNumber ?? "?"} · {p.captureDate ?? "Unset"}
                  </div>
                  <div className="mt-1 truncate text-xs text-[var(--muted)]">
                    {p.correctedCaption || p.originalCaption}
                  </div>
                  <div className="font-mono-index mt-1 text-[10px] text-[var(--muted)]">
                    {p.verificationStatus} · {p.publicationStatus}
                  </div>
                  <div className="mt-2 flex flex-wrap gap-2">
                    {p.publicationStatus === "hidden" ? (
                      <button
                        type="button"
                        onClick={() => handleTogglePublication(p, "published")}
                        className="inline-flex items-center gap-1 rounded border border-[var(--line)] px-2 py-1 text-[11px] hover:border-[var(--accent)]"
                      >
                        <Eye className="h-3 w-3" aria-hidden="true" />
                        <span>Restore</span>
                      </button>
                    ) : (
                      <button
                        type="button"
                        onClick={() => handleTogglePublication(p, "hidden")}
                        className="inline-flex items-center gap-1 rounded border border-[var(--line)] px-2 py-1 text-[11px] text-[var(--muted)] hover:text-[var(--ink)]"
                      >
                        <EyeOff className="h-3 w-3" aria-hidden="true" />
                        <span>Hide</span>
                      </button>
                    )}
                    <button
                      type="button"
                      onClick={() =>
                        handleQueueJob("reprocess_alignment", { media_ids: [p.instagramMediaId] }, true)
                      }
                      className="inline-flex items-center gap-1 rounded border border-[var(--line)] px-2 py-1 text-[11px] text-[var(--muted)] hover:border-[var(--accent)] hover:text-[var(--ink)]"
                    >
                      <RefreshCw className="h-3 w-3" aria-hidden="true" />
                      <span>Realign</span>
                    </button>
                  </div>
                </div>
              </div>
            ))}
          </div>

          <div className="flex flex-wrap items-center justify-between gap-2 text-xs text-[var(--muted)]">
            <span className="font-mono-index">
              Showing {pagedArchivePhotos.length} of {filteredPhotos.length} records (Page {safeArchivePage + 1} of{" "}
              {totalArchivePages})
            </span>
            <div className="flex items-center gap-2">
              <button
                type="button"
                disabled={safeArchivePage <= 0}
                onClick={() => setArchivePage((p) => Math.max(0, p - 1))}
                className="inline-flex min-h-8 items-center gap-1 rounded border border-[var(--line)] px-2.5 disabled:opacity-40"
              >
                <ChevronLeft className="h-3.5 w-3.5" aria-hidden="true" />
                <span>Prev</span>
              </button>
              <button
                type="button"
                disabled={safeArchivePage >= totalArchivePages - 1}
                onClick={() => setArchivePage((p) => Math.min(totalArchivePages - 1, p + 1))}
                className="inline-flex min-h-8 items-center gap-1 rounded border border-[var(--line)] px-2.5 disabled:opacity-40"
              >
                <span>Next</span>
                <ChevronRight className="h-3.5 w-3.5" aria-hidden="true" />
              </button>
            </div>
          </div>
        </div>
      )}

      {/* TAB: IMPORT MANAGER */}
      {tab === "imports" && (
        <div className="mt-8 space-y-6">
          {/* Upload & Preview Instagram ZIP Export */}
          <section className="rounded-xl border border-[var(--line)] bg-[var(--surface)] p-5">
            <h2 className="flex items-center gap-2 text-sm font-medium">
              <FolderUp className="h-4 w-4 text-[var(--accent)]" aria-hidden="true" />
              <span>Upload & Preview Instagram ZIP Export</span>
            </h2>
            <p className="mt-1 text-xs text-[var(--muted)]">
              Dry-run inspect any monthly Meta/Instagram export ZIP before committing records to the archive.
            </p>
            {data.capabilities?.serverless ? (
              <p className="mt-4 rounded-md border border-amber-500/40 bg-amber-500/5 p-3 text-xs text-amber-300">
                ZIP uploads are not available on the hosted site (4.5 MB request limit, no Python). Put the export
                in the Google Drive folder and press <strong>Poll Google Drive Now</strong>, or run{" "}
                <code>npm run archive -- import &lt;zip&gt;</code> on your computer.
              </p>
            ) : (
            <form onSubmit={handlePreviewZip} className="mt-4 flex flex-wrap items-center gap-3">
              <input
                type="file"
                accept=".zip,application/zip"
                aria-label="Instagram ZIP export file"
                onChange={(e) => setZipFile(e.target.files?.[0] ?? null)}
                className="min-h-9 flex-1 text-xs"
              />
              <button
                type="submit"
                disabled={!zipFile || importBusy}
                className="inline-flex min-h-9 items-center gap-1.5 rounded-md border border-[var(--line)] bg-[var(--bg)] px-4 text-xs font-medium text-[var(--ink)] hover:border-[var(--accent)] disabled:opacity-40"
              >
                <Upload className="h-3.5 w-3.5" aria-hidden="true" />
                <span>{importBusy ? "Inspecting..." : "Preview Export"}</span>
              </button>
            </form>
            )}

            {importPreview && (
              <div className="mt-5 space-y-4 rounded-lg border border-[var(--line)] bg-[var(--bg)] p-4">
                <div className="flex flex-wrap items-center justify-between gap-3">
                  <div className="font-mono-index text-xs font-semibold">
                    Import Preview · {importPreview.already_imported ? "Already imported checksum" : "Ready to stage"}
                  </div>
                  <button
                    type="button"
                    disabled={importBusy || !stagedPath}
                    onClick={handleCommitStagedImport}
                    className="rounded-md bg-[var(--ink)] px-3.5 py-1.5 text-xs font-medium text-[var(--bg)] disabled:opacity-40"
                  >
                    {importBusy ? "Committing..." : "Confirm & Import Archive"}
                  </button>
                </div>

                <dl className="grid grid-cols-2 gap-3 text-xs sm:grid-cols-4">
                  <div className="rounded border border-[var(--line)] p-2.5">
                    <dt className="text-[var(--muted)]">Existing</dt>
                    <dd className="font-mono-index mt-0.5 text-base font-semibold">{importPreview.existing_count}</dd>
                  </div>
                  <div className="rounded border border-[var(--line)] p-2.5">
                    <dt className="text-[var(--muted)]">Newly Discovered</dt>
                    <dd className="font-mono-index mt-0.5 text-base font-semibold text-emerald-400">
                      {importPreview.new_count}
                    </dd>
                  </div>
                  <div className="rounded border border-[var(--line)] p-2.5">
                    <dt className="text-[var(--muted)]">Duplicates</dt>
                    <dd className="font-mono-index mt-0.5 text-base font-semibold">{importPreview.duplicate_count}</dd>
                  </div>
                  <div className="rounded border border-[var(--line)] p-2.5">
                    <dt className="text-[var(--muted)]">Conflicts / Gaps</dt>
                    <dd className="font-mono-index mt-0.5 text-base font-semibold text-amber-400">
                      {importPreview.conflicting_records.length} / {importPreview.missing_days.length}
                    </dd>
                  </div>
                </dl>

                {importPreview.unrecognized_captions.length > 0 && (
                  <p className="text-xs text-amber-400">
                    {importPreview.unrecognized_captions.length} caption(s) unrecognized and flagged for review.
                  </p>
                )}
              </div>
            )}
          </section>

          <div className="flex flex-wrap items-center justify-between gap-3">
            <h2 className="font-display text-2xl">Export Import History</h2>
            <button
              type="button"
              onClick={() => handleQueueJob("collect_google_drive", {}, true)}
              className="rounded-md bg-[var(--ink)] px-4 py-2 text-xs font-medium text-[var(--bg)]"
            >
              Poll Google Drive Now
            </button>
          </div>

          <div className="overflow-x-auto rounded-xl border border-[var(--line)] bg-[var(--surface)]">
            <table className="w-full text-left text-xs">
              <thead className="border-b border-[var(--line)] bg-[var(--bg)] text-[var(--muted)]">
                <tr>
                  <th className="px-4 py-3">Source</th>
                  <th className="px-4 py-3">Status</th>
                  <th className="px-4 py-3">Found / Added / Skipped</th>
                  <th className="px-4 py-3">Warnings</th>
                  <th className="px-4 py-3">Started</th>
                  <th className="px-4 py-3">Action</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-[var(--line)]">
                {data.imports.map((imp) => (
                  <tr key={imp.id}>
                    <td className="font-mono-index px-4 py-3">{imp.sourceName}</td>
                    <td className="font-mono-index px-4 py-3">{imp.importStatus}</td>
                    <td className="font-mono-index px-4 py-3">
                      {imp.recordsFound} / {imp.recordsAdded} / {imp.recordsSkipped}
                    </td>
                    <td className="font-mono-index px-4 py-3">{imp.warningsCount}</td>
                    <td className="font-mono-index px-4 py-3 text-[var(--muted)]">{imp.startedAt.slice(0, 19)}</td>
                    <td className="px-4 py-3">
                      <button
                        type="button"
                        onClick={() => handleQueueJob("recalculate_chronology", { importId: imp.id })}
                        className="rounded border border-[var(--line)] px-2.5 py-1 text-[11px] hover:border-[var(--accent)]"
                      >
                        Revalidate
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}

      {/* TAB: PROCESSING & BACKUPS */}
      {tab === "processing" && (
        <div className="mt-8 space-y-8">
          <div className="flex flex-wrap items-center justify-between gap-4 rounded-xl border border-[var(--line)] bg-[var(--surface)] p-4">
            <div>
              <h2 className="text-xs font-medium text-[var(--ink)]">Archive Backup Ledger</h2>
              <p className="font-mono-index mt-1 text-xs text-[var(--muted)]">
                {data.backupStatus.backupCount > 0
                  ? `${data.backupStatus.backupCount} backups · Latest: ${data.backupStatus.latestFileName} (${formatBytes(data.backupStatus.latestSizeBytes)})`
                  : "No backups recorded in data/backups yet."}
              </p>
            </div>
            <span className="font-mono-index text-[11px] text-[var(--muted)]">
              {data.backupStatus.latestCreatedAt ? data.backupStatus.latestCreatedAt.slice(0, 19) : "—"}
            </span>
          </div>

          <div className="grid grid-cols-1 gap-4 sm:grid-cols-3">
            {[
              { jobType: "generate_thumbnails", label: "Regenerate Thumbnails", icon: Archive },
              { jobType: "generate_monthly_composites", label: "Regenerate Monthly Composites", icon: Archive },
              { jobType: "generate_annual_composites", label: "Generate Yearly Composites", icon: Archive },
              { jobType: "render_videos", label: "Generate Chronological & Moving Films", icon: Film },
              { jobType: "reprocess_alignment", label: "Reprocess Face Alignment", icon: RefreshCw },
              { jobType: "backup_archive", label: "Create Verified Archive Backup", icon: Database },
            ].map((action) => {
              const Icon = action.icon;
              return (
                <button
                  key={action.jobType}
                  type="button"
                  onClick={() => handleQueueJob(action.jobType)}
                  className="flex items-center gap-3 rounded-xl border border-[var(--line)] bg-[var(--surface)] p-4 text-left text-xs font-medium transition-colors hover:border-[var(--accent)]"
                >
                  <Icon className="h-4 w-4 text-[var(--accent)]" aria-hidden="true" />
                  <span>{action.label}</span>
                </button>
              );
            })}
          </div>

          <section className="rounded-xl border border-[var(--line)] bg-[var(--surface)] p-5">
            <h2 className="text-sm font-medium">Processing Job Queue</h2>
            {data.jobs.length === 0 ? (
              <p className="mt-3 text-xs text-[var(--muted)]">No queued jobs yet.</p>
            ) : (
              <div className="mt-4 space-y-2 text-xs">
                {data.jobs.map((j) => (
                  <div
                    key={j.id}
                    className="flex flex-wrap items-center justify-between gap-2 rounded border border-[var(--line)] bg-[var(--bg)] px-3 py-2"
                  >
                    <span className="font-mono-index font-semibold">{j.jobType}</span>
                    <span className="font-mono-index text-[var(--muted)]">{j.status}</span>
                    <span className="font-mono-index text-[var(--muted)]">{j.createdAt.slice(0, 19)}</span>
                  </div>
                ))}
              </div>
            )}
          </section>
        </div>
      )}

      {/* TAB: CONFIGURATION */}
      {tab === "config" && (
        <form
          onSubmit={handleSaveSettings}
          className="mt-8 grid max-w-2xl gap-4 rounded-xl border border-[var(--line)] bg-[var(--surface)] p-6"
        >
          <h2 className="flex items-center gap-2 font-display text-2xl">
            <Settings className="h-5 w-5 text-[var(--accent)]" aria-hidden="true" />
            <span>Archive Configuration</span>
          </h2>

          <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
            <div>
              <label htmlFor="cfg-start" className="mb-1 block text-xs text-[var(--muted)]">
                Project Start Date
              </label>
              <input
                id="cfg-start"
                type="date"
                value={cfgStart}
                onChange={(e) => setCfgStart(e.target.value)}
                className="font-mono-index min-h-9 w-full rounded border border-[var(--line)] bg-[var(--bg)] px-3 text-xs"
              />
            </div>

            <div>
              <label htmlFor="cfg-tz" className="mb-1 block text-xs text-[var(--muted)]">
                Project Timezone
              </label>
              <input
                id="cfg-tz"
                type="text"
                value={cfgTz}
                onChange={(e) => setCfgTz(e.target.value)}
                className="font-mono-index min-h-9 w-full rounded border border-[var(--line)] bg-[var(--bg)] px-3 text-xs"
              />
            </div>

            <div>
              <label htmlFor="cfg-edition" className="mb-1 block text-xs text-[var(--muted)]">
                Current Edition Year
              </label>
              <input
                id="cfg-edition"
                type="number"
                value={cfgEdition}
                onChange={(e) => setCfgEdition(e.target.value)}
                className="font-mono-index min-h-9 w-full rounded border border-[var(--line)] bg-[var(--bg)] px-3 text-xs"
              />
            </div>

            <div>
              <label htmlFor="cfg-poll" className="mb-1 block text-xs text-[var(--muted)]">
                Google Drive Polling Interval (seconds)
              </label>
              <input
                id="cfg-poll"
                type="number"
                min={300}
                value={cfgPoll}
                onChange={(e) => setCfgPoll(e.target.value)}
                className="font-mono-index min-h-9 w-full rounded border border-[var(--line)] bg-[var(--bg)] px-3 text-xs"
              />
            </div>
          </div>

          <div>
            <label htmlFor="cfg-drive" className="mb-1 block text-xs text-[var(--muted)]">
              Google Drive Export Folder ID
            </label>
            <input
              id="cfg-drive"
              type="text"
              value={cfgDrive}
              onChange={(e) => setCfgDrive(e.target.value)}
              placeholder="Paste Google Drive folder ID or rclone subpath"
              className="font-mono-index min-h-9 w-full rounded border border-[var(--line)] bg-[var(--bg)] px-3 text-xs"
            />
          </div>

          <label className="flex items-center gap-2 text-xs text-[var(--ink)]">
            <input
              type="checkbox"
              checked={cfgAutoPub}
              onChange={(e) => setCfgAutoPub(e.target.checked)}
            />
            <span>Automatically publish newly imported verified records (conflicts always remain pending)</span>
          </label>

          <fieldset className="mt-2 space-y-3 rounded-lg border border-[var(--line)] bg-[var(--bg)]/50 p-4">
            <legend className="flex items-center gap-1.5 px-1 text-xs font-medium text-[var(--ink)]">
              <Bell className="h-3.5 w-3.5 text-[var(--accent)]" aria-hidden="true" />
              <span>Alert & Notification Preferences</span>
            </legend>
            <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
              <div>
                <label htmlFor="cfg-notif-channel" className="mb-1 block text-xs text-[var(--muted)]">
                  Notification Channel
                </label>
                <select
                  id="cfg-notif-channel"
                  value={cfgNotifChannel}
                  onChange={(e) => setCfgNotifChannel(e.target.value)}
                  className="min-h-9 w-full rounded border border-[var(--line)] bg-[var(--bg)] px-3 text-xs"
                >
                  <option value="all">Telegram + Email</option>
                  <option value="telegram">Telegram Only</option>
                  <option value="email">Email Only</option>
                  <option value="none">Log Only (Quiet)</option>
                </select>
              </div>
              <div>
                <label htmlFor="cfg-tg-chat" className="mb-1 block text-xs text-[var(--muted)]">
                  Telegram Chat ID
                </label>
                <input
                  id="cfg-tg-chat"
                  type="text"
                  value={cfgTelegramChat}
                  onChange={(e) => setCfgTelegramChat(e.target.value)}
                  placeholder="Configured via env or override"
                  className="font-mono-index min-h-9 w-full rounded border border-[var(--line)] bg-[var(--bg)] px-3 text-xs"
                />
              </div>
              <div>
                <label htmlFor="cfg-email-to" className="mb-1 block text-xs text-[var(--muted)]">
                  Alert Recipient Email
                </label>
                <input
                  id="cfg-email-to"
                  type="email"
                  value={cfgEmailTo}
                  onChange={(e) => setCfgEmailTo(e.target.value)}
                  placeholder="owner@example.com"
                  className="min-h-9 w-full rounded border border-[var(--line)] bg-[var(--bg)] px-3 text-xs"
                />
              </div>
            </div>
          </fieldset>

          <button
            type="submit"
            className="mt-2 min-h-10 w-fit rounded-md bg-[var(--ink)] px-5 text-xs font-medium text-[var(--bg)]"
          >
            Save Configuration
          </button>
        </form>
      )}
    </div>
  );
}
