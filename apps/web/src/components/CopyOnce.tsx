"use client";

import { useState } from "react";

import { BUTTON_QUIET } from "@/lib/ui";

/** "Copy" beside something that is shown once. Some browsers have no clipboard or refuse it:
 * the page then says so, and what is to be copied stays there to select. */
export function CopyOnce({ value, label, t }: { value: string; label: string; t: { copied: string; copyFailed: string } }) {
  const [copy, setCopy] = useState<"none" | "copied" | "failed">("none");
  return (
    <div className="space-y-1">
      <button
        type="button"
        className={`${BUTTON_QUIET} max-w-full wrap-anywhere`}
        onClick={() => void navigator.clipboard.writeText(value).then(() => setCopy("copied"), () => setCopy("failed")).catch(() => setCopy("failed"))}
      >
        {label}
      </button>
      <p role="status" className="text-sm font-semibold text-highland">{copy === "copied" ? t.copied : copy === "failed" ? t.copyFailed : ""}</p>
    </div>
  );
}
