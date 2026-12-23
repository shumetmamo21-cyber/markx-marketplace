"use client";

import { useRouter } from "next/navigation";
import { type ReactNode, useState } from "react";

import { errorCode } from "@/lib/api/browser";
import { apiErrorText, type ErrorTexts, type Messages } from "@/lib/i18n";

import { ProblemNotice } from "../Resilience";

// The shape every staff form shares. In a file of its own, so that a page
// with two of the forms does not load all of them (page weight, D-127).

export type StaffResult = { error?: unknown };

export const field = "min-h-12 w-full rounded-card border border-line bg-white px-3";
// Green for every positive step, red only for what takes something away (D-113).
export const button = "min-h-12 rounded-card bg-highland px-5 font-bold text-white disabled:opacity-60";
export const dangerButton = "min-h-12 rounded-card bg-clay px-5 font-bold text-white disabled:opacity-60";

/** One staff form: runs the call, shows the API's refusal in words, refreshes on success. */
export function StaffForm({ t, onSubmit, children, label, danger = false }: { t: ErrorTexts & { admin: Pick<Messages["admin"], "done"> }; onSubmit: (form: FormData) => Promise<StaffResult>; children: ReactNode; label: string; danger?: boolean }) {
  const router = useRouter();
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<{ ok: boolean; text: string; code: string } | null>(null);
  return (
    <form
      method="post"
      className="space-y-3"
      onSubmit={async (event) => {
        event.preventDefault();
        const form = new FormData(event.currentTarget);
        setBusy(true);
        setMessage(null);
        const { error } = await onSubmit(form);
        setBusy(false);
        if (error) setMessage({ ok: false, text: apiErrorText(t, errorCode(error)), code: errorCode(error) });
        else {
          setMessage({ ok: true, text: t.admin.done, code: "" });
          router.refresh();
        }
      }}
    >
      {children}
      <button type="submit" disabled={busy} className={danger ? dangerButton : button}>{label}</button>
      {message?.ok ? <p role="status" className="font-semibold text-highland">{message.text}</p> : null}
      {message && !message.ok ? <ProblemNotice code={message.code} text={message.text} retry="submit" busy={busy} /> : null}
    </form>
  );
}
