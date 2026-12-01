"use client";

import React, { useEffect, useRef, useState } from "react";
import Link from "next/link";
import { RotateCcw, Search, ZoomIn, ZoomOut } from "lucide-react";
import type { ArchivePhotoPublic } from "@sameface/shared-types";

export function PortraitWallCanvas({ photos }: { photos: ArchivePhotoPublic[] }) {
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const [selected, setSelected] = useState<ArchivePhotoPublic | null>(photos[photos.length - 1] ?? null);
  const [daySearch, setDaySearch] = useState("");
  const [zoom, setZoom] = useState(1);
  const viewRef = useRef({ scale: 1, offsetX: 24, offsetY: 24 });
  const dragRef = useRef<{ x: number; y: number; ox: number; oy: number; moved: boolean } | null>(null);
  const imagesRef = useRef<Map<number, HTMLImageElement>>(new Map());
  const selectedDayRef = useRef<number | null>(selected?.dayNumber ?? null);

  useEffect(() => {
    selectedDayRef.current = selected?.dayNumber ?? null;
    canvasRef.current?.dispatchEvent(new Event("wall-redraw"));
  }, [selected]);

  const cols = Math.max(8, Math.ceil(Math.sqrt(Math.max(1, photos.length) * 1.45)));
  const tileSize = 96;
  const gap = 8;

  useEffect(() => {
    let cancelled = false;
    const canvas = canvasRef.current;
    if (!canvas) return;
    const ctx = canvas.getContext("2d");
    if (!ctx) return;

    const draw = () => {
      if (cancelled) return;
      const dpr = window.devicePixelRatio || 1;
      const w = canvas.clientWidth;
      const h = canvas.clientHeight;
      if (canvas.width !== Math.floor(w * dpr) || canvas.height !== Math.floor(h * dpr)) {
        canvas.width = Math.floor(w * dpr);
        canvas.height = Math.floor(h * dpr);
      }
      ctx.save();
      ctx.scale(dpr, dpr);
      ctx.fillStyle = "#08090b";
      ctx.fillRect(0, 0, w, h);

      const { scale, offsetX, offsetY } = viewRef.current;
      const step = (tileSize + gap) * scale;

      photos.forEach((p, idx) => {
        const col = idx % cols;
        const row = Math.floor(idx / cols);
        const x = offsetX + col * step;
        const y = offsetY + row * step;
        const size = tileSize * scale;

        if (x + size < 0 || y + size < 0 || x > w || y > h) return;

        const img = imagesRef.current.get(p.dayNumber);
        if (img && img.complete && img.naturalWidth > 0) {
          ctx.drawImage(img, x, y, size, size);
        } else {
          ctx.fillStyle = "#16191f";
          ctx.fillRect(x, y, size, size);
        }

        if (selectedDayRef.current === p.dayNumber) {
          ctx.strokeStyle = "#d97706";
          ctx.lineWidth = Math.max(2, 3 * scale);
          ctx.strokeRect(x, y, size, size);
        }

        if (scale >= 0.7) {
          ctx.fillStyle = "rgba(0,0,0,0.65)";
          ctx.fillRect(x, y + size - 18, Math.min(size, 74), 18);
          ctx.fillStyle = "#f0ede6";
          ctx.font = "10px monospace";
          ctx.fillText(`D${String(p.dayNumber).padStart(3, "0")}`, x + 5, y + size - 5);
        }
      });
      ctx.restore();
    };

    // Progressive image hydration so all 326 tiles load cleanly without blocking first paint
    photos.forEach((p, idx) => {
      if (imagesRef.current.has(p.dayNumber)) return;
      const load = () => {
        if (cancelled) return;
        const img = new Image();
        img.decoding = "async";
        img.onload = () => requestAnimationFrame(draw);
        img.src = p.thumbnailUrl;
        imagesRef.current.set(p.dayNumber, img);
      };
      if (idx < 60) {
        load();
      } else {
        window.setTimeout(load, Math.floor((idx - 60) / 30) * 80);
      }
    });

    const onResize = () => requestAnimationFrame(draw);
    window.addEventListener("resize", onResize);
    const rafId = requestAnimationFrame(draw);

    const onCustomRedraw = () => requestAnimationFrame(draw);
    canvas.addEventListener("wall-redraw", onCustomRedraw);

    return () => {
      cancelled = true;
      cancelAnimationFrame(rafId);
      window.removeEventListener("resize", onResize);
      canvas.removeEventListener("wall-redraw", onCustomRedraw);
    };
  }, [photos, cols]);

  const triggerRedraw = () => {
    canvasRef.current?.dispatchEvent(new Event("wall-redraw"));
  };

  const applyZoom = (factor: number, centerX?: number, centerY?: number) => {
    const canvas = canvasRef.current;
    if (!canvas) return;
    const rect = canvas.getBoundingClientRect();
    const cx = centerX ?? rect.width / 2;
    const cy = centerY ?? rect.height / 2;
    const oldScale = viewRef.current.scale;
    const nextScale = Math.max(0.22, Math.min(4.5, oldScale * factor));
    const ratio = nextScale / oldScale;
    viewRef.current.offsetX = cx - (cx - viewRef.current.offsetX) * ratio;
    viewRef.current.offsetY = cy - (cy - viewRef.current.offsetY) * ratio;
    viewRef.current.scale = nextScale;
    setZoom(Number(nextScale.toFixed(2)));
    triggerRedraw();
  };

  const handleCanvasClick = (clientX: number, clientY: number) => {
    const canvas = canvasRef.current;
    if (!canvas) return;
    const rect = canvas.getBoundingClientRect();
    const lx = clientX - rect.left;
    const ly = clientY - rect.top;
    const { scale, offsetX, offsetY } = viewRef.current;
    const step = (tileSize + gap) * scale;
    const col = Math.floor((lx - offsetX) / step);
    const row = Math.floor((ly - offsetY) / step);
    if (col < 0 || col >= cols || row < 0) return;
    const idx = row * cols + col;
    if (idx >= 0 && idx < photos.length) {
      setSelected(photos[idx]);
    }
  };

  const focusDayOnCanvas = (e: React.FormEvent) => {
    e.preventDefault();
    const target = Number(daySearch);
    if (!Number.isInteger(target) || target < 1) return;
    const idx = photos.findIndex((p) => p.dayNumber === target);
    const canvas = canvasRef.current;
    if (idx === -1 || !canvas) return;
    const col = idx % cols;
    const row = Math.floor(idx / cols);
    const nextScale = 1.6;
    const step = (tileSize + gap) * nextScale;
    viewRef.current = {
      scale: nextScale,
      offsetX: canvas.clientWidth / 2 - (col * step + (tileSize * nextScale) / 2),
      offsetY: canvas.clientHeight / 2 - (row * step + (tileSize * nextScale) / 2),
    };
    setZoom(nextScale);
    setSelected(photos[idx]);
    triggerRedraw();
  };

  return (
    <div className="mx-auto max-w-7xl px-4 py-10 sm:px-6 lg:px-8">
      <div className="flex flex-wrap items-end justify-between gap-4 border-b border-[var(--line)] pb-6">
        <div>
          <h1
            className="font-display font-normal leading-none"
            style={{ fontSize: "clamp(2.25rem, 1.4rem + 2.4vw, 3.75rem)" }}
          >
            Infinite Portrait Wall
          </h1>
          <p className="mt-2 text-sm text-[var(--muted)]">
            Scroll to zoom across the entire {photos.length}-day collection; drag to pan and click any portrait to inspect.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <form onSubmit={focusDayOnCanvas} className="flex items-center gap-1.5">
            <label htmlFor="wall-day-focus" className="sr-only">
              Focus Day Number
            </label>
            <input
              id="wall-day-focus"
              type="number"
              min={1}
              value={daySearch}
              onChange={(e) => setDaySearch(e.target.value)}
              placeholder="Day #"
              className="font-mono-index h-9 w-24 rounded-md border border-[var(--line)] bg-[var(--bg)] px-2.5 text-xs text-[var(--ink)]"
            />
            <button
              type="submit"
              aria-label="Focus day on portrait wall"
              className="inline-flex h-9 items-center gap-1 rounded-md border border-[var(--line)] bg-[var(--surface)] px-2.5 text-xs text-[var(--ink)] hover:border-[var(--accent)]"
            >
              <Search className="h-3.5 w-3.5" aria-hidden="true" />
              <span>Focus</span>
            </button>
          </form>
          <button
            type="button"
            onClick={() => applyZoom(0.75)}
            aria-label="Zoom out portrait wall"
            className="inline-flex h-9 w-9 items-center justify-center rounded-md border border-[var(--line)]"
          >
            <ZoomOut className="h-4 w-4" aria-hidden="true" />
          </button>
          <span className="font-mono-index w-14 text-center text-xs">{zoom.toFixed(2)}x</span>
          <button
            type="button"
            onClick={() => applyZoom(1.33)}
            aria-label="Zoom in portrait wall"
            className="inline-flex h-9 w-9 items-center justify-center rounded-md border border-[var(--line)]"
          >
            <ZoomIn className="h-4 w-4" aria-hidden="true" />
          </button>
          <button
            type="button"
            onClick={() => {
              viewRef.current = { scale: 1, offsetX: 24, offsetY: 24 };
              setZoom(1);
              triggerRedraw();
            }}
            aria-label="Reset portrait wall camera"
            className="inline-flex h-9 w-9 items-center justify-center rounded-md border border-[var(--line)]"
          >
            <RotateCcw className="h-4 w-4" aria-hidden="true" />
          </button>
        </div>
      </div>

      <div className="mt-6 grid grid-cols-1 gap-6 lg:grid-cols-12">
        <div className="lg:col-span-9">
          <canvas
            ref={canvasRef}
            onWheel={(e) => {
              e.preventDefault();
              const rect = e.currentTarget.getBoundingClientRect();
              applyZoom(e.deltaY < 0 ? 1.14 : 0.88, e.clientX - rect.left, e.clientY - rect.top);
            }}
            onPointerDown={(e) => {
              e.currentTarget.setPointerCapture(e.pointerId);
              dragRef.current = {
                x: e.clientX,
                y: e.clientY,
                ox: viewRef.current.offsetX,
                oy: viewRef.current.offsetY,
                moved: false,
              };
            }}
            onPointerMove={(e) => {
              if (!dragRef.current) return;
              const dx = e.clientX - dragRef.current.x;
              const dy = e.clientY - dragRef.current.y;
              if (Math.hypot(dx, dy) > 4) dragRef.current.moved = true;
              viewRef.current.offsetX = dragRef.current.ox + dx;
              viewRef.current.offsetY = dragRef.current.oy + dy;
              triggerRedraw();
            }}
            onPointerUp={(e) => {
              if (dragRef.current && !dragRef.current.moved) {
                handleCanvasClick(e.clientX, e.clientY);
              }
              dragRef.current = null;
            }}
            className="h-[68dvh] w-full cursor-grab touch-none rounded-xl border border-[var(--line)] bg-[#08090b] active:cursor-grabbing"
          />
        </div>

        <aside className="lg:col-span-3">
          {selected ? (
            <div className="rounded-xl border border-[var(--line)] bg-[var(--surface)] p-4">
              <img
                src={selected.displayUrl}
                alt={`Selected portrait Day ${selected.dayNumber}`}
                width={480}
                height={480}
                className="aspect-square w-full rounded-lg object-cover"
              />
              <div className="mt-4">
                <div className="font-mono-index text-sm font-semibold">DAY {selected.dayNumber}</div>
                <div className="font-mono-index mt-0.5 text-xs text-[var(--muted)]">{selected.captureDate}</div>
                <p className="mt-3 text-sm italic text-[var(--ink)]">&ldquo;{selected.caption}&rdquo;</p>
                <Link
                  href={`/archive/day/${selected.dayNumber}`}
                  className="mt-4 inline-flex min-h-10 w-full items-center justify-center rounded-md bg-[var(--ink)] px-4 text-xs font-medium text-[var(--bg)]"
                >
                  Inspect Full Record
                </Link>
              </div>
            </div>
          ) : (
            <div className="rounded-xl border border-dashed border-[var(--line)] p-6 text-center text-xs text-[var(--muted)]">
              Click any tile on the mosaic wall to inspect that day.
            </div>
          )}
        </aside>
      </div>
    </div>
  );
}
