"use client";

import { type ReactNode, useState } from "react";

import { browserApi, errorCode } from "@/lib/api/browser";
import { amountToSantim } from "@/lib/amounts";
import type { ErrorTexts, Messages } from "@/lib/i18n";
import { BUTTON_QUIET } from "@/lib/ui";

import { useSay } from "../Notices";
import { field, StaffForm, type StaffResult } from "./StaffForm";

type T = ErrorTexts & { admin: Messages["admin"] };
const text = (form: FormData, name: string) => String(form.get(name) ?? "").trim();
/** A refusal the page gives before asking the API, shaped like the API's own. */
const refuse = (code: string): StaffResult => ({ error: { error: { code } } });
type Method = "telebirr" | "bank_transfer";

// What staff find of a payment that a shop has told MarkX of (D-175): one press for "all of it",
// and a field each for "a part" and "nothing". Every answer names the word it answers: one that the
// shop has corrected in the meantime is not answered unread.
export function BillAnswerForms({ billId, claimId, all, t }: { billId: string; claimId: string; all: string; t: T }) {
  const a = t.admin;
  const say = useSay();
  const [open, setOpen] = useState<"part" | "nothing" | null>(null);
  const send = async (found: "all" | "part" | "nothing", more: { amount_santim?: number; words?: string } = {}) => {
    const answer = await browserApi.POST("/api/v1/admin/bills/{bill_id}/answer", { params: { path: { bill_id: billId } }, body: { claim_id: claimId, found, ...more } });
    // Said above: these forms are gone with the answer.
    if (!answer.error) say?.(a.billAnswered);
    return answer;
  };
  return (
    <div className="space-y-3" data-bill-answer="">
      <StaffForm t={t} label={all} onSubmit={() => send("all")}>{null}</StaffForm>
      <div className="flex flex-wrap gap-2">
        {(["part", "nothing"] as const).map((one) => (
          <button key={one} type="button" aria-expanded={open === one} onClick={() => setOpen(open === one ? null : one)} className={BUTTON_QUIET}>
            {one === "part" ? a.billPart : a.billNothing}
          </button>
        ))}
      </div>
      {open === "part" ? (
        <StaffForm key="part" t={t} label={a.billPart} onSubmit={async (form) => {
          const amount = amountToSantim(text(form, "amount"));
          return amount ? send("part", { amount_santim: amount }) : refuse("bill_payment_amount");
        }}>
          <label className="block space-y-1"><span className="text-sm font-semibold">{a.billPartAmount}</span><input name="amount" required autoFocus inputMode="decimal" autoComplete="off" className={field} /></label>
        </StaffForm>
      ) : null}
      {open === "nothing" ? (
        <StaffForm key="nothing" t={t} label={a.billNothing} danger onSubmit={(form) => send("nothing", { words: text(form, "words") })}>
          <label className="block space-y-1">
            <span className="text-sm font-semibold">{a.billNothingWords}</span>
            <textarea name="words" required autoFocus minLength={3} maxLength={500} rows={3} className={`${field} py-2`} />
            <span className="block text-sm text-slate">{a.billNothingHint}</span>
          </label>
        </StaffForm>
      ) : null}
    </div>
  );
}

/** A payment that no shop has announced, all of the bill or a part; or, of a bill that is paid,
 * another one. `seen`: what the page says has come, so that nothing is written down twice. */
export function WriteDownPayment({ billId, left, seen, onceMore, today, children, t }: { billId: string; left: string; seen: number; onceMore: boolean; today: string; children?: ReactNode; t: T }) {
  const a = t.admin;
  const say = useSay();
  // The reference stands beside another payment already: staff say that they have looked.
  const [counted, setCounted] = useState(false);
  return (
    <StaffForm
      t={t}
      label={a.billWriteDown}
      clears
      onSubmit={async (form) => {
        const amount = amountToSantim(text(form, "amount"));
        if (!amount) return refuse("bill_payment_amount");
        const answer = await browserApi.POST("/api/v1/admin/bills/{bill_id}/paid", {
          params: { path: { bill_id: billId } },
          body: { method: text(form, "method") as Method, reference: text(form, "reference") || null, amount_santim: amount, paid_on: text(form, "paid_on") || null, seen_santim: seen, once_more: onceMore, same_reference: form.get("same_reference") === "on" },
        });
        if (answer.error) setCounted(counted || errorCode(answer.error) === "bill_reference_counted");
        else say?.(a.billWritten);
        return answer;
      }}
    >
      {children}
      <fieldset className="space-y-1">
        <legend className="text-sm font-semibold">{a.billPaidBy}</legend>
        <label className="flex min-h-12 items-center gap-2"><input type="radio" name="method" value="telebirr" defaultChecked className="h-5 w-5" />{a.billMethod_telebirr}</label>
        <label className="flex min-h-12 items-center gap-2"><input type="radio" name="method" value="bank_transfer" className="h-5 w-5" />{a.billMethod_bank_transfer}</label>
      </fieldset>
      <label className="block space-y-1"><span className="text-sm font-semibold">{a.billAmount}</span><input name="amount" required inputMode="decimal" autoComplete="off" defaultValue={left} className={field} /></label>
      <label className="block space-y-1"><span className="text-sm font-semibold">{a.billReference}</span><input name="reference" maxLength={120} autoComplete="off" className={field} /></label>
      <label className="block space-y-1"><span className="text-sm font-semibold">{a.billPaidDay}</span><input name="paid_on" type="date" max={today} className={field} /></label>
      {counted ? <label className="flex min-h-12 items-center gap-2 font-semibold"><input type="checkbox" name="same_reference" autoFocus className="h-5 w-5" />{a.billSameReference}</label> : null}
    </StaffForm>
  );
}

/** More time for one bill, until a day, with a word that the shop reads (D-189). `first` and `last`: the
 * days that the API takes now, and the same two in words. */
export function MoreTimeForm({ billId, first, last, between, t }: { billId: string; first: string; last: string; between: string; t: T }) {
  const a = t.admin;
  const say = useSay();
  return (
    <StaffForm
      t={t}
      label={a.billMoreTimeGive}
      clears
      onSubmit={async (form) => {
        const answer = await browserApi.POST("/api/v1/admin/bills/{bill_id}/more-time", { params: { path: { bill_id: billId } }, body: { until: text(form, "until"), words: text(form, "words") } });
        if (!answer.error) say?.(a.billMoreTimeGiven);
        return answer;
      }}
    >
      <label className="block space-y-1">
        <span className="text-sm font-semibold">{a.billMoreTimeDay}</span>
        <input name="until" type="date" required min={first} max={last} className={field} />
        <span className="block text-sm text-slate">{between}</span>
      </label>
      <label className="block space-y-1">
        <span className="text-sm font-semibold">{a.billMoreTimeWords}</span>
        <textarea name="words" required minLength={3} maxLength={500} rows={3} className={`${field} py-2`} />
        <span className="block text-sm text-slate">{a.billMoreTimeHint}</span>
      </label>
    </StaffForm>
  );
}
