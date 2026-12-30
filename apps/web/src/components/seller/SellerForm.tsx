"use client";

import { type ReactNode, useState } from "react";

import { useActing } from "@/lib/acting";
import { errorCode } from "@/lib/api/browser";
import { apiErrorText, type Messages } from "@/lib/i18n";
import { BUTTON } from "@/lib/ui";

import { DoneLine } from "../DoneLine";
import { ProblemNotice } from "../Resilience";
import type { useTyped } from "./useTyped";

// The shape every form of the Seller centre shares, in a file of its own, so that a page with
// two of the forms does not load all of them (D-156, as the staff's since D-127).

/** `applying`: the words for what the phone kept, where a form keeps something (D-156). */
export type T = Pick<Messages, "seller" | "apiErrors"> & { applying?: Pick<Messages["applying"], "kept"> };
/** What the frame itself says; each form asks for its own words beside these. */
type FrameWords = Pick<Messages, "apiErrors"> & { seller: Pick<Messages["seller"], "saved">; applying?: Pick<Messages["applying"], "kept"> };
type Result = { error?: unknown };

export const text = (form: FormData, name: string) => String(form.get(name) ?? "").trim();
export const optional = (form: FormData, name: string) => text(form, name) || null;

/** One form: runs the call, shows the refusal in words, refreshes on success.
 * `button`: how its button looks where it takes something away. `closed`: it
 * cannot be sent now, and `children` say why. `onSubmit` answers null where the step asks something
 * first (`AskAgain`, D-190): then nothing was done, and nothing is wrong. `typed`: what is typed stays on the phone until
 * it has arrived. */
export function SellerForm({ t, onSubmit, children, label, done, reset = false, button = BUTTON, closed = false, typed }: {
  t: FrameWords;
  onSubmit: (form: FormData) => Promise<Result | null>;
  children: ReactNode;
  label: string;
  done?: string;
  reset?: boolean;
  button?: string;
  closed?: boolean;
  typed?: ReturnType<typeof useTyped>;
}) {
  const { busy, act } = useActing();
  const [message, setMessage] = useState<{ ok: boolean; text: string; code: string } | null>(null);
  return (
    <form
      ref={typed?.form}
      onInput={typed?.onInput}
      // Never into the address, should it be sent before the scripts have come.
      method="post"
      className="space-y-3"
      onSubmit={(event) => {
        event.preventDefault();
        const element = event.currentTarget;
        void act(async () => {
          setMessage(null);
          const answer = await onSubmit(new FormData(element));
          if (!answer) return false;
          const { error } = answer;
          setMessage(error ? { ok: false, text: apiErrorText(t, errorCode(error)), code: errorCode(error) } : { ok: true, text: done ?? t.seller.saved, code: "" });
          if (!error) typed?.sent();
          if (!error && reset) element.reset();
          return !error;
        });
      }}
    >
      {typed?.back && t.applying ? <p role="status" className="text-sm font-semibold text-highland">{t.applying.kept}</p> : null}
      {children}
      {closed ? null : <button type="submit" disabled={busy} className={button}>{label}</button>}
      {message?.ok ? <DoneLine words={message.text} /> : null}
      {message && !message.ok ? <ProblemNotice code={message.code} text={message.text} retry="submit" busy={busy} /> : null}
    </form>
  );
}

export function Field({ label, children, hint }: { label: string; children: ReactNode; hint?: string }) {
  return (
    <label className="block space-y-1">
      <span className="block text-sm font-semibold">{label}</span>
      {children}
      {hint ? <span className="block text-sm text-slate">{hint}</span> : null}
    </label>
  );
}
