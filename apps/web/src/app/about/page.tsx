import Link from "next/link";
import { getArchiveStats } from "@/lib/archive-store";

export const dynamic = "force-dynamic";

export default async function AboutPage() {
  const stats = await getArchiveStats();

  return (
    <article className="mx-auto max-w-4xl px-4 py-14 sm:px-6 lg:px-8">
      <h1
        className="font-display font-normal leading-[0.98]"
        style={{ fontSize: "clamp(2.5rem, 1.5rem + 2.8vw, 4.25rem)" }}
      >
        About SAME.FACE.EVERYDAY
      </h1>

      <p className="mt-6 font-display text-2xl italic text-[var(--accent)]">
        &ldquo;One face. Every day. Time keeps moving.&rdquo;
      </p>

      <div className="mt-10 space-y-8 text-base leading-relaxed text-[var(--ink)]/90">
        <section>
          <h2 className="font-display text-3xl text-[var(--ink)]">Philosophy &amp; Origin</h2>
          <p className="mt-3 max-w-[68ch] text-[var(--muted)]">
            Started on {stats.projectStartDate} via <span className="font-mono-index text-[var(--ink)]">@samefacedaily</span>,
            SAME.FACE.EVERYDAY is a multi-year longitudinal self-portrait documentary exploring time, identity, memory,
            and subtle physical continuity. Unlike casual social feeds, the project refuses annual resets: Day 365 on
            December 31, 2026 continues seamlessly into Day 366 on January 1, 2027.
          </p>
        </section>

        <section className="border-t border-[var(--line)] pt-8">
          <h2 className="font-display text-3xl text-[var(--ink)]">Archival Methodology</h2>
          <ul className="mt-4 space-y-3 text-sm text-[var(--muted)]">
            <li>
              <strong className="text-[var(--ink)]">Three Independent Timestamps:</strong> Sequential project day
              (<code className="font-mono-index">day_number</code>), stated project capture date (
              <code className="font-mono-index">capture_date</code>), and social publication timestamp (
              <code className="font-mono-index">published_at</code>) are always stored independently so export timezone
              shifts never corrupt chronology.
            </li>
            <li>
              <strong className="text-[var(--ink)]">Non-Destructive Provenance:</strong> Original photographs are
              archived byte-for-byte with SHA-256 verification inside private archival storage. Original captions are
              preserved verbatim alongside any manual administrative date corrections.
            </li>
            <li>
              <strong className="text-[var(--ink)]">Deterministic Computer Vision:</strong> Facial alignment uses
              strictly geometric eye-landmark similarity transforms and arithmetic pixel averaging—never generative AI
              synthesis or fabricated imagery.
            </li>
            <li>
              <strong className="text-[var(--ink)]">Privacy by Isolation:</strong> Device identifiers, raw export GPS
              fields, and internal system logs never leave private backend storage or appear on the public museum.
            </li>
          </ul>
        </section>

        <div className="border-t border-[var(--line)] pt-8">
          <Link
            href="/archive"
            className="inline-flex min-h-11 items-center rounded-md bg-[var(--ink)] px-5 py-2.5 text-sm font-medium text-[var(--bg)]"
          >
            Browse the {stats.totalPublishedPhotos}-Day Archive
          </Link>
        </div>
      </div>
    </article>
  );
}
