"use client";

import React, { useEffect, useMemo, useRef, useState } from "react";
import { Columns2, RotateCcw, SplitSquareHorizontal, ZoomIn, ZoomOut } from "lucide-react";
import type { ArchivePhotoPublic } from "@sameface/shared-types";
import { ShareButton } from "./ShareButton";

export function ComparisonStudio({
  photos,
  initialA,
  initialB,
}: {
  photos: ArchivePhotoPublic[];
  initialA: number;
  initialB: number;
}) {
  const [dayA, setDayA] = useState(initialA);
  const [dayB, setDayB] = useState(initialB);
  const [mode, setMode] = useState<"slider" | "side_by_side">("slider");
  const [splitPct, setSplitPct] = useState(50);
  const [zoom, setZoom] = useState(1);
  const [pan, setPan] = useState({ x: 0, y: 0 });
  const [useAligned, setUseAligned] = useState(false);

  const stageRef = useRef<HTMLDivElement>(null);
  const draggingSplitRef = useRef(false);
  const draggingPanRef = useRef<{ startX: number; startY: number; origX: number; origY: number } | null>(null);

  const photoMap = useMemo(() => new Map(photos.map((p) => [p.dayNumber, p])), [photos]);
  const photoA = photoMap.get(dayA) ?? photos[0] ?? null;
  const photoB = photoMap.get(dayB) ?? photos[photos.length - 1] ?? null;

  useEffect(() => {
    if (!photoA || !photoB) return;
    const url = new URL(window.location.href);
    url.searchParams.set("a", String(photoA.dayNumber));
    url.searchParams.set("b", String(photoB.dayNumber));
    window.history.replaceState({}, "", url.toString());
  }, [photoA, photoB]);

  if (!photoA || !photoB) {
    return (
      <div className="mx-auto max-w-5xl px-4 py-16 text-center text-sm text-[var(--muted)]">
        Import at least one verified portrait to use the Comparison Studio.
      </div>
    );
  }

  const srcA = useAligned && photoA.alignedUrl ? photoA.alignedUrl : photoA.displayUrl;
  const srcB = useAligned && photoB.alignedUrl ? photoB.alignedUrl : photoB.displayUrl;

  const transformStyle: React.CSSProperties = {
    transform: `translate(${pan.x}px, ${pan.y}px) scale(${zoom})`,
    transformOrigin: "center center",
  };

  const updateSplit = (clientX: number) => {
    const el = stageRef.current;
    if (!el) return;
    const rect = el.getBoundingClientRect();
    const pct = Math.max(0, Math.min(100, ((clientX - rect.left) / rect.width) * 100));
    setSplitPct(pct);
  };

  return (
    <div className="mx-auto max-w-6xl px-4 py-10 sm:px-6 lg:px-8">
      <div className="flex flex-wrap items-end justify-between gap-4 border-b border-[var(--line)] pb-6">
        <div>
          <h1
            className="font-display font-normal leading-none"
            style={{ fontSize: "clamp(2.25rem, 1.4rem + 2.4vw, 3.75rem)" }}
          >
            Comparison Studio
          </h1>
          <p className="mt-2 text-sm text-[var(--muted)]">
            Compare any two project days with synchronized zoom, split curtain slider, or side-by-side inspection.
          </p>
        </div>
        <ShareButton label="Share comparison URL" />
      </div>

      {/* Controls bar */}
      <div className="mt-6 grid grid-cols-1 gap-4 rounded-xl border border-[var(--line)] bg-[var(--surface)] p-4 md:grid-cols-4">
        <div>
          <label htmlFor="select-day-a" className="mb-1 block text-xs text-[var(--muted)]">
            Frame A (Left / Before)
          </label>
          <select
            id="select-day-a"
            value={photoA.dayNumber}
            onChange={(e) => setDayA(Number(e.target.value))}
            className="font-mono-index min-h-9 w-full rounded-md border border-[var(--line)] bg-[var(--bg)] px-3 text-xs text-[var(--ink)]"
          >
            {photos.map((p) => (
              <option key={p.id} value={p.dayNumber}>
                Day {p.dayNumber} — {p.captureDate}
              </option>
            ))}
          </select>
        </div>

        <div>
          <label htmlFor="select-day-b" className="mb-1 block text-xs text-[var(--muted)]">
            Frame B (Right / After)
          </label>
          <select
            id="select-day-b"
            value={photoB.dayNumber}
            onChange={(e) => setDayB(Number(e.target.value))}
            className="font-mono-index min-h-9 w-full rounded-md border border-[var(--line)] bg-[var(--bg)] px-3 text-xs text-[var(--ink)]"
          >
            {photos.map((p) => (
              <option key={p.id} value={p.dayNumber}>
                Day {p.dayNumber} — {p.captureDate}
              </option>
            ))}
          </select>
        </div>

        <div className="flex items-end gap-2">
          <button
            type="button"
            onClick={() => setMode("slider")}
            aria-pressed={mode === "slider"}
            className={`inline-flex min-h-9 flex-1 items-center justify-center gap-1.5 rounded-md px-3 text-xs font-medium ${
              mode === "slider"
                ? "bg-[var(--ink)] text-[var(--bg)]"
                : "border border-[var(--line)] text-[var(--muted)]"
            }`}
          >
            <SplitSquareHorizontal className="h-3.5 w-3.5" aria-hidden="true" />
            <span>Slider</span>
          </button>
          <button
            type="button"
            onClick={() => setMode("side_by_side")}
            aria-pressed={mode === "side_by_side"}
            className={`inline-flex min-h-9 flex-1 items-center justify-center gap-1.5 rounded-md px-3 text-xs font-medium ${
              mode === "side_by_side"
                ? "bg-[var(--ink)] text-[var(--bg)]"
                : "border border-[var(--line)] text-[var(--muted)]"
            }`}
          >
            <Columns2 className="h-3.5 w-3.5" aria-hidden="true" />
            <span>Side by Side</span>
          </button>
        </div>

        <div className="flex items-end justify-between gap-2">
          <button
            type="button"
            onClick={() => setUseAligned((v) => !v)}
            aria-pressed={useAligned}
            className={`min-h-9 shrink-0 whitespace-nowrap rounded-md border px-3 text-xs font-medium ${
              useAligned
                ? "border-[var(--accent)] bg-[var(--accent)] text-[var(--accent-ink)]"
                : "border-[var(--line)] text-[var(--ink)]"
            }`}
          >
            {useAligned ? "Aligned" : "Original"}
          </button>

          <div className="flex items-center gap-1">
            <button
              type="button"
              onClick={() => setZoom((z) => Math.max(1, Number((z - 0.5).toFixed(1))))}
              aria-label="Zoom out"
              className="inline-flex h-9 w-9 items-center justify-center rounded-md border border-[var(--line)]"
            >
              <ZoomOut className="h-3.5 w-3.5" aria-hidden="true" />
            </button>
            <span className="font-mono-index w-10 text-center text-xs">{zoom.toFixed(1)}x</span>
            <button
              type="button"
              onClick={() => setZoom((z) => Math.min(3.5, Number((z + 0.5).toFixed(1))))}
              aria-label="Zoom in"
              className="inline-flex h-9 w-9 items-center justify-center rounded-md border border-[var(--line)]"
            >
              <ZoomIn className="h-3.5 w-3.5" aria-hidden="true" />
            </button>
            <button
              type="button"
              onClick={() => {
                setZoom(1);
                setPan({ x: 0, y: 0 });
              }}
              aria-label="Reset zoom and pan"
              className="inline-flex h-9 w-9 items-center justify-center rounded-md border border-[var(--line)]"
            >
              <RotateCcw className="h-3.5 w-3.5" aria-hidden="true" />
            </button>
          </div>
        </div>
      </div>

      {/* Comparison Stage */}
      {mode === "slider" ? (
        <div className="mt-6">
          <div
            ref={stageRef}
            onPointerDown={(e) => {
              if (zoom > 1 && !draggingSplitRef.current) {
                draggingPanRef.current = {
                  startX: e.clientX,
                  startY: e.clientY,
                  origX: pan.x,
                  origY: pan.y,
                };
              }
            }}
            onPointerMove={(e) => {
              if (draggingSplitRef.current) {
                updateSplit(e.clientX);
              } else if (draggingPanRef.current) {
                setPan({
                  x: draggingPanRef.current.origX + (e.clientX - draggingPanRef.current.startX),
                  y: draggingPanRef.current.origY + (e.clientY - draggingPanRef.current.startY),
                });
              }
            }}
            onPointerUp={() => {
              draggingSplitRef.current = false;
              draggingPanRef.current = null;
            }}
            className="relative mx-auto aspect-square max-w-2xl overflow-hidden rounded-xl border border-[var(--line)] bg-black select-none"
          >
            <img
              src={srcB}
              alt={`Day ${photoB.dayNumber}, ${photoB.captureDate}`}
              width={photoB.width ?? 1024}
              height={photoB.height ?? 1024}
              style={transformStyle}
              className="h-full w-full object-contain pointer-events-none"
            />
            <div
              className="absolute inset-0 overflow-hidden pointer-events-none"
              style={{ clipPath: `inset(0 ${100 - splitPct}% 0 0)` }}
            >
              <img
                src={srcA}
                alt={`Day ${photoA.dayNumber}, ${photoA.captureDate}`}
                width={photoA.width ?? 1024}
                height={photoA.height ?? 1024}
                style={transformStyle}
                className="h-full w-full object-contain"
              />
            </div>

            {/* Draggable divider handle */}
            <div
              role="slider"
              aria-label="Comparison curtain slider"
              aria-valuemin={0}
              aria-valuemax={100}
              aria-valuenow={Math.round(splitPct)}
              tabIndex={0}
              onKeyDown={(e) => {
                if (e.key === "ArrowLeft") setSplitPct((p) => Math.max(0, p - 3));
                if (e.key === "ArrowRight") setSplitPct((p) => Math.min(100, p + 3));
              }}
              onPointerDown={(e) => {
                e.stopPropagation();
                draggingSplitRef.current = true;
                e.currentTarget.setPointerCapture(e.pointerId);
              }}
              className="absolute inset-y-0 z-10 w-6 -translate-x-1/2 cursor-ew-resize"
              style={{ left: `${splitPct}%` }}
            >
              <div className="mx-auto h-full w-0.5 bg-[var(--accent)]" />
              <div className="absolute left-1/2 top-1/2 flex h-9 w-9 -translate-x-1/2 -translate-y-1/2 items-center justify-center rounded-full border border-[var(--accent)] bg-[var(--bg)] text-[var(--ink)] shadow">
                <SplitSquareHorizontal className="h-4 w-4" aria-hidden="true" />
              </div>
            </div>

            <div className="font-mono-index pointer-events-none absolute left-3 top-3 rounded bg-black/75 px-2.5 py-1 text-xs text-white">
              DAY {photoA.dayNumber} · {photoA.captureDate}
            </div>
            <div className="font-mono-index pointer-events-none absolute right-3 top-3 rounded bg-black/75 px-2.5 py-1 text-xs text-white">
              DAY {photoB.dayNumber} · {photoB.captureDate}
            </div>
          </div>
        </div>
      ) : (
        <div
          onPointerDown={(e) => {
            if (zoom > 1) {
              draggingPanRef.current = {
                startX: e.clientX,
                startY: e.clientY,
                origX: pan.x,
                origY: pan.y,
              };
            }
          }}
          onPointerMove={(e) => {
            if (draggingPanRef.current) {
              setPan({
                x: draggingPanRef.current.origX + (e.clientX - draggingPanRef.current.startX),
                y: draggingPanRef.current.origY + (e.clientY - draggingPanRef.current.startY),
              });
            }
          }}
          onPointerUp={() => {
            draggingPanRef.current = null;
          }}
          className="mt-6 grid grid-cols-1 gap-6 md:grid-cols-2"
        >
          {[photoA, photoB].map((item, idx) => (
            <figure
              key={`${item.id}-${idx}`}
              className="overflow-hidden rounded-xl border border-[var(--line)] bg-[var(--surface)]"
            >
              <div className="aspect-square overflow-hidden bg-black">
                <img
                  src={useAligned && item.alignedUrl ? item.alignedUrl : item.displayUrl}
                  alt={`Day ${item.dayNumber}, ${item.captureDate}`}
                  width={item.width ?? 1024}
                  height={item.height ?? 1024}
                  style={transformStyle}
                  className="h-full w-full object-contain"
                />
              </div>
              <figcaption className="flex items-center justify-between border-t border-[var(--line)] px-4 py-3 text-xs">
                <span className="font-mono-index font-semibold">DAY {item.dayNumber}</span>
                <span className="text-[var(--muted)]">{item.captureDate}</span>
              </figcaption>
            </figure>
          ))}
        </div>
      )}
    </div>
  );
}
