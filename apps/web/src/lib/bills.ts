import { typedSantim } from "./amounts";
import { addisDay } from "./format";
import type { Locale } from "./i18n";
import { isLost } from "./order-progress";

// MarkX's fee and the shops' monthly bills (D-116). Every amount, every rate
// and every bill comes from the API, which works them out and checks them
// again; this file only puts them into words and reads the staff forms.

export { amountToSantim, santimAsTyped } from "./amounts";

/** The API's limits on a new version of the fee (apps/api/markx/billing/service.py;
 * PROVISIONAL P-116-2). */
export const MAX_RATE_BPS = 2_000;
export const MAX_CAP_SANTIM = 100_000_000;

/** A rate in basis points as people read it: 300 is "3%", 250 is "2.5%". */
export function formatRate(bps: number): string {
  const percent = bps / 100;
  return `${new Intl.NumberFormat("en-US", { maximumFractionDigits: 2 }).format(percent)}%`;
}

const ISO_MONTH = /^(\d{4})-(\d{2})-01$/;

/** A bill's month, which the API sends as its first day ("2026-11-01"):
 * "November 2026"; in Amharic the same Gregorian month, "ኖቬምበር 2026".
 * Anything else is shown as it came. */
export function formatMonth(month: string, locale: Locale): string {
  const match = ISO_MONTH.exec(month);
  if (!match) return month;
  const [year, number] = [Number(match[1]), Number(match[2])];
  if (number < 1 || number > 12) return month;
  const noon = new Date(Date.UTC(year, number - 1, 15, 12));
  return new Intl.DateTimeFormat(locale === "am" ? "am-ET" : "en-GB", { timeZone: "UTC", month: "long", year: "numeric" }).format(noon);
}

/** "3" or "2.5" percent, as staff type it, in basis points; null when it is
 * not a percentage from 0 to 20 with at most two decimals. */
export function percentToBps(text: string): number | null {
  const clean = text.trim().replace(",", ".").replace(/%$/, "").trim();
  if (!/^\d{1,2}(\.\d{1,2})?$/.test(clean)) return null;
  const bps = Math.round(Number(clean) * 100);
  return bps <= MAX_RATE_BPS ? bps : null;
}

/** A maximum in whole birr, as staff type it, in santim: empty is no
 * maximum (undefined means the text is not a whole number of birr). */
export function birrToSantim(text: string): number | null | undefined {
  if (text.trim() === "") return null;
  const santim = typedSantim(text, { price: true });
  return santim && santim % 100 === 0 && santim <= MAX_CAP_SANTIM ? santim : undefined;
}

type BillState = { status: "draft" | "sent" | "paid"; total_santim: number; due_at?: string | null; claim?: unknown; more_time?: { until: string }[] };

/** Where a bill stands for the people reading it: a draft staff have not
 * sent, a bill waiting for payment, one that the shop says it has paid (D-175),
 * one past its due day, paid, or one with nothing to pay (its credit moves to
 * the next bill). Of the time that staff gave the last day is no day too late (D-189). */
export function billStage(bill: BillState, now: Date = new Date()): "draft" | "due" | "looking" | "overdue" | "paid" | "nothing" {
  if (bill.status === "draft") return "draft";
  if (bill.claim) return "looking";
  if (bill.status === "paid") return "paid";
  if (bill.total_santim <= 0) return "nothing";
  if (bill.more_time?.[0] && bill.more_time[0].until >= addisDay(now)) return "due";
  if (bill.due_at && addisDay(new Date(bill.due_at)) < addisDay(now)) return "overdue";
  return "due";
}

type FeeView = {
  status: string;
  estimated_fee_santim: number;
  fee_santim?: number | null;
  fee_rate_bps?: number;
  fee_status?: string;
  fee_free_until?: string | null;
  fee_after_free_santim?: number | null;
};

type FeeLineView =
  | { kind: "estimate" | "charged" | "reversed" | "none" | "free" | "open"; amount: number }
  | { kind: "founding"; amount: 0; freeUntil: string; after: number }
  | { kind: "foundingFree"; amount: 0; freeUntil: string };

/** What a shop keeps of an order after MarkX's fee (D-116). Null when nothing
 * comes, or nobody knows yet: a problem is open, the order came to nothing, or the shop gave the money back or took
 * the goods back after it was completed, which is why MarkX took its fee back. */
export function shopKeeps(order: FeeView & { total_santim: number; given_back_santim?: number }): number | null {
  const fee = feeLine(order);
  if (isLost(order.status) || fee.kind === "reversed" || order.status === "disputed") return null;
  // A part that was given back when a problem ended (D-176) is the buyer's again.
  return order.total_santim - (order.given_back_santim ?? 0) - (fee.kind === "estimate" || fee.kind === "charged" ? fee.amount : 0);
}

/** What a shop reads about MarkX's fee on one order (D-116): before it
 * accepts, the fee if the sale completes; then the fee charged, or why
 * there is none. A founding shop in its free months (D-117) sees 0, the
 * day they end and what a sale completed later pays; a sale completed in
 * them says it was free. Amounts are the API's own. */
export function feeLine(order: FeeView): FeeLineView {
  const status = order.fee_status ?? "estimate";
  if (status === "none") return { kind: "none", amount: 0 };
  if (status === "reversed") return { kind: "reversed", amount: order.fee_santim ?? 0 };
  if (status === "charged") {
    if (order.fee_free_until && !order.fee_santim) return { kind: "foundingFree", amount: 0, freeUntil: order.fee_free_until };
    return { kind: "charged", amount: order.fee_santim ?? 0 };
  }
  if (order.fee_free_until) return { kind: "founding", amount: 0, freeUntil: order.fee_free_until, after: order.fee_after_free_santim ?? 0 };
  if (!order.fee_rate_bps || order.estimated_fee_santim <= 0) return { kind: "free", amount: 0 };
  // How much the shop keeps is open while a problem is (D-176).
  if (order.status === "disputed") return { kind: "open", amount: 0 };
  return { kind: "estimate", amount: order.estimated_fee_santim };
}

/** The last day of a shop's free founding months (D-117), as "2027-03-09".
 * The API gives the moment they end, the first moment of the next day in
 * Addis Ababa; the shop reads the last day that is still free. */
export function lastFreeDay(freeUntil: string): string {
  return addisDay(new Date(new Date(freeUntil).getTime() - 1));
}

/** In which month the first bill with something to pay can come, as "2027-05-01" (D-206). Counted from the
 * first day that costs something, which may begin a month of its own: what is sold in a month is billed when
 * it has ended. */
export function firstPaidBill(freeUntil: string): string {
  const [year, month] = addisDay(new Date(freeUntil)).split("-").map(Number) as [number, number];
  return month === 12 ? `${year + 1}-01-01` : `${year}-${String(month + 1).padStart(2, "0")}-01`;
}

/** Whether a founding shop's free months still run (D-117). */
export function stillFree(freeUntil: string, now: Date = new Date()): boolean {
  return new Date(freeUntil).getTime() > now.getTime();
}

type BillFree = { total_santim: number; reversals_santim: number; credit_santim: number; free_sales?: number };

/** A bill with nothing to pay only because its sales were free in the
 * shop's founding months (D-117), not because of a credit. */
export function allFree(bill: BillFree): boolean {
  return bill.total_santim === 0 && (bill.free_sales ?? 0) > 0 && !bill.reversals_santim && !bill.credit_santim;
}
