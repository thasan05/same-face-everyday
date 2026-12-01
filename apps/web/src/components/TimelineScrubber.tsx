"use client";

import React, { useEffect, useMemo, useRef, useState } from "react";
import Link from "next/link";
import { ChevronLeft, ChevronRight, ExternalLink, Pause, Play } from "lucide-react";
import type { ArchivePhotoPublic } from "@sameface/shared-types";

export function TimelineScrubber({ photos }: { photos: ArchivePhotoPublic[] }) {
  const [index, setIndex] = useState(photos.length > 0 ? photos.length - 1 : 0);
  const [playing, setPlaying] = useState(false);
  const railRef = useRef<HTMLDivElement>(null);
  const draggingRef = useRef(false);

  const monthMarkers = useMemo(() => {
    const seen = new Set<string>();
    const markers: Array<{ idx: number; label: string; ym: string }> = [];
    photos.forEach((p, i) => {
      const ym = p.captureDate.slice(0, 7);
      if (!seen.has(ym)) {
        seen.add(ym);
        const dt = new Date(`${p.captureDate}T00:00:00Z`);
        const label = dt.toLocaleDateString("en-US", { month: "short", year: "2-digit", timeZone: "UTC" });
        markers.push({ idx: i, label, ym });
      }
    });
    return markers;
  }, [photos]);

  useEffect(() => {
    if (!playing || photos.length === 0) return;
    const timer = window.setInterval(() => {
      setIndex((prev) => (prev + 1 >= photos.length ? 0 : prev + 1));
    }, 140);
    return () => window.clearInterval(timer);
  }, [playing, photos.length]);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.target instanceof HTMLInputElement || e.target instanceof HTMLSelectElement) return;
      if (e.key === "ArrowLeft") {
        setPlaying(false);
        setIndex((i) => Math.max(0, i - 1));
      } else if (e.key === "ArrowRight") {
        setPlaying(false);
        setIndex((i) => Math.min(photos.length - 1, i + 1));
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [photos.length]);

  const scrubToPointer = (clientX: number) => {
    const el = railRef.current;
    if (!el || photos.length <= 1) return;
    const rect = el.getBoundingClientRect();
    const ratio = Math.max(0, Math.min(1, (clientX - rect.left) / rect.width));
    setIndex(Math.round(ratio * (photos.length - 1)));
  };

  if (photos.length === 0) {
    return (
      <div className="mx-auto max-w-5xl px-4 py-16 text-center text-sm text-[var(--muted)]">
        No verified photographs in the timeline yet.
      </div>
    );
  }

  const current = photos[index];
  const progressPct = photos.length > 1 ? (index / (photos.length - 1)) * 100 : 100;

  return (
    <div className="mx-auto max-w-6xl px-4 py-10 sm:px-6 lg:px-8">
      <div className="flex flex-wrap items-end justify-between gap-4 border-b border-[var(--line)] pb-6">
        <div>
          <h1
            className="font-display font-normal leading-none"
            style={{ fontSize: "clamp(2.25rem, 1.4rem + 2.4vw, 3.75rem)" }}
          >
            Interactive Timeline
          </h1>
          <p className="mt-2 text-sm text-[var(--muted)]">
            Drag horizontally along the chronological rail or use arrow keys to step day by day.
          </p>
        </div>

        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={() => setPlaying((p) => !p)}
            className="inline-flex min-h-10 items-center gap-2 rounded-md bg-[var(--ink)] px-4 py-2 text-xs font-medium text-[var(--bg)]"
          >
            {playing ? <Pause className="h-3.5 w-3.5" aria-hidden="true" /> : <Play className="h-3.5 w-3.5" aria-hidden="true" />}
            <span>{playing ? "Pause Sequence" : "Play Sequence"}</span>
          </button>
        </div>
      </div>

      {/* Active Portrait Viewport */}
      <div className="mt-8 grid grid-cols-1 items-center gap-8 lg:grid-cols-12">
        <div className="lg:col-span-7">
          <figure className="overflow-hidden rounded-xl border border-[var(--line)] bg-black">
            <img
              src={current.displayUrl}
              alt={`Day ${current.dayNumber} self-portrait taken ${current.captureDate}`}
              width={current.width ?? 1024}
              height={current.height ?? 1024}
              fetchPriority="high"
              className="aspect-square w-full object-contain"
            />
          </figure>
        </div>

        <div className="flex flex-col justify-between gap-6 lg:col-span-5">
          <div>
            <div className="font-mono-index text-xs text-[var(--accent)]">
              YEAR {current.captureDate.slice(0, 4)}
            </div>
            <div className="font-display mt-2 text-5xl sm:text-6xl">
              Day {current.dayNumber}
            </div>
            <div className="font-mono-index mt-3 text-base text-[var(--muted)]">
              {current.captureDate}
            </div>
            <p className="mt-6 border-t border-[var(--line)] pt-5 font-display text-2xl italic text-[var(--ink)]">
              &ldquo;{current.caption}&rdquo;
            </p>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <button
              type="button"
              disabled={index <= 0}
              onClick={() => {
                setPlaying(false);
                setIndex((i) => Math.max(0, i - 1));
              }}
              aria-label="Previous day"
              className="inline-flex min-h-10 items-center gap-1 rounded-md border border-[var(--line)] px-3 text-xs disabled:opacity-40"
            >
              <ChevronLeft className="h-4 w-4" aria-hidden="true" />
              <span>Prev</span>
            </button>
            <button
              type="button"
              disabled={index >= photos.length - 1}
              onClick={() => {
                setPlaying(false);
                setIndex((i) => Math.min(photos.length - 1, i + 1));
              }}
              aria-label="Next day"
              className="inline-flex min-h-10 items-center gap-1 rounded-md border border-[var(--line)] px-3 text-xs disabled:opacity-40"
            >
              <span>Next</span>
              <ChevronRight className="h-4 w-4" aria-hidden="true" />
            </button>
            <Link
              href={`/archive/day/${current.dayNumber}`}
              className="inline-flex min-h-10 items-center gap-1.5 rounded-md border border-[var(--line)] px-4 text-xs font-medium hover:border-[var(--accent)]"
            >
              <span>Open Day {current.dayNumber}</span>
              <ExternalLink className="h-3.5 w-3.5" aria-hidden="true" />
            </Link>
          </div>
        </div>
      </div>

      {/* Horizontal Draggable Rail & Accessible Slider */}
      <div className="mt-10 rounded-xl border border-[var(--line)] bg-[var(--surface)] p-5">
        <div
          ref={railRef}
          onPointerDown={(e) => {
            draggingRef.current = true;
            setPlaying(false);
            e.currentTarget.setPointerCapture(e.pointerId);
            scrubToPointer(e.clientX);
          }}
          onPointerMove={(e) => {
            if (draggingRef.current) scrubToPointer(e.clientX);
          }}
          onPointerUp={() => {
            draggingRef.current = false;
          }}
          className="relative h-14 cursor-ew-resize touch-pan-y select-none rounded-lg border border-[var(--line)] bg-[var(--bg)]"
        >
          <div
            className="absolute inset-y-0 left-0 bg-[var(--accent)]/15"
            style={{ width: `${progressPct}%` }}
          />
          <div
            className="absolute inset-y-0 w-0.5 bg-[var(--accent)]"
            style={{ left: `${progressPct}%` }}
          />
          <div className="pointer-events-none relative flex h-full items-center justify-between px-4 font-mono-index text-[11px] text-[var(--muted)]">
            <span>DAY {photos[0].dayNumber}</span>
            <span className="text-[var(--ink)]">
              DAY {current.dayNumber} · {current.captureDate}
            </span>
            <span>DAY {photos[photos.length - 1].dayNumber}</span>
          </div>
        </div>

        <label htmlFor="timeline-range" className="visually-hidden">
          Scrub chronological archive day
        </label>
        <input
          id="timeline-range"
          type="range"
          min={0}
          max={Math.max(0, photos.length - 1)}
          value={index}
          onChange={(e) => {
            setPlaying(false);
            setIndex(Number(e.target.value));
          }}
          className="mt-4 w-full"
        />

        {/* Month markers */}
        <div className="mt-4 flex flex-wrap gap-2">
          {monthMarkers.map((m) => (
            <button
              key={m.ym}
              type="button"
              onClick={() => {
                setPlaying(false);
                setIndex(m.idx);
              }}
              className={`font-mono-index min-h-8 rounded border px-2.5 text-[11px] transition-colors ${
                current.captureDate.startsWith(m.ym)
                  ? "border-[var(--accent)] bg-[var(--accent)] text-[var(--accent-ink)]"
                  : "border-[var(--line)] text-[var(--muted)] hover:text-[var(--ink)]"
              }`}
            >
              {m.label}
            </button>
          ))}
        </div>
      </div>
    </div>
  );
}
