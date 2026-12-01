"use client";

import React, { useState } from "react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { Menu, Moon, Sun, X, Shield } from "lucide-react";
import { useTheme } from "./ThemeProvider";

const NAV_LINKS = [
  { href: "/archive", label: "Archive" },
  { href: "/timeline", label: "Timeline" },
  { href: "/compare", label: "Compare" },
  { href: "/evolution", label: "Evolution" },
  { href: "/wall", label: "Wall" },
  { href: "/editions/2026", label: "2026 Edition" },
  { href: "/about", label: "About" },
];

export function SiteHeader() {
  const pathname = usePathname();
  const { theme, toggleTheme } = useTheme();
  const [mobileOpen, setMobileOpen] = useState(false);

  return (
    <>
      <a
        href="#main-content"
        className="visually-hidden fixed left-4 top-4 z-[60] rounded bg-[var(--ink)] px-3 py-2 text-xs font-medium text-[var(--bg)]"
      >
        Skip to content
      </a>

      <header className="sticky top-0 z-40 border-b border-[var(--line)] bg-[var(--bg)]/95 backdrop-blur-sm">
        <div className="mx-auto flex max-w-7xl items-center justify-between gap-4 px-4 py-3.5 sm:px-6 lg:px-8">
          <Link
            href="/"
            className="flex items-baseline gap-2.5 text-[var(--ink)] transition-opacity hover:opacity-80"
          >
            <span className="font-mono-index text-xs font-semibold tracking-[0.16em]">
              SAME.FACE.EVERYDAY
            </span>
            <span className="hidden text-xs text-[var(--muted)] sm:inline">— THE ARCHIVE</span>
          </Link>

          <nav aria-label="Primary" className="hidden items-center gap-6 lg:flex">
            {NAV_LINKS.map((item) => {
              const active = pathname === item.href || (item.href !== "/" && pathname?.startsWith(item.href));
              return (
                <Link
                  key={item.href}
                  href={item.href}
                  className={`text-sm transition-colors ${
                    active
                      ? "font-medium text-[var(--ink)] underline decoration-[var(--accent)] decoration-2 underline-offset-8"
                      : "text-[var(--muted)] hover:text-[var(--ink)]"
                  }`}
                >
                  {item.label}
                </Link>
              );
            })}
          </nav>

          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={toggleTheme}
              aria-label={`Switch to ${theme === "dark" ? "editorial light" : "obsidian dark"} theme`}
              className="inline-flex h-9 w-9 items-center justify-center rounded-md border border-[var(--line)] text-[var(--ink)] transition-colors hover:bg-[var(--surface-elevated)]"
            >
              {theme === "dark" ? <Sun className="h-4 w-4" aria-hidden="true" /> : <Moon className="h-4 w-4" aria-hidden="true" />}
            </button>

            <Link
              href="/admin"
              aria-label="Admin Console"
              className="hidden h-9 items-center gap-1.5 rounded-md border border-[var(--line)] px-3 text-xs font-medium text-[var(--muted)] transition-colors hover:border-[var(--ink)] hover:text-[var(--ink)] sm:inline-flex"
            >
              <Shield className="h-3.5 w-3.5" aria-hidden="true" />
              <span>Admin</span>
            </Link>

            <button
              type="button"
              onClick={() => setMobileOpen((v) => !v)}
              aria-expanded={mobileOpen}
              aria-label={mobileOpen ? "Close navigation menu" : "Open navigation menu"}
              className="inline-flex h-9 w-9 items-center justify-center rounded-md border border-[var(--line)] text-[var(--ink)] lg:hidden"
            >
              {mobileOpen ? <X className="h-4 w-4" aria-hidden="true" /> : <Menu className="h-4 w-4" aria-hidden="true" />}
            </button>
          </div>
        </div>

        {mobileOpen && (
          <nav
            aria-label="Mobile"
            className="border-t border-[var(--line)] bg-[var(--surface)] px-4 py-4 lg:hidden"
          >
            <ul className="grid gap-2">
              {NAV_LINKS.map((item) => (
                <li key={item.href}>
                  <Link
                    href={item.href}
                    onClick={() => setMobileOpen(false)}
                    className="block rounded-md px-3 py-2 text-sm text-[var(--ink)] hover:bg-[var(--surface-elevated)]"
                  >
                    {item.label}
                  </Link>
                </li>
              ))}
              <li>
                <Link
                  href="/admin"
                  onClick={() => setMobileOpen(false)}
                  className="block rounded-md px-3 py-2 text-sm text-[var(--muted)] hover:bg-[var(--surface-elevated)]"
                >
                  Admin Console
                </Link>
              </li>
            </ul>
          </nav>
        )}
      </header>
    </>
  );
}

export function SiteFooter() {
  return (
    <footer className="border-t border-[var(--line)] bg-[var(--bg)]">
      <div className="mx-auto flex max-w-7xl flex-col gap-6 px-4 py-12 sm:px-6 lg:flex-row lg:items-end lg:justify-between lg:px-8">
        <div>
          <p className="font-mono-index text-xs tracking-[0.16em] text-[var(--ink)]">
            SAME.FACE.EVERYDAY — THE ARCHIVE
          </p>
          <p className="mt-2 max-w-md text-sm text-[var(--muted)]">
            One face. Every day. Time keeps moving. Permanent self-portrait documentation begun January 1, 2026.
          </p>
        </div>
        <div className="flex flex-wrap gap-6 text-xs text-[var(--muted)]">
          <Link href="/archive" className="hover:text-[var(--ink)]">
            Chronological Index
          </Link>
          <Link href="/evolution" className="hover:text-[var(--ink)]">
            Face Evolution
          </Link>
          <Link href="/editions/2026" className="hover:text-[var(--ink)]">
            Annual Editions
          </Link>
          <Link href="/about" className="hover:text-[var(--ink)]">
            Methodology
          </Link>
          <Link href="/admin" className="hover:text-[var(--ink)]">
            Curator Access
          </Link>
        </div>
      </div>
    </footer>
  );
}

export function GrainOverlay() {
  return (
    <div
      aria-hidden="true"
      className="pointer-events-none fixed inset-0 z-50 opacity-[0.03] mix-blend-overlay"
      style={{
        backgroundImage:
          'url("data:image/svg+xml,%3Csvg viewBox=\'0 0 200 200\' xmlns=\'http://www.w3.org/2000/svg\'%3E%3Cfilter id=\'n\'%3E%3CfeTurbulence type=\'fractalNoise\' baseFrequency=\'0.85\' numOctaves=\'3\' stitchTiles=\'stitch\'/%3E%3C/filter%3E%3Crect width=\'100%25\' height=\'100%25\' filter=\'url(%23n)\'/%3E%3C/svg%3E")',
      }}
    />
  );
}
