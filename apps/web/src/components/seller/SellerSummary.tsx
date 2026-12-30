import type { ReactNode } from "react";

import type { components } from "@/lib/api/schema";
import { billStage, formatMonth, lastFreeDay, stillFree } from "@/lib/bills";
import { figureSize } from "@/lib/figure";
import { formatDate, formatDateTime, formatDay, formatPrice } from "@/lib/format";
import { fill, type Locale, type Messages } from "@/lib/i18n";
import { BOX, CHART, MONEY, PLUS, RECEIPT, TAG } from "@/lib/icons";
import { HEADING, TILE } from "@/lib/ui";

import { Countdown } from "../Countdown";
import { Icon } from "../Icon";
import { PageLink } from "../PageLink";

type Summary = components["schemas"]["SummaryOut"];

/** An amount inside a sentence, never broken off from its "ETB". */
const unbroken = (amount: string) => amount.replaceAll(" ", "\u00a0");

/** `waits`: something is to be done there; `late`: it should have been done. */
function Tile({ href, icon, label, value, waits = false, late = false, children }: { href: string; icon: string; label: string; value: string | number; waits?: boolean; late?: boolean; children: ReactNode }) {
  return (
    // The last of an odd number has a phone's whole line.
    <li className="odd:last:col-span-full @2xl:odd:last:col-auto">
      <PageLink href={href} className={`${TILE} h-full ${late ? "border-clay" : waits ? "border-highland" : "border-line"}`}>
        {/* The figures stand on one line across the tiles, however long a name is. */}
        <span className="flex min-h-9 items-center justify-between gap-2">
          <span className={`price ${figureSize(value)} ${late ? "text-clay" : waits ? "text-highland" : ""}`}>{value}</span>
          <Icon d={icon} className="h-5 w-5 text-highland" />
        </span>
        <span className="text-sm font-semibold group-hover:underline">{label}</span>
        <span className="text-sm text-slate">{children}</span>
      </PageLink>
    </li>
  );
}

/** A buyer's problem that waits for the shop's answer, above everything else
 * (PROVISIONAL P-124-7): how many there are, and the way to the first. */
export function ProblemsLine({ orders, base, t }: { orders: Summary["orders"] | undefined; base: string; t: Pick<Messages, "seller"> }) {
  const first = orders?.problem_first;
  if (!orders || !first) return null;
  return (
    <PageLink href={`${base}/orders/${first.seller_order_id}`} className="flex min-h-12 items-center rounded-card border border-clay bg-white px-4 py-2 font-bold text-clay hover:underline">
      {orders.problems > 1 ? fill(t.seller.problemsWait, { count: orders.problems, code: first.order_code }) : fill(t.seller.problemWaits, { code: first.order_code })}
    </PageLink>
  );
}

/** Questions of buyers that wait for an answer (D-172), and the way to them. */
export function QuestionsLine({ waiting, base, t }: { waiting: number | null | undefined; base: string; t: Pick<Messages, "questions"> }) {
  if (!waiting) return null;
  return (
    <PageLink href={`${base}/questions`} className="flex min-h-12 items-center rounded-card border border-highland bg-white px-4 py-2 font-bold text-highland hover:underline">
      {waiting > 1 ? fill(t.questions.waitCount, { count: waiting }) : t.questions.waitOne}
    </PageLink>
  );
}

/** The shop now (the founder, D-124): the orders that wait for an answer and
 * those to prepare, this month's sales, and MarkX's fees and bills, each the
 * way to its own screen. The API leaves out what this member's role may not
 * see, and works out every number. PROVISIONAL: what each one counts
 * (P-124-3 to P-124-5, D-124). */
