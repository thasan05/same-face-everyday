"use client";

import React, { useState } from "react";
import { Check, Share2 } from "lucide-react";

export function ShareButton({ label = "Copy permanent link" }: { label?: string }) {
  const [copied, setCopied] = useState(false);

  const handleShare = async () => {
    const url = window.location.href;
    if (navigator.share) {
      try {
        await navigator.share({ title: document.title, url });
        return;
      } catch {
        // Fallback to clipboard
      }
    }
    await navigator.clipboard.writeText(url);
    setCopied(true);
    setTimeout(() => setCopied(false), 2000);
  };

  return (
    <button
      type="button"
      onClick={handleShare}
      className="inline-flex min-h-10 items-center gap-2 rounded-md border border-[var(--line)] px-4 py-2 text-xs font-medium text-[var(--ink)] transition-colors hover:border-[var(--accent)]"
    >
      {copied ? <Check className="h-3.5 w-3.5 text-emerald-500" aria-hidden="true" /> : <Share2 className="h-3.5 w-3.5" aria-hidden="true" />}
      <span>{copied ? "Link copied" : label}</span>
    </button>
  );
}
