"use client";

import { useState } from "react";

import { useActing } from "@/lib/acting";
import { browserApi, errorCode } from "@/lib/api/browser";
import type { components } from "@/lib/api/schema";
import { amountToSantim, santimAsTyped } from "@/lib/amounts";
import { cleanReference } from "@/lib/digital-pay";
import { apiErrorText, type ErrorTexts, type Messages } from "@/lib/i18n";
import { BUTTON, BUTTON_QUIET, FIELD } from "@/lib/ui";
import { wrongAt } from "@/lib/wrong-at";

import { DoneLine } from "./DoneLine";
import { ProblemNotice } from "./Resilience";

type Claim = components["schemas"]["BillClaimOut"];
type Body = components["schemas"]["BillClaimIn"];

type Props = {
  /** On the shop's own page, or by whoever opened a shop that may be closed (D-131). */
  of: { sellerId: string; billId: string } | { billId: string };
  /** What the shop said and staff have not looked at yet: it is corrected then. */
  claim: Claim | null;
  /** The bill is paid: this says that it was paid once more. */
  paid: boolean;
  /** What is left, in santim; and the days on which it can have been paid. */
  left: number;
  /** How the bill stands on this page: when that has changed since, nothing is said by it. */
  stands: string;
  first: string;
  today: string;
  t: ErrorTexts & Pick<Messages, "billPay">;
};

// "I have paid" (D-175): the shop's word about a payment for its bill. It pays nothing by itself:
// staff look, and the page says so. When they have looked in the meantime, or somebody else of
// the shop has said it, the page is read again and shows it.
export function SayPaid({ of, claim, paid, left, stands, first, today, t }: Props) {
  const p = t.billPay;
  const { busy, coming, act } = useActing();
  const [open, setOpen] = useState(false);
  const [said, setSaid] = useState({ words: "", plain: false });
  const [problem, setProblem] = useState<{ code: string; text: string } | null>(null);
  const refuse = (code: string, text = apiErrorText(t, code)) => setProblem({ code, text });
  const send = (body: Body) => act(async () => {
    setProblem(null);
    const { error } = "sellerId" in of
      ? await browserApi.POST("/api/v1/seller/{seller_id}/bills/{bill_id}/claim", { params: { path: { seller_id: of.sellerId, bill_id: of.billId } }, body })
      : await browserApi.POST("/api/v1/seller/owed/{bill_id}/claim", { params: { path: { bill_id: of.billId } }, body });
    // MarkX has looked since this page was opened, or somebody else of the shop has said it: the
    // page is read again and shows how it stands.
    const older = error && errorCode(error) === "bill_said_changed";
    if (error && !older) {
      refuse(errorCode(error));
      return false;
    }
    setOpen(false);
    setSaid(older ? { words: apiErrorText(t, "bill_said_changed"), plain: true } : { words: p.sent, plain: false });
    return true;
  });
  return (
    <div className="space-y-3" data-say-paid="">
      {said.words && !coming && !open ? <DoneLine words={said.words} className={said.plain ? "font-semibold" : undefined} /> : null}
      {paid && !claim && !open ? <p className="text-sm">{p.againLead}</p> : null}
      {open ? (
        <form
          className="space-y-3"
          onSubmit={(event) => {
            event.preventDefault();
            const form = new FormData(event.currentTarget);
            const reference = cleanReference(String(form.get("reference") ?? ""));
            const amount = amountToSantim(String(form.get("amount") ?? ""));
            if (!amount) return wrongAt(event.currentTarget, "amount", p.badAmount);
            if (!reference) return wrongAt(event.currentTarget, "reference", apiErrorText(t, "payment_reference_invalid"));
            void send({ paid_on: String(form.get("paid_on")), method: String(form.get("method")) as Body["method"], amount_santim: amount, reference, stands });
          }}
        >
          <p className="text-sm">{p.formLead}</p>
          <label className="block space-y-1">
            <span className="text-sm font-semibold">{p.day}</span>
            <input name="paid_on" type="date" required autoFocus min={first} max={today} defaultValue={claim?.paid_on ?? today} className={FIELD} />
          </label>
          <label className="block space-y-1">
            <span className="text-sm font-semibold">{p.method}</span>
            <select name="method" defaultValue={claim?.method ?? "telebirr"} className={FIELD}>
              <option value="telebirr">{p.method_telebirr}</option>
              <option value="bank_transfer">{p.method_bank_transfer}</option>
            </select>
          </label>
          <label className="block space-y-1">
            <span className="text-sm font-semibold">{p.amount}</span>
            <input name="amount" required inputMode="decimal" autoComplete="off" defaultValue={claim ? santimAsTyped(claim.amount_santim) : left ? santimAsTyped(left) : ""} className={FIELD} />
          </label>
          <label className="block space-y-1">
            <span className="text-sm font-semibold">{p.reference}</span>
            <input name="reference" required maxLength={80} autoComplete="off" autoCapitalize="characters" spellCheck={false} defaultValue={claim?.reference} className={FIELD} />
            <span className="block text-sm text-slate">{p.referenceHint}</span>
          </label>
          {problem ? <ProblemNotice code={problem.code} text={problem.text} retry="submit" busy={busy} /> : null}
          <div className="flex flex-wrap gap-2">
            <button type="submit" disabled={busy} className={BUTTON}>{p.send}</button>
            <button type="button" disabled={busy} onClick={() => { setProblem(null); setOpen(false); }} className={BUTTON_QUIET}>{p.back}</button>
          </div>
        </form>
      ) : (
        <button type="button" disabled={busy} onClick={() => { setSaid({ words: "", plain: false }); setOpen(true); }} className={claim || paid ? BUTTON_QUIET : `${BUTTON} w-full sm:w-auto`}>
          {claim ? p.correct : paid ? p.again : p.havePaid}
        </button>
      )}
    </div>
  );
}
