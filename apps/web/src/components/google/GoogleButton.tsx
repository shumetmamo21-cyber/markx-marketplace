"use client";

import { useState } from "react";

import { browserApi, errorCode } from "@/lib/api/browser";
import { safeGoogleAddress } from "@/lib/google";
import { apiErrorText, type Locale, type Messages } from "@/lib/i18n";

import { ProblemNotice } from "../Resilience";

type T = Pick<Messages, "apiErrors"> & { google: Pick<Messages["google"], "continue" | "starting"> };

/** "Continue with Google" (D-205): this same tab goes to Google, and comes back to `/google`. */
export function GoogleButton({ lang, t, next, label }: { lang: Locale; t: T; next: string; label?: string }) {
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState<{ code: string; text: string } | null>(null);
  const start = async () => {
    setBusy(true);
    setProblem(null);
    const { data, error } = await browserApi.POST("/api/v1/auth/google", { body: { language: lang, next } });
    const to = data ? safeGoogleAddress(data.address) : null;
    if (to) return window.location.assign(to); // the button stays busy until Google's page is there
    setBusy(false);
    setProblem({ code: errorCode(error), text: apiErrorText(t, errorCode(error)) });
  };
  return (
    <div className="space-y-2" data-google="">
      <GoogleLook onClick={() => void start()} busy={busy}>{busy ? t.google.starting : label ?? t.google.continue}</GoogleLook>
      {problem ? <ProblemNotice code={problem.code} text={problem.text} className="font-semibold text-clay" /> : null}
    </div>
  );
}

/** As Google asks for it: its own sign in its own colours, on white, beside the words. */
export function GoogleLook({ onClick, busy, children }: { onClick: () => void; busy: boolean; children: string }) {
  return (
    <button type="button" onClick={onClick} disabled={busy} className="inline-flex min-h-12 w-full items-center justify-center gap-3 rounded-card border border-slate bg-white px-4 py-1.5 font-semibold disabled:opacity-60">
      {/* eslint-disable-next-line @next/next/no-img-element -- a small drawing of our own site */}
      <img src="/google.svg" alt="" width={20} height={20} className="shrink-0" />
      {children}
    </button>
  );
}
