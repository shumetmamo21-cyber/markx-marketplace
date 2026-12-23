import type { components } from "@/lib/api/schema";
import { allFree, billStage, formatMonth, lastFreeDay } from "@/lib/bills";
import { formatDate, formatDay, formatPrice } from "@/lib/format";
import { fill, type Locale, type Messages } from "@/lib/i18n";
import { CARD, HEADING } from "@/lib/ui";

import { Mark } from "./StatusBadge";

// One shop's monthly bill for MarkX's fee (D-116), as the shop and staff
// read it. Every figure is the API's own; nothing is added up here.

type Bill = components["schemas"]["BillOut"];
type Terms = { payment_details?: string | null; pause_after_days: number };
type T = Pick<Messages, "seller">;

export function BillSummary({ bill, lang, t, heading = "p" }: { bill: Bill; lang: Locale; t: T; heading?: "p" | "h1" }) {
  const s = t.seller;
  const stage = billStage(bill);
  const Title = heading;
  return (
    <div className="space-y-1">
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <Title className={heading === "h1" ? "text-2xl font-extrabold" : "font-bold"}>{fill(s.billFor, { month: formatMonth(bill.month, lang) })}</Title>
        <Mark tone={stage === "overdue" ? "problem" : stage === "paid" ? "good" : stage === "due" ? "waiting" : "plain"}>{s[`billStage_${stage}`]}</Mark>
      </div>
      <p className="price text-lg font-bold">{bill.total_santim > 0 ? fill(stage === "paid" ? "{amount}" : s.billTotal, { amount: formatPrice(bill.total_santim, lang) }) : allFree(bill) ? s.billNothingToPayFree : s.billNothingToPay}</p>
      {(stage === "due" || stage === "overdue") && bill.due_at ? <p className="text-sm">{fill(s.billDue, { date: formatDay(bill.due_at, lang) })}</p> : null}
      {bill.free_sales && bill.free_until ? <p className="text-sm font-semibold text-pine">{fill(s.billFreeSales, { count: bill.free_sales, date: formatDate(lastFreeDay(bill.free_until), lang) })}</p> : null}
      {bill.paid_at ? <p className="text-sm text-pine">{fill(s.billPaidOn, { date: formatDay(bill.paid_at, lang) })}</p> : null}
    </div>
  );
}

export function BillLines({ bill, lang, t }: { bill: Bill; lang: Locale; t: T }) {
  const s = t.seller;
  const figures: [string, number][] = [
    [s.billSales, bill.sales_santim],
    [s.billFees, bill.fees_santim],
    ...(bill.reversals_santim ? ([[s.billReversals, -bill.reversals_santim]] as [string, number][]) : []),
    ...(bill.credit_santim ? ([[s.billCredit, -bill.credit_santim]] as [string, number][]) : []),
  ];
  return (
    <section className={`${CARD} space-y-3 p-4`}>
      <ul className="space-y-1 text-sm">
        {figures.map(([label, amount]) => (
          <li key={label} className="price">{fill(label, { amount: formatPrice(amount, lang) })}</li>
        ))}
      </ul>
      <h2 className={HEADING}>{s.billLinesTitle}</h2>
      <ul className="divide-y divide-line text-sm">
        {bill.lines.map((line, index) => (
          <li key={index} className="flex flex-wrap items-baseline justify-between gap-x-3 py-2">
            <span className="min-w-0">
              {line.kind === "credit"
                ? fill(s.billLineCredit, { month: line.from_month ? formatMonth(line.from_month, lang) : "" })
                : fill(line.kind === "fee" ? (line.free ? s.billLineFree : s.billLineFee) : s.billLineReversal, { code: line.order_code ?? "" })}
              <span className="block text-slate">
                {formatDay(line.happened_at, lang)}
                {line.kind === "credit" ? null : <> · {fill(s.billLineItems, { amount: formatPrice(line.item_value_santim, lang) })}</>}
              </span>
            </span>
            <span className="price font-semibold">{formatPrice(line.amount_santim, lang)}</span>
          </li>
        ))}
      </ul>
    </section>
  );
}

/** How to pay MarkX: the founder's details, or a plain word that they are
 * not published yet; and the overdue rule as the settings hold it (`rule`: not
 * for a shop that is closed, whose orders nothing can pause). */
export function PaymentTerms({ terms, t, owed = true, rule = true }: { terms: Terms; t: T; owed?: boolean; rule?: boolean }) {
  const s = t.seller;
  return (
    <section className={`${CARD} space-y-2 p-4 text-sm`}>
      <h2 className={HEADING}>{s.howToPayTitle}</h2>
      {owed ? <p>{s.howToPayLead}</p> : null}
      {terms.payment_details ? (
        <p className="whitespace-pre-line break-words rounded-card bg-mint p-3 font-semibold">{terms.payment_details}</p>
      ) : (
        <p className="font-semibold">{s.paymentDetailsMissing}</p>
      )}
      {rule ? <p className="text-slate">{fill(s.overdueRule, { days: terms.pause_after_days })}</p> : null}
    </section>
  );
}
