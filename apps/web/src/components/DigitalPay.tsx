"use client";

import { useState } from "react";

import { useActing } from "@/lib/acting";
import { browserApi, errorCode } from "@/lib/api/browser";
import type { components } from "@/lib/api/schema";
import { DIGITAL_PAYMENTS } from "@/lib/digital";
import { cleanReference, copiedNumber, lastSaid, type PayTo, shownNumber } from "@/lib/digital-pay";
import { apiErrorText, type Messages } from "@/lib/i18n";
import { AREA, BUTTON, BUTTON_DANGER, BUTTON_FINAL, BUTTON_QUIET, FIELD } from "@/lib/ui";
import { wrongAt } from "@/lib/wrong-at";

import { DoneLine } from "./DoneLine";
import { ProblemNotice } from "./Resilience";

type Method = components["schemas"]["PaymentClaimIn"]["method"];
type Words = Messages["digitalPay"];

/** The number, large, and a way to take it along to telebirr or the bank. */
export function PayNumber({ to, t }: { to: PayTo; t: Pick<Words, "copyNumber" | "copied"> }) {
  const [copied, setCopied] = useState(false);
  return (
    <div className="flex flex-wrap items-center gap-2">
      <p className="wrap-anywhere text-2xl font-extrabold" data-pay-number="">{shownNumber(to)}</p>
      <button type="button" className={BUTTON_QUIET} onClick={() => void navigator.clipboard?.writeText(copiedNumber(to)).then(() => setCopied(true), () => setCopied(false))}>
        {t.copyNumber}
      </button>
      {copied ? <p role="status" className="text-sm font-semibold text-highland">{t.copied}</p> : null}
    </div>
  );
}

type Props = {
  orderId: string;
  partId: string;
  payment: Pick<components["schemas"]["DigitalPaymentOut"], "claims" | "can_claim" | "can_report_problem">;
  /** What fits the place to pay, or else what was chosen at checkout. */
  usual: string;
  ways: Record<Method, string>;
  t: { digitalPay: Pick<Words, "havePaid" | "correct" | "method" | "reference" | "referenceHint" | "sendPaid" | "sent" | "back" | "help" | "helpLead" | "helpWhat" | "helpSend" | "helpSent">; apiErrors: Messages["apiErrors"] };
};

// "I have paid" and "Report a problem" on an accepted digital order (D-132).
// Both only tell somebody: nothing is released by them. What the API refuses
// is said, and the page is read again, because the order may have moved on.
export function DigitalPay({ orderId, partId, payment, usual, ways, t }: Props) {
  const w = t.digitalPay;
  const { busy, coming, act } = useActing();
  const [open, setOpen] = useState<"paid" | "help" | null>(null);
  const [closed, setClosed] = useState<"paid" | "help" | null>(null);
  const [said, setSaid] = useState("");
  const [problem, setProblem] = useState<{ code: string; text: string } | null>(null);
  const path = { params: { path: { order_id: orderId, seller_order_id: partId } } };
  const show = (next: "paid" | "help" | null) => {
    setProblem(null);
    setSaid("");
    setClosed(open);
    setOpen(next);
  };
  const send = (words: string, call: () => Promise<{ error?: unknown }>) => act(async () => {
    setProblem(null);
    const { error } = await call();
    if (error) {
      const code = errorCode(error);
      setProblem({ code, text: apiErrorText(t, code) });
      // It stands elsewhere by now: read the page again.
      return ["order_not_awaiting_payment", "payment_problem_reported"].includes(code);
    }
    setOpen(null);
    setSaid(words);
    return true;
  });
  /** The end of either form: what went wrong, whose "Try again" sends that
   * form, then its button and the way back. */
  const foot = (words: string, look = BUTTON) => (
    <>
      {problem ? <ProblemNotice code={problem.code} text={problem.text} retry="submit" busy={busy} /> : null}
      <div className="flex flex-wrap gap-2">
        <button type="submit" disabled={busy} className={look}>{words}</button>
        <button type="button" disabled={busy} onClick={() => show(null)} className={BUTTON_QUIET}>{w.back}</button>
      </div>
    </>
  );
  const first = lastSaid(payment) === "nothing";
  return (
    <div className="space-y-3" data-digital-paid="">
      {said && !coming ? <DoneLine words={said} /> : null}
      <div className="flex flex-wrap gap-2 empty:hidden">
        {payment.can_claim && open !== "paid" ? (
          <button type="button" disabled={busy} autoFocus={closed === "paid" && open === null} onClick={() => show("paid")} className={first ? `${BUTTON} w-full sm:w-auto` : BUTTON_QUIET}>
            {first ? w.havePaid : w.correct}
          </button>
        ) : null}
        {payment.can_report_problem && open !== "help" ? (
          <button type="button" disabled={busy} autoFocus={closed === "help" && open === null} onClick={() => show("help")} className={BUTTON_DANGER}>{w.help}</button>
        ) : null}
      </div>
      {open === "paid" && payment.can_claim ? (
        <form
          className="space-y-3"
          onSubmit={(event) => {
            event.preventDefault();
            const form = new FormData(event.currentTarget);
            const reference = cleanReference(String(form.get("reference") ?? ""));
            if (!reference) {
              return wrongAt(event.currentTarget, "reference", apiErrorText(t, "payment_reference_invalid"));
            }
            void send(w.sent, () => browserApi.POST("/api/v1/me/orders/{order_id}/seller-orders/{seller_order_id}/paid", { ...path, body: { method: String(form.get("method")) as Method, reference } }));
          }}
        >
          <label className="block space-y-1">
            <span className="text-sm font-semibold">{w.method}</span>
            <select name="method" autoFocus defaultValue={payment.claims.at(-1)?.method ?? usual} className={FIELD}>
              {(DIGITAL_PAYMENTS as readonly Method[]).map((way) => <option key={way} value={way}>{ways[way]}</option>)}
            </select>
          </label>
          <label className="block space-y-1">
            <span className="text-sm font-semibold">{w.reference}</span>
            <input name="reference" required maxLength={80} autoComplete="off" autoCapitalize="characters" spellCheck={false} className={FIELD} />
            <span className="block text-sm text-slate">{w.referenceHint}</span>
          </label>
          {foot(w.sendPaid)}
        </form>
      ) : null}
      {open === "help" && payment.can_report_problem ? (
        <form
          className="space-y-3"
          onSubmit={(event) => {
            event.preventDefault();
            const description = String(new FormData(event.currentTarget).get("description") ?? "").trim();
            void send(w.helpSent, () => browserApi.POST("/api/v1/me/orders/{order_id}/seller-orders/{seller_order_id}/payment-problem", { ...path, body: { description } }));
          }}
        >
          <p className="text-sm">{w.helpLead}</p>
          <label className="block space-y-1">
            <span className="text-sm font-semibold">{w.helpWhat}</span>
            <textarea name="description" required autoFocus minLength={3} maxLength={2000} rows={3} className={AREA} />
          </label>
          {foot(w.helpSend, BUTTON_FINAL)}
        </form>
      ) : null}
    </div>
  );
}
