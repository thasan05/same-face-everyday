import Link from "next/link";
import { listCompositeArtifacts, listPublicPhotos } from "@/lib/archive-store";

export const dynamic = "force-dynamic";

export default async function EvolutionPage() {
  const [artifacts, photos] = await Promise.all([listCompositeArtifacts(), listPublicPhotos()]);

  const rolling = artifacts.filter((a) => a.kind === "rolling_average");
  const monthly = artifacts.filter((a) => a.kind === "monthly_composite");
  const annual = artifacts.filter((a) => a.kind === "annual_composite");
  const movingFilms = artifacts.filter(
    (a) => a.kind === "video" && (a.metadata.variant === "30d_moving_avg" || a.metadata.variant === "60d_moving_avg")
  );
  const milestoneOriginals = [0, Math.floor(photos.length / 3), Math.floor((2 * photos.length) / 3), photos.length - 1]
    .filter((idx, pos, arr) => idx >= 0 && idx < photos.length && arr.indexOf(idx) === pos)
    .map((idx) => photos[idx]);

  return (
    <div className="mx-auto max-w-7xl px-4 py-12 sm:px-6 lg:px-8">
      <div className="border-b border-[var(--line)] pb-8">
        <h1
          className="font-display font-normal leading-none"
          style={{ fontSize: "clamp(2.25rem, 1.4rem + 2.5vw, 4rem)" }}
        >
          Face Evolution
        </h1>
        <p className="mt-3 max-w-[68ch] text-sm leading-relaxed text-[var(--muted)]">
          All composites below are deterministic arithmetic pixel averages computed from ocular-aligned verified
          photographs. No generative AI models or synthetic facial reconstructions are ever used.
        </p>
      </div>

      {/* Original Milestone Benchmarks */}
      {milestoneOriginals.length > 0 && (
        <section className="mt-12">
          <h2 className="font-display text-3xl">Original Unaltered Milestones</h2>
          <div className="mt-6 grid grid-cols-2 gap-4 md:grid-cols-4">
            {milestoneOriginals.map((p) => (
              <Link
                key={p.id}
                href={`/archive/day/${p.dayNumber}`}
                className="overflow-hidden rounded-lg border border-[var(--line)] bg-[var(--surface)]"
              >
                <img
                  src={p.thumbnailUrl}
                  alt={`Original portrait Day ${p.dayNumber}`}
                  width={480}
                  height={480}
                  loading="lazy"
                  className="aspect-square w-full object-cover"
                />
                <div className="p-3">
                  <div className="font-mono-index text-xs font-semibold">DAY {p.dayNumber} · ORIGINAL</div>
                  <div className="font-mono-index text-[11px] text-[var(--muted)]">{p.captureDate}</div>
                </div>
              </Link>
            ))}
          </div>
        </section>
      )}

      {/* Rolling Window Averages */}
      <section className="mt-16 border-t border-[var(--line)] pt-12">
        <h2 className="font-display text-3xl">Rolling Window Averages</h2>
        <p className="mt-2 text-xs text-[var(--muted)]">
          7-day, 30-day, 60-day, and 90-day arithmetic composite windows ending on the latest documented day.
        </p>
        {rolling.length === 0 ? (
          <p className="mt-6 text-sm text-[var(--muted)]">Run processing pipeline to generate rolling averages.</p>
        ) : (
          <div className="mt-6 grid grid-cols-1 gap-6 sm:grid-cols-2 lg:grid-cols-4">
            {rolling.map((item) => (
              <figure
                key={item.id}
                className="overflow-hidden rounded-xl border border-[var(--line)] bg-[var(--surface)]"
              >
                <img
                  src={item.url}
                  alt={`${item.label} computational composite`}
                  width={item.width ?? 768}
                  height={item.height ?? 768}
                  loading="lazy"
                  className="aspect-square w-full object-cover"
                />
                <figcaption className="p-4">
                  <div className="text-sm font-medium">{item.label}</div>
                  <div className="font-mono-index mt-1 text-[11px] text-[var(--muted)]">
                    Computational Composite · {item.frameCount ?? 0} aligned frames
                  </div>
                </figcaption>
              </figure>
            ))}
          </div>
        )}
      </section>

      {/* Moving Average Films */}
      {movingFilms.length > 0 && (
        <section className="mt-16 border-t border-[var(--line)] pt-12">
          <h2 className="font-display text-3xl">Moving Average Films</h2>
          <div className="mt-6 grid grid-cols-1 gap-8 md:grid-cols-2">
            {movingFilms.map((film) => (
              <figure
                key={film.id}
                className="overflow-hidden rounded-xl border border-[var(--line)] bg-[var(--surface)]"
              >
                <video
                  controls
                  preload="none"
                  width={film.width ?? 512}
                  height={film.height ?? 512}
                  className="aspect-square w-full bg-black object-contain"
                >
                  <source src={film.url} type="video/mp4" />
                </video>
                <figcaption className="flex items-center justify-between p-4 text-xs">
                  <span className="font-medium">{film.label}</span>
                  <span className="font-mono-index text-[var(--muted)]">
                    {film.frameCount} frames · Computational Average
                  </span>
                </figcaption>
              </figure>
            ))}
          </div>
        </section>
      )}

      {/* Monthly & Annual Composites */}
      <section className="mt-16 border-t border-[var(--line)] pt-12">
        <h2 className="font-display text-3xl">Monthly &amp; Annual Composites</h2>
        <div className="mt-6 grid grid-cols-2 gap-5 sm:grid-cols-3 lg:grid-cols-4">
          {[...annual, ...monthly].map((comp) => (
            <figure
              key={comp.id}
              className="overflow-hidden rounded-xl border border-[var(--line)] bg-[var(--surface)]"
            >
              <img
                src={comp.url}
                alt={comp.label}
                width={comp.width ?? 768}
                height={comp.height ?? 768}
                loading="lazy"
                className="aspect-square w-full object-cover"
              />
              <figcaption className="p-3.5">
                <div className="text-sm font-medium">{comp.label}</div>
                <div className="font-mono-index mt-1 text-[11px] text-[var(--muted)]">
                  Computational Mean · {comp.frameCount ?? 0} frames
                </div>
              </figcaption>
            </figure>
          ))}
        </div>
      </section>
    </div>
  );
}
