import type { components } from "@/lib/api/schema";
import { formatDateTime } from "@/lib/format";
import { fill, type Locale, type Messages } from "@/lib/i18n";

import { Note } from "./Note";

// What stands of paying for a digital item on the shop's page of an order. In a file of its own: the
// form with which a buyer pays (`DigitalPay`) is nothing for a shop, and its page is nearly full (D-180).

/** MarkX staff ended the order (D-135): that they did, whether the reason can still
 * be answered (D-137), and who has the money. */
export function EndedByStaff({ payment, shop = false, t }: { payment: Pick<components["schemas"]["DigitalPaymentOut"], "ended_by_staff" | "can_answer_staff" | "answer_staff_days"> | null | undefined; shop?: boolean; t: Pick<Messages, "digitalPay"> }) {
  const w = t.digitalPay;
  if (!payment?.ended_by_staff) return null;
  return (
    <Note tone="problem" className="space-y-1 text-sm" data-ended-by-staff="">
      <p className="font-semibold">{payment.can_answer_staff ? fill(w.staffEnded, { days: payment.answer_staff_days }) : w.staffEndedOver}</p>
      <p>{shop ? w.staffEndedShop : w.staffEndedBuyer}</p>
    </Note>
  );
}

/** What the buyer said of paying, as the shop reads it: before the buttons
 * that answer it. */
export function BuyerSaidPaid({ order, lang, t }: { order: components["schemas"]["SellerOrderOut"]; lang: Locale; t: Messages }) {
  const w = t.digitalPay;
  const payment = order.digital_payment;
  if (!payment || order.status !== "confirmed") return null;
  const said = payment.claims.at(-1);
  const to = payment.pay_to;
  const date = (value: string | null | undefined) => (value ? formatDateTime(value, lang) : "");
  const way = (method: string) => ({ telebirr: t.checkout.pay_telebirr, bank_transfer: t.checkout.pay_bank_transfer, ethqr: t.checkout.pay_ethqr })[method] ?? method;
  return (
    <Note tone={said && !said.answer ? "good" : "plain"} strong={Boolean(said && !said.answer)} className="space-y-2" data-buyer-said-paid="">
      {to ? <p className="wrap-anywhere text-sm">{fill(w.buyerTold, { where: (to.kind === "bank" ? to.bank_name : w.kind_telebirr) ?? "", last4: to.account_last4, name: to.account_name })}</p> : null}
      {said ? (
        <>
          <p className="wrap-anywhere font-bold">{fill(w.buyerSaid, { method: way(said.method), reference: said.reference, date: date(said.claimed_at) })}</p>
          <p className="text-sm">{said.answer ? fill(w.youAnswered, { date: date(said.answered_at) }) : w.buyerSaidDo}</p>
        </>
      ) : <p className="font-semibold">{t.digital.sellerWaiting}</p>}
      {payment.end_opens_at && !payment.can_end ? <p className="text-sm text-slate">{fill(w.endLater, { date: date(payment.end_opens_at) })}</p> : null}
      {payment.problem_reported_at ? <p className="font-semibold text-clay">{fill(w.buyerAsked, { date: date(payment.problem_reported_at) })}</p> : null}
    </Note>
  );
}
