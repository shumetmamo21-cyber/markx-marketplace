"use client";

import { useState } from "react";

import { browserApi, errorCode } from "@/lib/api/browser";
import type { components } from "@/lib/api/schema";
import { apiErrorText, type ErrorTexts, type Messages } from "@/lib/i18n";
import { AREA, BUTTON_QUIET, CARD, FIELD } from "@/lib/ui";

import { ProblemNotice } from "./Resilience";

type Target = components["schemas"]["ReportTarget"];
type Reason = components["schemas"]["ReportReason"];
const REASONS: Reason[] = ["counterfeit", "prohibited", "wrong_information", "offensive", "fraud", "spam", "other"];

type Props = {
  /** A product, listing or review by its id; a shop by its link name. */
  target: { type: "product" | "offer" | "review" | "question"; id: string } | { type: "store"; slug: string };
  /** Of a review or a question: whoever wrote it may be reported too (D-216). */
  writer?: Extract<Target, "review_writer" | "question_writer">;
  t: Pick<Messages, "report"> & ErrorTexts & { reasons: Messages["labels"]["reportReason"] };
};

// A report link on every listing, shop and review (blueprint C-30, D-067).
// Anyone may send one, signed in or not; the API limits how many, refuses a
// second open report from the same person, and decides what is visible.
export function ReportForm({ target, writer, t }: Props) {
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<{ ok: boolean; text: string; code: string } | null>(null);
  const title = t.report[target.type];
  if (message?.ok) return <p role="status" className="text-sm font-semibold text-highland">{message.text}</p>;
  return (
    <details className="text-sm">
      <summary className="flex min-h-12 w-fit cursor-pointer items-center text-slate underline">{title}</summary>
      <form
        className={`${CARD} mt-2 space-y-3 p-3`}
        aria-label={title}
        onSubmit={async (event) => {
          event.preventDefault();
          const form = new FormData(event.currentTarget);
          const note = String(form.get("note") ?? "").trim();
          setBusy(true);
          setMessage(null);
          const { error } = await browserApi.POST("/api/v1/reports", {
            body: {
              target_type: writer && form.get("what") === "person" ? writer : target.type,
              ...(target.type === "store" ? { store_slug: target.slug } : { target_id: target.id }),
              reason: String(form.get("reason")) as Reason,
              note: note || null,
            },
          });
          setBusy(false);
          setMessage(error ? { ok: false, text: apiErrorText(t, errorCode(error)), code: errorCode(error) } : { ok: true, text: t.report.thanks, code: "" });
        }}
      >
        {writer ? (
          <fieldset>
            <legend className="font-semibold">{t.report.what}</legend>
            <label className="flex min-h-12 items-center gap-3"><input type="radio" name="what" value="words" defaultChecked className="h-5 w-5 shrink-0" />{t.report.whatWords}</label>
            <label className="flex min-h-12 items-center gap-3"><input type="radio" name="what" value="person" className="h-5 w-5 shrink-0" />{t.report.whatPerson}</label>
          </fieldset>
        ) : null}
        <label className="block space-y-1">
          <span className="font-semibold">{t.report.reason}</span>
          <select name="reason" className={FIELD}>
            {REASONS.map((reason) => <option key={reason} value={reason}>{t.reasons[reason]}</option>)}
          </select>
        </label>
        <label className="block space-y-1">
          <span className="font-semibold">{t.report.note}</span>
          <textarea name="note" maxLength={500} rows={2} className={AREA} />
        </label>
        <button type="submit" disabled={busy} className={BUTTON_QUIET}>{t.report.send}</button>
        {message ? <ProblemNotice code={message.code} text={message.text} retry="submit" busy={busy} /> : null}
      </form>
    </details>
  );
}
