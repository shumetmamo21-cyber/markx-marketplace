"use client";

import { useRouter } from "next/navigation";
import { type ReactNode, useState } from "react";

import { errorCode } from "@/lib/api/browser";
import type { AskWords } from "@/lib/ask-again";
import { apiErrorText, type ErrorTexts, type Messages } from "@/lib/i18n";
import { BUTTON, BUTTON_FINAL, FIELD } from "@/lib/ui";

import { AskAgain, useAskAgain } from "../AskAgain";
import { ProblemNotice } from "../Resilience";
import { proveStaff } from "./prove-staff";

// The shape every staff form shares. In a file of its own, so that a page
// with two of the forms does not load all of them (page weight, D-127).

export type StaffResult = { error?: unknown };

export const field = FIELD;
// Green for every positive step, red only for what takes something away (D-113).
export const button = BUTTON;
export const dangerButton = BUTTON_FINAL;

/** One staff form: runs the call, shows the API's refusal in words, refreshes on success. `clears`: what was
 * written is sent and gone, for a form that stays for the next message. `asks`: an important step (D-190), which asks for the
 * staff password once more, with these words. */
export function StaffForm({ t, onSubmit, children, label, danger = false, clears = false, asks }: { t: ErrorTexts & { admin: Pick<Messages["admin"], "done"> }; onSubmit: (form: FormData) => Promise<StaffResult>; children: ReactNode; label: string; danger?: boolean; clears?: boolean; asks?: AskWords }) {
  const router = useRouter();
  const ask = useAskAgain({ prove: proveStaff });
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<{ ok: boolean; text: string; code: string } | null>(null);
  return (
    <form
      method="post"
      className="space-y-3"
      onSubmit={async (event) => {
        event.preventDefault();
        const written = event.currentTarget;
        const form = new FormData(written);
        setBusy(true);
        setMessage(null);
        const answer = asks ? await ask.run(() => onSubmit(form)) : await onSubmit(form);
        setBusy(false);
        if (!answer) return;
        const { error } = answer;
        if (error) setMessage({ ok: false, text: apiErrorText(t, errorCode(error)), code: errorCode(error) });
        else {
          setMessage({ ok: true, text: t.admin.done, code: "" });
          if (clears) written.reset();
          router.refresh();
        }
      }}
    >
      {children}
      {asks ? <AskAgain ask={ask} words={asks} /> : null}
      <button type="submit" disabled={busy} className={danger ? dangerButton : button}>{label}</button>
      {message?.ok ? <p role="status" className="font-semibold text-highland">{message.text}</p> : null}
      {message && !message.ok ? <ProblemNotice code={message.code} text={message.text} retry="submit" busy={busy} /> : null}
    </form>
  );
}
