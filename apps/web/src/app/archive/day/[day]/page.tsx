import type { Metadata } from "next";
import Link from "next/link";
import { notFound } from "next/navigation";
import { ArrowLeft, ArrowRight, GitCompare } from "lucide-react";
import { ShareButton } from "@/components/ShareButton";
import { getPublicPhotoByDay } from "@/lib/archive-store";

export const dynamic = "force-dynamic";

export async function generateMetadata({
  params,
}: {
  params: Promise<{ day: string }>;
}): Promise<Metadata> {
  const { day } = await params;
  const dayNum = Number(day);
  if (!Number.isInteger(dayNum) || dayNum < 1) {
    return { title: "Day Not Found | SAME.FACE.EVERYDAY" };
  }
  const detail = await getPublicPhotoByDay(dayNum);
  if (!detail) {
    return { title: `Day ${dayNum} | SAME.FACE.EVERYDAY` };
  }
  return {
    title: `Day ${detail.photo.dayNumber} (${detail.photo.captureDate}) | SAME.FACE.EVERYDAY`,
    description: detail.photo.caption || `Self-portrait Day ${detail.photo.dayNumber} from the SAME.FACE.EVERYDAY archive.`,
  };
}

export default async function IndividualDayPage({
  params,
}: {
  params: Promise<{ day: string }>;
}) {
  const { day } = await params;
  const dayNum = Number(day);
  if (!Number.isInteger(dayNum) || dayNum < 1) {
    notFound();
  }

  const detail = await getPublicPhotoByDay(dayNum);
  if (!detail) {
    notFound();
  }

  const { photo, previousDay, nextDay } = detail;
  const metaEntries = Object.entries(photo.cameraMetadata).filter(
    ([k]) => !["Device ID", "Latitude", "Longitude"].includes(k)
  );

  return (
    <div className="mx-auto max-w-6xl px-4 py-12 sm:px-6 lg:px-8">
      <div className="mb-8 flex flex-wrap items-center justify-between gap-4">
        <Link
          href="/archive"
          className="inline-flex items-center gap-2 text-sm text-[var(--muted)] hover:text-[var(--ink)]"
        >
          <ArrowLeft className="h-4 w-4" aria-hidden="true" />
          <span>Back to Archive</span>
        </Link>

        <div className="flex items-center gap-2">
          <Link
            href={`/compare?a=1&b=${photo.dayNumber}`}
            className="inline-flex min-h-10 items-center gap-2 rounded-md border border-[var(--line)] px-4 py-2 text-xs font-medium text-[var(--ink)] hover:border-[var(--accent)]"
          >
            <GitCompare className="h-3.5 w-3.5" aria-hidden="true" />
            <span>Compare with Day 1</span>
          </Link>
          <ShareButton />
        </div>
      </div>

      <div className="grid grid-cols-1 gap-10 lg:grid-cols-12">
        <div className="lg:col-span-7">
          <figure className="overflow-hidden rounded-xl border border-[var(--line)] bg-[var(--surface)]">
            <img
              src={photo.displayUrl}
              alt={`Portrait on Day ${photo.dayNumber}, ${photo.captureDate}`}
              width={photo.width ?? 1024}
              height={photo.height ?? 1024}
              fetchPriority="high"
              className="w-full object-contain"
            />
          </figure>
        </div>

        <div className="flex flex-col justify-between gap-8 lg:col-span-5">
          <div>
            <h1
              className="font-display font-normal leading-none tracking-[-0.02em]"
              style={{ fontSize: "clamp(2.5rem, 1.5rem + 3vw, 4.25rem)" }}
            >
              Day {photo.dayNumber}
            </h1>
            <p className="font-mono-index mt-3 text-sm text-[var(--accent)]">{photo.captureDate}</p>

            <div className="mt-6 border-t border-[var(--line)] pt-6">
              <h2 className="text-xs font-medium text-[var(--muted)]">Original Caption</h2>
              <p className="mt-2 font-display text-2xl italic text-[var(--ink)]">
                &ldquo;{photo.caption}&rdquo;
              </p>
              {photo.extraText && (
                <p className="mt-2 text-sm text-[var(--muted)]">Note: {photo.extraText}</p>
              )}
            </div>

            {metaEntries.length > 0 && (
              <div className="mt-8 border-t border-[var(--line)] pt-6">
                <h2 className="text-xs font-medium text-[var(--muted)]">Approved Camera Metadata</h2>
                <dl className="mt-3 grid grid-cols-2 gap-3">
                  {metaEntries.map(([key, value]) => (
                    <div key={key} className="rounded-md border border-[var(--line)] bg-[var(--surface)] p-3">
                      <dt className="text-[11px] text-[var(--muted)]">{key}</dt>
                      <dd className="font-mono-index mt-1 truncate text-xs text-[var(--ink)]">{value}</dd>
                    </div>
                  ))}
                </dl>
              </div>
            )}
          </div>

          <nav aria-label="Adjacent days" className="grid grid-cols-2 gap-3 border-t border-[var(--line)] pt-6">
            {previousDay !== null ? (
              <Link
                href={`/archive/day/${previousDay}`}
                className="flex items-center gap-2 rounded-lg border border-[var(--line)] bg-[var(--surface)] px-4 py-3 text-sm hover:border-[var(--accent)]"
              >
                <ArrowLeft className="h-4 w-4 text-[var(--muted)]" aria-hidden="true" />
                <div>
                  <div className="text-[11px] text-[var(--muted)]">Previous</div>
                  <div className="font-mono-index font-medium">Day {previousDay}</div>
                </div>
              </Link>
            ) : (
              <div />
            )}

            {nextDay !== null ? (
              <Link
                href={`/archive/day/${nextDay}`}
                className="flex items-center justify-end gap-2 rounded-lg border border-[var(--line)] bg-[var(--surface)] px-4 py-3 text-right text-sm hover:border-[var(--accent)]"
              >
                <div>
                  <div className="text-[11px] text-[var(--muted)]">Next</div>
                  <div className="font-mono-index font-medium">Day {nextDay}</div>
                </div>
                <ArrowRight className="h-4 w-4 text-[var(--muted)]" aria-hidden="true" />
              </Link>
            ) : (
              <div />
            )}
          </nav>
        </div>
      </div>
    </div>
  );
}