export function SellerSummary({ summary, base, lang, t }: { summary: Summary; base: string; lang: Locale; t: Messages }) {
  const s = t.seller;
  const { orders, sales, fees } = summary;
  if (!orders && !sales && !fees) return null;
  // The unpaid bills together, by the day the first of them is due.
  const owed = fees ? billStage({ status: "sent", total_santim: fees.to_pay_santim, due_at: fees.due_at, claim: fees.said_paid && fees.said_paid === fees.bills_to_pay, more_time: fees.time_given_until ? [{ until: fees.time_given_until }] : [] }) : "nothing";
  return (
    <section aria-labelledby="shop-now" className="space-y-2">
      <h2 id="shop-now" className="sr-only">{s.summaryTitle}</h2>
      {/* Two beside each other where two fit, with large letters one below the other. */}
      <div className="@container">
        <ul className="grid gap-3 @min-[17rem]:grid-cols-2 @2xl:auto-cols-fr @2xl:grid-flow-col @2xl:grid-cols-none">
        {orders ? (
          <>
            <Tile href={`${base}/orders?tab=placed`} icon={RECEIPT} label={s.newOrders} value={orders.new} waits={orders.new > 0}>
              {orders.answer_first ? (
                <Countdown deadline={orders.answer_first.answer_by} byText={fill(orders.new > 1 ? s.newOrdersBy : s.answerBy, { time: formatDateTime(orders.answer_first.answer_by, lang) })} leftText={orders.new > 1 ? s.answerFirstLeft : s.answerLeft} lateText={s.answerLate} />
              ) : s.newOrdersNone}
            </Tile>
            <Tile href={`${base}/orders?tab=confirmed`} icon={BOX} label={s.toPrepare} value={orders.to_prepare} waits={orders.to_prepare > 0}>{s.toPrepareNote}</Tile>
          </>
        ) : null}
        {sales ? (
          <Tile href={`${base}/performance`} icon={CHART} label={s.salesMonth} value={formatPrice(sales.value_santim, lang)}>
            {fill(s.salesNote, { month: formatMonth(summary.month, lang), count: sales.completed })}
          </Tile>
        ) : null}
        {fees ? (
          <Tile href={`${base}/bills`} icon={MONEY} label={s.feesAndBills} value={formatPrice(fees.to_pay_santim, lang)} waits={fees.bills_to_pay > 0} late={owed === "overdue"}>
            {owed === "overdue" ? <span className="block font-semibold text-clay">{s.billStage_overdue}</span> : null}
            {fees.said_paid ? <span className="block font-semibold">{s.billStage_looking}</span> : null}
            {owed !== "nothing" && fees.due_at ? fill(fees.bills_to_pay > 1 ? s.toPayFirstBy : s.toPayBy, { count: fees.bills_to_pay, date: formatDay(fees.due_at, lang) }) : s.nothingToPay}
            <span className="block">
              {fees.founding_free_until && stillFree(fees.founding_free_until)
                ? fill(s.feesFreeUntil, { date: formatDate(lastFreeDay(fees.founding_free_until), lang) })
                : fill(s.feesMonth, { amount: unbroken(formatPrice(fees.month_santim, lang)) })}
            </span>
          </Tile>
        ) : null}
        </ul>
      </div>
    </section>
  );
}

/** What a shop does most, each one tap away: only what this role may do, and
 * only a shop that is `active` adds anything (the API refuses the others'). */
export function QuickActions({ can, active, base, t }: { can: (capability: string) => boolean; active: boolean; base: string; t: Messages }) {
  const s = t.seller;
  const actions = [
    active && can("manage_offers") ? { href: `${base}/listings/new`, icon: PLUS, label: s.quickListing } : null,
    active && can("manage_offers") ? { href: `${base}/offers/new`, icon: TAG, label: s.navAddOffer } : null,
    can("handle_orders") ? { href: `${base}/orders`, icon: RECEIPT, label: s.quickOrders } : null,
    can("see_statements") ? { href: `${base}/bills`, icon: MONEY, label: s.navBills } : null,
  ].filter((action) => action !== null);
  if (!actions.length) return null;
  return (
    <section aria-labelledby="quick" className="space-y-2">
      <h2 id="quick" className={HEADING}>{s.quickTitle}</h2>
      <div className="@container">
        <ul className="grid grid-cols-2 gap-x-1 gap-y-2 @min-[17rem]:grid-cols-4">
          {actions.map((action) => (
            <li key={action.href} className="min-w-0">
              <PageLink href={action.href} className="group flex min-h-20 flex-col items-center gap-1 rounded-card py-2 text-center hover:bg-mist">
                <span className="grid h-12 w-12 place-items-center rounded-full bg-highland text-white group-hover:bg-pine"><Icon d={action.icon} className="h-6 w-6" /></span>
                <span className="max-w-full text-sm font-semibold wrap-anywhere">{action.label}</span>
              </PageLink>
            </li>
          ))}
        </ul>
      </div>
    </section>
  );
}
