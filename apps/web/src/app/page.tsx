import Link from "next/link";
import { ArrowRight, Calendar, Film, GitCompare, Grid, Layers, SlidersHorizontal } from "lucide-react";
import { getArchiveStats, listCompositeArtifacts, listPublicPhotos } from "@/lib/archive-store";

export const dynamic = "force-dynamic";

export default async function HomePage() {
  const [stats, photos, artifacts] = await Promise.all([
    getArchiveStats(),
    listPublicPhotos(),
    listCompositeArtifacts(),
  ]);

  const latest = photos.length > 0 ? photos[photos.length - 1] : null;
  const first = photos.length > 0 ? photos[0] : null;
  const recentSix = photos.slice(-6).reverse();
  const chronologicalFilm = artifacts.find(
    (a) => a.kind === "video" && a.metadata.variant === "chronological"
  );
  const annualComposite = artifacts.find((a) => a.kind === "annual_composite");

  return (
    <div className="bg-[var(--bg)] text-[var(--ink)]">
      {/* Full-screen exhibition hero */}
      <section className="mx-auto grid min-h-[calc(100dvh-64px)] max-w-7xl grid-cols-1 items-center gap-10 px-4 py-10 sm:px-6 lg:grid-cols-12 lg:gap-12 lg:px-8">
        <div className="lg:col-span-6">
          <h1
            className="font-display font-normal leading-[0.95] tracking-[-0.03em] text-[var(--ink)]"
            style={{ fontSize: "clamp(2.75rem, 1.5rem + 4.2vw, 5.75rem)" }}
          >
            SAME.FACE.
            <br />
            <span className="italic text-[var(--accent)]">EVERYDAY</span>
          </h1>

          <p className="mt-6 max-w-[42ch] font-display text-2xl italic text-[var(--ink)]/90 sm:text-3xl">
            &ldquo;One face. Every day. Time keeps moving.&rdquo;
          </p>

          <p className="mt-5 max-w-[60ch] text-base leading-relaxed text-[var(--muted)]">
            A permanent, unscripted daily self-portrait archive begun on January 1, 2026. Every photograph is
            indexed by sequential project day and verified capture date, preserving raw human continuity across
            months and years.
          </p>

          {/* Compact exhibition telemetry */}
          <dl className="mt-8 grid grid-cols-3 gap-4 border-y border-[var(--line)] py-5">
            <div>
              <dt className="text-xs text-[var(--muted)]">Started</dt>
              <dd className="font-mono-index mt-1 text-sm font-medium sm:text-base">
                {stats.projectStartDate}
              </dd>
            </div>
            <div>
              <dt className="text-xs text-[var(--muted)]">Current Day</dt>
              <dd className="font-mono-index mt-1 text-sm font-medium sm:text-base">
                Day {String(stats.currentDayNumber).padStart(3, "0")}
              </dd>
            </div>
            <div>
              <dt className="text-xs text-[var(--muted)]">Verified Portraits</dt>
              <dd className="font-mono-index mt-1 text-sm font-medium sm:text-base">
                {stats.totalVerifiedPhotos}
              </dd>
            </div>
          </dl>

          <div className="mt-8 flex flex-wrap items-center gap-3">
            <Link
              href="/archive"
              className="inline-flex min-h-11 items-center gap-2 rounded-md bg-[var(--ink)] px-5 py-2.5 text-sm font-medium text-[var(--bg)] transition-opacity hover:opacity-90"
            >
              <span>Enter the Archive</span>
              <ArrowRight className="h-4 w-4" aria-hidden="true" />
            </Link>
            <Link
              href="/timeline"
              className="inline-flex min-h-11 items-center gap-2 rounded-md border border-[var(--line)] px-5 py-2.5 text-sm font-medium text-[var(--ink)] transition-colors hover:bg-[var(--surface-elevated)]"
            >
              <span>Scrub Timeline</span>
            </Link>
            {first && latest && (
              <Link
                href={`/compare?a=${first.dayNumber}&b=${latest.dayNumber}`}
                className="inline-flex min-h-11 items-center gap-2 rounded-md border border-[var(--line)] px-5 py-2.5 text-sm font-medium text-[var(--muted)] transition-colors hover:text-[var(--ink)]"
              >
                <span>Day {first.dayNumber} vs Day {latest.dayNumber}</span>
              </Link>
            )}
          </div>
        </div>

        {/* Hero Artifact Frame */}
        <div className="lg:col-span-6">
          {latest ? (
            <figure className="overflow-hidden rounded-xl border border-[var(--line)] bg-[var(--surface)]">
              <Link href={`/archive/day/${latest.dayNumber}`} className="block aspect-square overflow-hidden">
                <img
                  src={latest.displayUrl}
                  alt={`Portrait on Day ${latest.dayNumber}, ${latest.captureDate}`}
                  width={latest.width ?? 1024}
                  height={latest.height ?? 1024}
                  fetchPriority="high"
                  className="h-full w-full object-cover"
                />
              </Link>
              <figcaption className="flex items-center justify-between gap-4 border-t border-[var(--line)] px-4 py-3 text-xs">
                <span className="font-mono-index font-medium text-[var(--ink)]">
                  DAY {String(latest.dayNumber).padStart(3, "0")}
                </span>
                <span className="truncate text-[var(--muted)]">{latest.caption}</span>
                <span className="font-mono-index shrink-0 text-[var(--muted)]">{latest.captureDate}</span>
              </figcaption>
            </figure>
          ) : (
            <div className="flex aspect-square items-center justify-center rounded-xl border border-dashed border-[var(--line)] bg-[var(--surface)] p-8 text-center text-sm text-[var(--muted)]">
              Import an Instagram archive to display the exhibition hero portrait.
            </div>
          )}
        </div>
      </section>

      {/* Latest Portraits Strip */}
      {recentSix.length > 0 && (
        <section className="border-t border-[var(--line)] py-20">
          <div className="mx-auto max-w-7xl px-4 sm:px-6 lg:px-8">
            <div className="flex flex-wrap items-end justify-between gap-4">
              <h2 className="font-display text-3xl sm:text-4xl">Recent Arrivals</h2>
              <Link
                href="/archive"
                className="inline-flex items-center gap-1.5 text-sm text-[var(--muted)] hover:text-[var(--ink)]"
              >
                <span>Browse all {stats.totalPublishedPhotos} days</span>
                <ArrowRight className="h-4 w-4" aria-hidden="true" />
              </Link>
            </div>

            <div className="mt-8 grid grid-cols-2 gap-4 sm:grid-cols-3 lg:grid-cols-6">
              {recentSix.map((item) => (
                <Link
                  key={item.id}
                  href={`/archive/day/${item.dayNumber}`}
                  className="group overflow-hidden rounded-lg border border-[var(--line)] bg-[var(--surface)] transition-colors hover:border-[var(--accent)]"
                >
                  <div className="aspect-square overflow-hidden bg-[var(--surface-elevated)]">
                    <img
                      src={item.thumbnailUrl}
                      alt={`Day ${item.dayNumber}, ${item.captureDate}`}
                      width={480}
                      height={480}
                      loading="lazy"
                      className="h-full w-full object-cover transition-transform duration-300 group-hover:scale-[1.02]"
                    />
                  </div>
                  <div className="p-2.5">
                    <div className="font-mono-index text-xs font-medium text-[var(--ink)]">
                      DAY {String(item.dayNumber).padStart(3, "0")}
                    </div>
                    <div className="font-mono-index mt-0.5 text-[11px] text-[var(--muted)]">
                      {item.captureDate}
                    </div>
                  </div>
                </Link>
              ))}
            </div>
          </div>
        </section>
      )}

      {/* Screening Room & Spatial Pathways */}
      <section className="border-t border-[var(--line)] bg-[var(--surface)]/50 py-20">
        <div className="mx-auto grid max-w-7xl grid-cols-1 gap-8 px-4 sm:px-6 lg:grid-cols-12 lg:px-8">
          <div className="lg:col-span-7">
            <h2 className="font-display text-3xl sm:text-4xl">The 2026 Chronological Film</h2>
            <p className="mt-3 max-w-[60ch] text-sm leading-relaxed text-[var(--muted)]">
              Every verified frame aligned by ocular geometry and sequenced day-by-day without generative
              interpolation.
            </p>
            <div className="mt-6 overflow-hidden rounded-xl border border-[var(--line)] bg-[var(--bg)]">
              {chronologicalFilm ? (
                <video
                  controls
                  preload="none"
                  width={chronologicalFilm.width ?? 720}
                  height={chronologicalFilm.height ?? 720}
                  poster={annualComposite?.url ?? latest?.displayUrl}
                  className="aspect-square w-full bg-black object-contain"
                >
                  <source src={chronologicalFilm.url} type="video/mp4" />
                </video>
              ) : (
                <div className="flex aspect-video items-center justify-center p-8 text-sm text-[var(--muted)]">
                  Chronological film will appear here once processing completes.
                </div>
              )}
            </div>
          </div>

          <div className="flex flex-col justify-between gap-4 lg:col-span-5">
            <h2 className="font-display text-3xl sm:text-4xl">Museum Rooms</h2>
            <div className="grid gap-3">
              {[
                {
                  href: "/archive",
                  icon: Calendar,
                  title: "Chronological Archive",
                  desc: "Filter by year, month, or day index with full-screen keyboard lightbox.",
                },
                {
                  href: "/timeline",
                  icon: SlidersHorizontal,
                  title: "Interactive Timeline",
                  desc: "Drag smoothly across every documented day from Day 1 forward.",
                },
                {
                  href: "/compare",
                  icon: GitCompare,
                  title: "Comparison Studio",
                  desc: "Synchronized zoom, split curtain slider, and shareable comparison URLs.",
                },
                {
                  href: "/evolution",
                  icon: Layers,
                  title: "Face Evolution",
                  desc: "7, 30, 60, and 90-day computational composites and rolling films.",
                },
                {
                  href: "/wall",
                  icon: Grid,
                  title: "Infinite Portrait Wall",
                  desc: "Zoomable high-density photographic mosaic across the entire archive.",
                },
                {
                  href: "/editions/2026",
                  icon: Film,
                  title: "2026 Annual Edition",
                  desc: "Contact sheets, monthly retrospectives, and documentary screening.",
                },
              ].map((room) => {
                const Icon = room.icon;
                return (
                  <Link
                    key={room.href}
                    href={room.href}
                    className="flex items-start gap-4 rounded-lg border border-[var(--line)] bg-[var(--bg)] p-4 transition-colors hover:border-[var(--accent)]"
                  >
                    <Icon className="mt-0.5 h-5 w-5 shrink-0 text-[var(--accent)]" aria-hidden="true" />
                    <div>
                      <div className="text-sm font-medium text-[var(--ink)]">{room.title}</div>
                      <p className="mt-0.5 text-xs text-[var(--muted)]">{room.desc}</p>
                    </div>
                  </Link>
                );
              })}
            </div>
          </div>
        </div>
      </section>
    </div>
  );
}
