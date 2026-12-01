import type { Metadata } from "next";
import Link from "next/link";
import { getArchiveStats, listCompositeArtifacts, listPublicPhotos } from "@/lib/archive-store";

export const dynamic = "force-dynamic";

export async function generateMetadata({
  params,
}: {
  params: Promise<{ year: string }>;
}): Promise<Metadata> {
  const { year } = await params;
  const parsed = Number(year);
  const yearLabel = Number.isNaN(parsed) ? "2026" : String(parsed);
  return {
    title: `${yearLabel} Annual Edition | SAME.FACE.EVERYDAY`,
    description: `Chronological monthly archive, composite portrait plates, and timelapse film for the ${yearLabel} edition of SAME.FACE.EVERYDAY.`,
  };
}

const MONTH_LABELS = [
  "January",
  "February",
  "March",
  "April",
  "May",
  "June",
  "July",
  "August",
  "September",
  "October",
  "November",
  "December",
];

export default async function AnnualEditionPage({
  params,
}: {
  params: Promise<{ year: string }>;
}) {
  const { year } = await params;
  const targetYear = Number(year);
  const [stats, photos, artifacts] = await Promise.all([
    getArchiveStats(),
    listPublicPhotos({ year: Number.isNaN(targetYear) ? 2026 : targetYear }),
    listCompositeArtifacts(),
  ]);

  const yearStr = String(Number.isNaN(targetYear) ? 2026 : targetYear);
  const docVideo = artifacts.find(
    (a) => a.kind === "video" && a.metadata.variant === "annual_documentary" && a.periodKey === yearStr
  ) ?? artifacts.find((a) => a.kind === "video" && a.metadata.variant === "chronological" && a.periodKey === yearStr);
  const annualComposite = artifacts.find((a) => a.kind === "annual_composite" && a.periodKey === yearStr);
  const annualContactSheet = artifacts.find(
    (a) => a.kind === "contact_sheet" && a.periodKey === yearStr
  );

  const byMonth = new Map<string, typeof photos>();
  for (const p of photos) {
    const ym = p.captureDate.slice(0, 7);
    const list = byMonth.get(ym) ?? [];
    list.push(p);
    byMonth.set(ym, list);
  }

  return (
    <div className="mx-auto max-w-7xl px-4 py-12 sm:px-6 lg:px-8">
      <div className="flex flex-wrap items-end justify-between gap-4 border-b border-[var(--line)] pb-8">
        <div>
          <h1
            className="font-display font-normal leading-none"
            style={{ fontSize: "clamp(2.5rem, 1.5rem + 2.8vw, 4.5rem)" }}
          >
            {yearStr} Edition
          </h1>
          <p className="mt-3 max-w-[65ch] text-sm text-[var(--muted)]">
            Annual exhibition retrospective, documentary sequence, contact sheet, and monthly galleries for {yearStr}.
          </p>
        </div>

        <div className="flex items-center gap-2">
          {stats.editions.map((ed) => (
            <Link
              key={ed}
              href={`/editions/${ed}`}
              className={`font-mono-index min-h-9 rounded-md px-3 py-2 text-xs font-medium ${
                String(ed) === yearStr
                  ? "bg-[var(--ink)] text-[var(--bg)]"
                  : "border border-[var(--line)] text-[var(--muted)] hover:text-[var(--ink)]"
              }`}
            >
              {ed}
            </Link>
          ))}
        </div>
      </div>

      {/* Annual Statistics */}
      <dl className="mt-8 grid grid-cols-2 gap-4 sm:grid-cols-4">
        <div className="rounded-lg border border-[var(--line)] bg-[var(--surface)] p-4">
          <dt className="text-xs text-[var(--muted)]">Documented Days</dt>
          <dd className="font-mono-index mt-1 text-2xl font-medium">{photos.length}</dd>
        </div>
        <div className="rounded-lg border border-[var(--line)] bg-[var(--surface)] p-4">
          <dt className="text-xs text-[var(--muted)]">Months Covered</dt>
          <dd className="font-mono-index mt-1 text-2xl font-medium">{byMonth.size}</dd>
        </div>
        <div className="rounded-lg border border-[var(--line)] bg-[var(--surface)] p-4">
          <dt className="text-xs text-[var(--muted)]">First Frame</dt>
          <dd className="font-mono-index mt-1 text-lg font-medium">
            {photos[0] ? `Day ${photos[0].dayNumber}` : "—"}
          </dd>
        </div>
        <div className="rounded-lg border border-[var(--line)] bg-[var(--surface)] p-4">
          <dt className="text-xs text-[var(--muted)]">Latest Frame</dt>
          <dd className="font-mono-index mt-1 text-lg font-medium">
            {photos[photos.length - 1] ? `Day ${photos[photos.length - 1].dayNumber}` : "—"}
          </dd>
        </div>
      </dl>

      {/* Annual Documentary + Composite */}
      <div className="mt-12 grid grid-cols-1 gap-8 lg:grid-cols-12">
        <div className="lg:col-span-7">
          <h2 className="font-display text-3xl">{yearStr} Documentary</h2>
          <div className="mt-4 overflow-hidden rounded-xl border border-[var(--line)] bg-black">
            {docVideo ? (
              <video
                controls
                preload="none"
                width={docVideo.width ?? 720}
                height={docVideo.height ?? 720}
                poster={annualComposite?.url}
                className="aspect-square w-full object-contain"
              >
                <source src={docVideo.url} type="video/mp4" />
              </video>
            ) : (
              <div className="flex aspect-video items-center justify-center p-8 text-sm text-[var(--muted)]">
                No annual film rendered for {yearStr} yet.
              </div>
            )}
          </div>
        </div>

        <div className="lg:col-span-5">
          <h2 className="font-display text-3xl">Annual Composite Portrait</h2>
          {annualComposite ? (
            <figure className="mt-4 overflow-hidden rounded-xl border border-[var(--line)] bg-[var(--surface)]">
              <img
                src={annualComposite.url}
                alt={`${yearStr} Annual Composite Portrait`}
                width={annualComposite.width ?? 768}
                height={annualComposite.height ?? 768}
                loading="lazy"
                className="aspect-square w-full object-cover"
              />
              <figcaption className="p-4 text-xs text-[var(--muted)]">
                Arithmetic mean across {annualComposite.frameCount ?? photos.length} eye-aligned portraits from{" "}
                {yearStr}.
              </figcaption>
            </figure>
          ) : (
            <div className="mt-4 rounded-xl border border-dashed border-[var(--line)] p-8 text-sm text-[var(--muted)]">
              Annual composite pending processing.
            </div>
          )}

          <div className="mt-6 rounded-xl border border-[var(--line)] bg-[var(--surface)] p-5">
            <h3 className="font-display text-2xl">Retrospective Notes</h3>
            <p className="mt-2 text-sm leading-relaxed text-[var(--muted)]">
              Beginning January 1, {yearStr}, every self-portrait was captured once per calendar day and cataloged by
              sequential project day number without resetting at month or year boundaries.
            </p>
          </div>
        </div>
      </div>

      {/* Annual Contact Sheet */}
      {annualContactSheet && (
        <section className="mt-16 border-t border-[var(--line)] pt-12">
          <h2 className="font-display text-3xl">{yearStr} Contact Sheet</h2>
          <div className="mt-6 overflow-hidden rounded-xl border border-[var(--line)] bg-[#0b0c0e]">
            <img
              src={annualContactSheet.url}
              alt={`${yearStr} Annual Contact Sheet`}
              width={annualContactSheet.width ?? 1600}
              height={annualContactSheet.height ?? 1600}
              loading="lazy"
              className="w-full object-contain"
            />
          </div>
        </section>
      )}

      {/* Monthly Galleries */}
      <section className="mt-16 border-t border-[var(--line)] pt-12">
        <h2 className="font-display text-3xl">Monthly Galleries</h2>
        <div className="mt-6 grid gap-10">
          {Array.from(byMonth.entries())
            .sort(([a], [b]) => a.localeCompare(b))
            .map(([ym, items]) => {
              const monIdx = Number(ym.slice(5, 7)) - 1;
              const mComp = artifacts.find(
                (a) => a.kind === "monthly_composite" && a.periodKey === ym
              );
              const mSheet = artifacts.find(
                (a) => a.kind === "contact_sheet" && a.periodKey === ym
              );
              return (
                <div key={ym} className="rounded-xl border border-[var(--line)] bg-[var(--surface)] p-5">
                  <div className="flex flex-wrap items-baseline justify-between gap-2 border-b border-[var(--line)] pb-4">
                    <h3 className="font-display text-2xl">
                      {MONTH_LABELS[monIdx] ?? ym} {yearStr}
                    </h3>
                    <span className="font-mono-index text-xs text-[var(--muted)]">
                      {items.length} frames · Days {items[0]?.dayNumber}–{items[items.length - 1]?.dayNumber}
                    </span>
                  </div>

                  <div className="mt-5 grid grid-cols-1 gap-6 lg:grid-cols-12">
                    {mComp && (
                      <div className="lg:col-span-3">
                        <img
                          src={mComp.url}
                          alt={`${ym} monthly composite`}
                          width={400}
                          height={400}
                          loading="lazy"
                          className="aspect-square w-full rounded-lg border border-[var(--line)] object-cover"
                        />
                        <div className="font-mono-index mt-2 text-[11px] text-[var(--muted)]">
                          Monthly Composite ({items.length}d)
                        </div>
                      </div>
                    )}

                    <div className={mComp ? "lg:col-span-9" : "lg:col-span-12"}>
                      <div className="grid grid-cols-5 gap-2 sm:grid-cols-8 md:grid-cols-10">
                        {items.map((p) => (
                          <Link
                            key={p.id}
                            href={`/archive/day/${p.dayNumber}`}
                            title={`Day ${p.dayNumber} · ${p.captureDate}`}
                            className="group overflow-hidden rounded border border-[var(--line)] bg-[var(--bg)]"
                          >
                            <img
                              src={p.thumbnailUrl}
                              alt={`Day ${p.dayNumber}`}
                              width={160}
                              height={160}
                              loading="lazy"
                              className="aspect-square w-full object-cover transition-transform group-hover:scale-105"
                            />
                          </Link>
                        ))}
                      </div>
                      {mSheet && (
                        <div className="mt-3 text-right">
                          <a
                            href={mSheet.url}
                            target="_blank"
                            rel="noreferrer"
                            className="font-mono-index text-xs text-[var(--accent)] hover:underline"
                          >
                            Open Full {MONTH_LABELS[monIdx]} Contact Sheet →
                          </a>
                        </div>
                      )}
                    </div>
                  </div>
                </div>
              );
            })}
        </div>
      </section>
    </div>
  );
}
