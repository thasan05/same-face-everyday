"use client";

import React, { useEffect, useMemo, useRef, useState } from "react";
import Link from "next/link";
import { Calendar as CalendarIcon, ChevronLeft, ChevronRight, ExternalLink, LayoutGrid, Search, X } from "lucide-react";
import type { ArchivePhotoPublic } from "@sameface/shared-types";

const MONTH_NAMES = [
  "All Months",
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

export function ArchiveExplorer({ photos }: { photos: ArchivePhotoPublic[] }) {
  const years = useMemo(() => {
    const s = new Set(photos.map((p) => Number(p.captureDate.slice(0, 4))).filter((y) => !Number.isNaN(y)));
    return Array.from(s).sort((a, b) => a - b);
  }, [photos]);

  const [selectedYear, setSelectedYear] = useState<number | "all">("all");
  const [selectedMonth, setSelectedMonth] = useState<number>(0);
  const [searchQuery, setSearchQuery] = useState("");
  const [dayJump, setDayJump] = useState("");
  const [dateFrom, setDateFrom] = useState("");
  const [dateTo, setDateTo] = useState("");
  const [viewMode, setViewMode] = useState<"grid" | "calendar">("grid");
  const [activePhotoIndex, setActivePhotoIndex] = useState<number | null>(null);

  const dialogRef = useRef<HTMLDialogElement>(null);

  const filtered = useMemo(() => {
    const q = searchQuery.trim().toLowerCase();
    return photos.filter((p) => {
      if (selectedYear !== "all" && Number(p.captureDate.slice(0, 4)) !== selectedYear) return false;
      if (selectedMonth > 0 && Number(p.captureDate.slice(5, 7)) !== selectedMonth) return false;
      if (dateFrom && p.captureDate < dateFrom) return false;
      if (dateTo && p.captureDate > dateTo) return false;
      if (q) {
        const hay = `${p.dayNumber} ${p.captureDate} ${p.caption}`.toLowerCase();
        if (!hay.includes(q)) return false;
      }
      return true;
    });
  }, [photos, selectedYear, selectedMonth, dateFrom, dateTo, searchQuery]);

  const openModal = (idx: number) => {
    setActivePhotoIndex(idx);
    dialogRef.current?.showModal();
  };

  const closeModal = () => {
    dialogRef.current?.close();
    setActivePhotoIndex(null);
  };

  useEffect(() => {
    const dlg = dialogRef.current;
    if (!dlg) return;
    const onClose = () => setActivePhotoIndex(null);
    dlg.addEventListener("close", onClose);
    return () => dlg.removeEventListener("close", onClose);
  }, []);

  useEffect(() => {
    if (activePhotoIndex === null) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "ArrowLeft" && activePhotoIndex > 0) {
        setActivePhotoIndex(activePhotoIndex - 1);
      } else if (e.key === "ArrowRight" && activePhotoIndex < filtered.length - 1) {
        setActivePhotoIndex(activePhotoIndex + 1);
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [activePhotoIndex, filtered.length]);

  const handleDayJump = (e: React.FormEvent) => {
    e.preventDefault();
    const target = Number(dayJump);
    if (!Number.isInteger(target) || target < 1) return;
    const idx = filtered.findIndex((p) => p.dayNumber === target);
    if (idx !== -1) {
      openModal(idx);
      return;
    }
    const globalIdx = photos.findIndex((p) => p.dayNumber === target);
    if (globalIdx !== -1) {
      setSelectedYear("all");
      setSelectedMonth(0);
      setSearchQuery("");
      setDateFrom("");
      setDateTo("");
      setActivePhotoIndex(globalIdx);
      dialogRef.current?.showModal();
    }
  };

  const activePhoto = activePhotoIndex !== null ? filtered[activePhotoIndex] ?? null : null;

  const calendarMeta = useMemo(() => {
    const refPhoto = filtered[filtered.length - 1] ?? photos[photos.length - 1];
    const fallbackYear = refPhoto ? Number(refPhoto.captureDate.slice(0, 4)) : 2026;
    const fallbackMonth = refPhoto ? Number(refPhoto.captureDate.slice(5, 7)) : 1;
    const year = selectedYear !== "all" ? selectedYear : fallbackYear;
    const month = selectedMonth > 0 ? selectedMonth : fallbackMonth;
    const firstWeekday = new Date(Date.UTC(year, month - 1, 1)).getUTCDay();
    const leadingBlanks = (firstWeekday + 6) % 7;
    const daysInMonth = new Date(Date.UTC(year, month, 0)).getUTCDate();
    const byDate = new Map<string, { photo: ArchivePhotoPublic; filteredIdx: number }>();
    filtered.forEach((p, idx) => {
      if (!byDate.has(p.captureDate)) {
        byDate.set(p.captureDate, { photo: p, filteredIdx: idx });
      }
    });
    const cells = Array.from({ length: daysInMonth }, (_, i) => {
      const dayNum = i + 1;
      const dateStr = `${year}-${String(month).padStart(2, "0")}-${String(dayNum).padStart(2, "0")}`;
      const match = byDate.get(dateStr) ?? null;
      return { dayOfMonth: dayNum, dateStr, match };
    });
    return { year, month, leadingBlanks, cells };
  }, [filtered, photos, selectedYear, selectedMonth]);

  const shiftCalendarMonth = (delta: -1 | 1) => {
    let nextMonth = calendarMeta.month + delta;
    let nextYear = calendarMeta.year;
    if (nextMonth < 1) {
      nextMonth = 12;
      nextYear -= 1;
    } else if (nextMonth > 12) {
      nextMonth = 1;
      nextYear += 1;
    }
    setSelectedYear(nextYear);
    setSelectedMonth(nextMonth);
  };

  return (
    <div className="mx-auto max-w-7xl px-4 py-12 sm:px-6 lg:px-8">
      <div className="flex flex-wrap items-end justify-between gap-6 border-b border-[var(--line)] pb-8">
        <div>
          <h1
            className="font-display font-normal leading-none tracking-[-0.02em]"
            style={{ fontSize: "clamp(2.25rem, 1.4rem + 2.6vw, 4rem)" }}
          >
            Chronological Archive
          </h1>
          <p className="mt-3 max-w-[65ch] text-sm text-[var(--muted)]">
            Every photograph ordered strictly by sequential project day from Day 1 onward. Click any frame to
            inspect in full screen, or open its permanent archive URL.
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-4">
          <div className="font-mono-index text-xs text-[var(--muted)]">
            Showing {filtered.length} of {photos.length} portraits
          </div>
          <div role="group" aria-label="Archive view mode" className="inline-flex rounded-md border border-[var(--line)] bg-[var(--surface)] p-0.5">
            <button
              type="button"
              onClick={() => setViewMode("grid")}
              aria-pressed={viewMode === "grid"}
              className={`inline-flex min-h-8 items-center gap-1.5 rounded px-2.5 text-xs font-medium transition-colors ${
                viewMode === "grid"
                  ? "bg-[var(--ink)] text-[var(--bg)]"
                  : "text-[var(--muted)] hover:text-[var(--ink)]"
              }`}
            >
              <LayoutGrid className="h-3.5 w-3.5" aria-hidden="true" />
              <span>Grid</span>
            </button>
            <button
              type="button"
              onClick={() => setViewMode("calendar")}
              aria-pressed={viewMode === "calendar"}
              className={`inline-flex min-h-8 items-center gap-1.5 rounded px-2.5 text-xs font-medium transition-colors ${
                viewMode === "calendar"
                  ? "bg-[var(--ink)] text-[var(--bg)]"
                  : "text-[var(--muted)] hover:text-[var(--ink)]"
              }`}
            >
              <CalendarIcon className="h-3.5 w-3.5" aria-hidden="true" />
              <span>Calendar</span>
            </button>
          </div>
        </div>
      </div>

      {/* Filter and search controls */}
      <search className="mt-6 grid gap-4 rounded-xl border border-[var(--line)] bg-[var(--surface)] p-4">
        <div className="flex flex-wrap items-center gap-2">
          <button
            type="button"
            onClick={() => setSelectedYear("all")}
            className={`min-h-9 rounded-md px-3 text-xs font-medium transition-colors ${
              selectedYear === "all"
                ? "bg-[var(--ink)] text-[var(--bg)]"
                : "border border-[var(--line)] text-[var(--muted)] hover:text-[var(--ink)]"
            }`}
          >
            All Years
          </button>
          {years.map((yr) => (
            <button
              key={yr}
              type="button"
              onClick={() => setSelectedYear(yr)}
              className={`font-mono-index min-h-9 rounded-md px-3 text-xs font-medium transition-colors ${
                selectedYear === yr
                  ? "bg-[var(--ink)] text-[var(--bg)]"
                  : "border border-[var(--line)] text-[var(--muted)] hover:text-[var(--ink)]"
              }`}
            >
              {yr}
            </button>
          ))}
        </div>

        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-5">
          <div>
            <label htmlFor="archive-search" className="mb-1 block text-xs text-[var(--muted)]">
              Search day, date, caption
            </label>
            <div className="relative">
              <Search className="pointer-events-none absolute left-3 top-2.5 h-4 w-4 text-[var(--muted)]" aria-hidden="true" />
              <input
                id="archive-search"
                type="search"
                value={searchQuery}
                onChange={(e) => setSearchQuery(e.target.value)}
                placeholder="e.g. 288, birthday, Oct"
                className="min-h-9 w-full rounded-md border border-[var(--line)] bg-[var(--bg)] py-1.5 pl-9 pr-3 text-sm text-[var(--ink)]"
              />
            </div>
          </div>

          <div>
            <label htmlFor="archive-month" className="mb-1 block text-xs text-[var(--muted)]">
              Month
            </label>
            <select
              id="archive-month"
              value={selectedMonth}
              onChange={(e) => setSelectedMonth(Number(e.target.value))}
              className="min-h-9 w-full rounded-md border border-[var(--line)] bg-[var(--bg)] px-3 text-sm text-[var(--ink)]"
            >
              {MONTH_NAMES.map((name, idx) => (
                <option key={name} value={idx}>
                  {name}
                </option>
              ))}
            </select>
          </div>

          <div>
            <label htmlFor="archive-from" className="mb-1 block text-xs text-[var(--muted)]">
              From date
            </label>
            <input
              id="archive-from"
              type="date"
              value={dateFrom}
              onChange={(e) => setDateFrom(e.target.value)}
              className="font-mono-index min-h-9 w-full rounded-md border border-[var(--line)] bg-[var(--bg)] px-3 text-sm text-[var(--ink)]"
            />
          </div>

          <div>
            <label htmlFor="archive-to" className="mb-1 block text-xs text-[var(--muted)]">
              To date
            </label>
            <input
              id="archive-to"
              type="date"
              value={dateTo}
              onChange={(e) => setDateTo(e.target.value)}
              className="font-mono-index min-h-9 w-full rounded-md border border-[var(--line)] bg-[var(--bg)] px-3 text-sm text-[var(--ink)]"
            />
          </div>

          <form onSubmit={handleDayJump} className="flex items-end gap-2">
            <div className="flex-1">
              <label htmlFor="day-jump" className="mb-1 block text-xs text-[var(--muted)]">
                Jump to Day #
              </label>
              <input
                id="day-jump"
                type="number"
                min={1}
                value={dayJump}
                onChange={(e) => setDayJump(e.target.value)}
                placeholder="e.g. 298"
                className="font-mono-index min-h-9 w-full rounded-md border border-[var(--line)] bg-[var(--bg)] px-3 text-sm text-[var(--ink)]"
              />
            </div>
            <button
              type="submit"
              className="min-h-9 rounded-md border border-[var(--line)] bg-[var(--surface-elevated)] px-3 text-xs font-medium text-[var(--ink)] hover:border-[var(--accent)]"
            >
              Open
            </button>
          </form>
        </div>
      </search>

      {/* Chronological Portrait Grid or Calendar View */}
      {filtered.length === 0 ? (
        <div className="mt-10 rounded-xl border border-dashed border-[var(--line)] p-12 text-center text-sm text-[var(--muted)]">
          No photographs match the active filters.
        </div>
      ) : viewMode === "calendar" ? (
        <section aria-label="Monthly Archive Calendar" className="mt-8 rounded-xl border border-[var(--line)] bg-[var(--surface)] p-4 sm:p-6">
          <div className="mb-4 flex flex-wrap items-center justify-between gap-3 border-b border-[var(--line)] pb-4">
            <h2 className="font-display text-2xl">
              {MONTH_NAMES[calendarMeta.month]} {calendarMeta.year}
            </h2>
            <div className="flex items-center gap-2">
              <button
                type="button"
                onClick={() => shiftCalendarMonth(-1)}
                className="inline-flex min-h-8 items-center gap-1 rounded-md border border-[var(--line)] px-2.5 text-xs text-[var(--ink)] hover:border-[var(--accent)]"
              >
                <ChevronLeft className="h-3.5 w-3.5" aria-hidden="true" />
                <span>Prev</span>
              </button>
              <button
                type="button"
                onClick={() => shiftCalendarMonth(1)}
                className="inline-flex min-h-8 items-center gap-1 rounded-md border border-[var(--line)] px-2.5 text-xs text-[var(--ink)] hover:border-[var(--accent)]"
              >
                <span>Next</span>
                <ChevronRight className="h-3.5 w-3.5" aria-hidden="true" />
              </button>
            </div>
          </div>

          <div className="grid grid-cols-7 gap-2 text-center">
            {["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"].map((wd) => (
              <div key={wd} className="font-mono-index py-1 text-[11px] font-semibold text-[var(--muted)]">
                {wd}
              </div>
            ))}
            {Array.from({ length: calendarMeta.leadingBlanks }).map((_, idx) => (
              <div key={`blank-${idx}`} className="aspect-square rounded-lg border border-transparent" />
            ))}
            {calendarMeta.cells.map((cell) =>
              cell.match ? (
                <button
                  key={cell.dateStr}
                  type="button"
                  onClick={() => openModal(cell.match!.filteredIdx)}
                  aria-label={`Open Day ${cell.match.photo.dayNumber} (${cell.dateStr})`}
                  className="group relative aspect-square overflow-hidden rounded-lg border border-[var(--line)] bg-[var(--surface-elevated)] text-left transition-colors hover:border-[var(--accent)]"
                >
                  <img
                    src={cell.match.photo.thumbnailUrl}
                    alt={`Day ${cell.match.photo.dayNumber}`}
                    width={240}
                    height={240}
                    loading="lazy"
                    className="h-full w-full object-cover transition-transform duration-300 group-hover:scale-[1.04]"
                  />
                  <div className="font-mono-index absolute inset-x-0 bottom-0 flex items-center justify-between bg-black/70 px-1.5 py-0.5 text-[10px] text-white">
                    <span>{cell.dayOfMonth}</span>
                    <span>D{String(cell.match.photo.dayNumber).padStart(3, "0")}</span>
                  </div>
                </button>
              ) : (
                <div
                  key={cell.dateStr}
                  className="flex aspect-square flex-col justify-between rounded-lg border border-dashed border-[var(--line)] bg-[var(--bg)]/50 p-1.5 text-left"
                >
                  <span className="font-mono-index text-[10px] text-[var(--muted)]">{cell.dayOfMonth}</span>
                  <span className="text-[10px] text-[var(--muted)] opacity-60">—</span>
                </div>
              )
            )}
          </div>
        </section>
      ) : (
        <div className="mt-8 grid grid-cols-2 gap-4 sm:grid-cols-3 md:grid-cols-4 lg:grid-cols-6">
          {filtered.map((photo, idx) => (
            <article
              key={photo.id}
              className="group overflow-hidden rounded-lg border border-[var(--line)] bg-[var(--surface)] transition-colors hover:border-[var(--accent)]"
            >
              <button
                type="button"
                onClick={() => openModal(idx)}
                className="block w-full text-left"
                aria-label={`Inspect Day ${photo.dayNumber}, ${photo.captureDate}`}
              >
                <div className="aspect-square overflow-hidden bg-[var(--surface-elevated)]">
                  <img
                    src={photo.thumbnailUrl}
                    alt={`Day ${photo.dayNumber} self-portrait taken ${photo.captureDate}`}
                    width={480}
                    height={480}
                    loading="lazy"
                    className="h-full w-full object-cover transition-transform duration-300 group-hover:scale-[1.03]"
                  />
                </div>
              </button>
              <div className="flex items-center justify-between gap-2 px-3 py-2.5">
                <Link
                  href={`/archive/day/${photo.dayNumber}`}
                  className="font-mono-index text-xs font-semibold text-[var(--ink)] hover:text-[var(--accent)]"
                >
                  DAY {String(photo.dayNumber).padStart(3, "0")}
                </Link>
                <span className="font-mono-index text-[11px] text-[var(--muted)]">{photo.captureDate}</span>
              </div>
            </article>
          ))}
        </div>
      )}

      {/* Native Accessible Full-Screen Lightbox Dialog */}
      <dialog
        ref={dialogRef}
        closedby="any"
        aria-labelledby="lightbox-title"
        className="m-auto w-[min(96vw,960px)] rounded-xl p-0 shadow-2xl"
      >
        {activePhoto && (
          <div className="flex flex-col bg-[var(--bg)] text-[var(--ink)]">
            <div className="flex items-center justify-between border-b border-[var(--line)] px-4 py-3">
              <div>
                <h2 id="lightbox-title" className="font-mono-index text-sm font-semibold">
                  DAY {String(activePhoto.dayNumber).padStart(3, "0")} — {activePhoto.captureDate}
                </h2>
                <p className="text-xs text-[var(--muted)]">{activePhoto.caption}</p>
              </div>
              <div className="flex items-center gap-2">
                <Link
                  href={`/archive/day/${activePhoto.dayNumber}`}
                  className="inline-flex min-h-9 items-center gap-1.5 rounded-md border border-[var(--line)] px-3 text-xs text-[var(--ink)] hover:border-[var(--accent)]"
                >
                  <span>Permanent Page</span>
                  <ExternalLink className="h-3.5 w-3.5" aria-hidden="true" />
                </Link>
                <button
                  type="button"
                  onClick={closeModal}
                  aria-label="Close full-screen viewer"
                  className="inline-flex h-9 w-9 items-center justify-center rounded-md border border-[var(--line)] text-[var(--ink)] hover:bg-[var(--surface-elevated)]"
                >
                  <X className="h-4 w-4" aria-hidden="true" />
                </button>
              </div>
            </div>

            <div className="relative flex max-h-[72dvh] items-center justify-center bg-black p-4">
              <img
                src={activePhoto.displayUrl}
                alt={`Day ${activePhoto.dayNumber} self-portrait on ${activePhoto.captureDate}`}
                width={activePhoto.width ?? 1024}
                height={activePhoto.height ?? 1024}
                className="max-h-[66dvh] w-auto object-contain"
              />
            </div>

            <div className="flex items-center justify-between border-t border-[var(--line)] px-4 py-3">
              <button
                type="button"
                disabled={activePhotoIndex === null || activePhotoIndex <= 0}
                onClick={() => activePhotoIndex !== null && activePhotoIndex > 0 && setActivePhotoIndex(activePhotoIndex - 1)}
                className="inline-flex min-h-9 items-center gap-1.5 rounded-md border border-[var(--line)] px-3 text-xs disabled:opacity-40"
              >
                <ChevronLeft className="h-4 w-4" aria-hidden="true" />
                <span>Previous</span>
              </button>
              <span className="font-mono-index text-xs text-[var(--muted)]">
                {activePhotoIndex !== null ? activePhotoIndex + 1 : 0} / {filtered.length}
              </span>
              <button
                type="button"
                disabled={activePhotoIndex === null || activePhotoIndex >= filtered.length - 1}
                onClick={() =>
                  activePhotoIndex !== null &&
                  activePhotoIndex < filtered.length - 1 &&
                  setActivePhotoIndex(activePhotoIndex + 1)
                }
                className="inline-flex min-h-9 items-center gap-1.5 rounded-md border border-[var(--line)] px-3 text-xs disabled:opacity-40"
              >
                <span>Next</span>
                <ChevronRight className="h-4 w-4" aria-hidden="true" />
              </button>
            </div>
          </div>
        )}
      </dialog>
    </div>
  );
}
