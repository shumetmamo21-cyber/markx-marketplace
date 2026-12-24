import type { components } from "@/lib/api/schema";
import { lastSaid, shownNumber } from "@/lib/digital-pay";
import { formatDateTime, formatPrice } from "@/lib/format";
import { fill, type Locale, type Messages } from "@/lib/i18n";

import { DigitalPay, PayNumber } from "./DigitalPay";
import { Note } from "./Note";

type Part = components["schemas"]["BuyerSellerOrderOut"];

/** Paying the shop for an accepted digital item, on its buyer's own order
 * page (D-132): where to pay and the name to look for, then "I have paid",
 * the shop's answer, and MarkX's help when the shop leaves the buyer alone. */
export function DigitalPayPart({ orderId, part, method, lang, t }: { orderId: string; part: Part; method: string; lang: Locale; t: Messages }) {
  const w = t.digitalPay;
  const payment = part.digital_payment;
  if (!payment) return null;
  const to = payment.pay_to;
  const said = payment.claims.at(-1);
  const stands = lastSaid(payment);
  const amount = formatPrice(part.total_santim, lang);
  const ways = { telebirr: t.checkout.pay_telebirr, bank_transfer: t.checkout.pay_bank_transfer, ethqr: t.checkout.pay_ethqr };
  const date = (value: string | null | undefined) => (value ? formatDateTime(value, lang) : "");
  return (
    <Note tone={stands === "not_received" || payment.hold_back ? "problem" : "good"} strong as="section" aria-label={t.digital.payTitle} className="space-y-3" data-digital-pay="">
      <h3 className="font-bold">{t.digital.payTitle}</h3>
      {payment.hold_back === "shop_suspended" ? <p className="font-bold text-clay">{w.stopped}</p> : to && payment.hold_back === "changed_since" ? (
        // What they were told stays to be read, but nothing asks to pay to it.
        <div className="space-y-1">
          <p className="font-bold text-clay">{w.changed}</p>
          <p className="wrap-anywhere text-sm">{fill(w.toldBefore, { where: (to.kind === "bank" ? to.bank_name : w.kind_telebirr) ?? "", number: shownNumber(to), name: to.account_name })}</p>
        </div>
      ) : to ? (
        <div className="space-y-1">
          <p>{fill(w.payTo, { store: part.store_name, amount })}</p>
          <p className="font-semibold">{to.kind === "bank" ? to.bank_name : w.kind_telebirr}</p>
          <PayNumber to={to} t={{ copyNumber: w.copyNumber, copied: w.copied }} />
          <p className="wrap-anywhere text-lg font-bold">{fill(w.nameOnIt, { name: to.account_name })}</p>
          <p className="text-sm">{w.checkName}</p>
        </div>
      ) : (
        <p>{fill(t.digital.payLead, { store: part.store_name, amount, method })}</p>
      )}
      {stands === "nothing" && !payment.hold_back ? <p className="text-sm">{w.thenSay}</p> : null}
      {said ? (
        <div className="space-y-1 border-t border-line pt-3">
          <p className="wrap-anywhere">{fill(w.youSaid, { date: date(said.claimed_at), method: ways[said.method as keyof typeof ways] ?? said.method, reference: said.reference })}</p>
          {stands === "waiting" ? <p className="text-sm">{w.waiting}</p> : (
            <>
              <p className="font-bold text-clay">{fill(w.notReceived, { date: date(said.answered_at) })}</p>
              <p className="text-sm">{w.notReceivedDo}</p>
              {payment.end_opens_at ? <p className="text-sm font-semibold">{fill(payment.problem_reported_at ? w.reportedEnds : w.notReceivedEnds, { date: date(payment.end_opens_at) })}</p> : null}
            </>
          )}
          {payment.problem_reported_at ? (
            <>
              <p className="font-semibold">{fill(w.helpAsked, { date: date(payment.problem_reported_at) })}</p>
              <p className="whitespace-pre-line wrap-anywhere text-sm text-slate">{payment.problem_text}</p>
              {payment.looked_at ? <p className="text-sm font-semibold">{fill(w.lookedAt, { date: date(payment.looked_at) })}</p> : null}
            </>
          ) : payment.problem_opens_at && !payment.can_report_problem ? (
            <p className="text-sm text-slate">{fill(w.helpFrom, { time: date(payment.problem_opens_at) })}</p>
          ) : null}
        </div>
      ) : null}
      <DigitalPay
        orderId={orderId}
        partId={part.id}
        payment={{ claims: payment.claims, can_claim: payment.can_claim, can_report_problem: payment.can_report_problem }}
        usual={to?.kind === "bank" ? "bank_transfer" : to ? "telebirr" : (part.payment_method ?? "telebirr")}
        ways={ways}
        t={{
          digitalPay: {
            havePaid: w.havePaid, correct: w.correct, method: w.method, reference: w.reference, referenceHint: w.referenceHint,
            sendPaid: w.sendPaid, sent: w.sent, back: w.back, help: w.help, helpLead: w.helpLead, helpWhat: w.helpWhat,
            helpSend: w.helpSend, helpSent: w.helpSent,
          },
          apiErrors: t.apiErrors,
        }}
      />
    </Note>
  );
}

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

/** The same for staff, with everything that was said and answered. */
export function StaffPaid({ part, lang, t }: { part: Part; lang: Locale; t: Messages }) {
  const w = t.digitalPay;
  const payment = part.digital_payment;
  if (!payment?.claims.length) return null;
  const to = payment.pay_to;
  const date = (value: string | null | undefined) => (value ? formatDateTime(value, lang) : "");
  const way = (method: string) => ({ telebirr: t.checkout.pay_telebirr, bank_transfer: t.checkout.pay_bank_transfer, ethqr: t.checkout.pay_ethqr })[method] ?? method;
  return (
    <div className="space-y-2 rounded-card border border-clay p-3 text-sm" data-staff-paid="">
      <h3 className="font-bold">{w.staffTitle}</h3>
      {to ? <p className="wrap-anywhere">{fill(w.buyerTold, { where: (to.kind === "bank" ? to.bank_name : w.kind_telebirr) ?? "", last4: to.account_last4, name: to.account_name })}</p> : null}
      <ul className="space-y-1">
        {payment.claims.map((claim, index) => (
          <li key={index} className="wrap-anywhere">
            {fill(w.staffClaim, { date: date(claim.claimed_at), method: way(claim.method), reference: claim.reference })}
            {": "}
            {claim.answer ? fill(w.staffAnswered, { date: date(claim.answered_at) }) : w.staffUnanswered}
          </li>
        ))}
      </ul>
      {payment.problem_reported_at ? (
        <>
          <p className="font-semibold">{fill(w.staffHelp, { date: date(payment.problem_reported_at) })}</p>
          <p className="whitespace-pre-line wrap-anywhere">{payment.problem_text}</p>
          {payment.looked_at ? <p>{fill(w.lookedAt, { date: date(payment.looked_at) })}</p> : null}
        </>
      ) : null}
      {part.status === "confirmed" ? <p>{w.staffDo}</p> : null}
    </div>
  );
}
