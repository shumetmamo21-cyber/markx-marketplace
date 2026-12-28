import { addisDay } from "./format";
import type { Locale } from "./i18n";
import { isLost } from "./order-progress";

// MarkX's fee and the shops' monthly bills (D-116). Every amount, every rate
// and every bill comes from the API, which works them out and checks them
// again; this file only puts them into words and reads the staff forms.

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
 * maximum (undefined means the text is not a whole number of birr). A comma
 * stands before three digits, or it is no whole number: "100,50". */
export function birrToSantim(text: string): number | null | undefined {
  const clean = text.trim().replace(/[\s]|,(?=\d{3}(?:\D|$))/g, "");
  if (clean === "") return null;
  if (!/^\d{1,7}$/.test(clean)) return undefined;
  const santim = Number(clean) * 100;
  return santim > 0 && santim <= MAX_CAP_SANTIM ? santim : undefined;
}

/** An amount of money as people type it, "555", "1,234.5" or "555.50" birr, in santim. Null when it
 * is no amount above zero, or has parts of a santim. */
export function amountToSantim(text: string): number | null {
  const clean = text.trim().replace(/[\s]|,(?=\d{3}(?:\D|$))/g, "").replace(",", ".");
  const match = /^(\d{1,8})(?:\.(\d{1,2}))?$/.exec(clean);
  if (!match) return null;
  const santim = Number(match[1]) * 100 + Number((match[2] ?? "").padEnd(2, "0"));
  return santim > 0 ? santim : null;
}

/** Santim as a form shows them to be corrected: "555" or "555.50". */
export function santimAsTyped(santim: number): string {
  return santim % 100 ? (santim / 100).toFixed(2) : String(santim / 100);
}

type BillState = { status: "draft" | "sent" | "paid"; total_santim: number; due_at?: string | null; claim?: unknown };

/** Where a bill stands for the people reading it: a draft staff have not
 * sent, a bill waiting for payment, one that the shop says it has paid (D-175),
 * one past its due day, paid, or one with nothing to pay (its credit moves to
 * the next bill). */
export function billStage(bill: BillState, now: Date = new Date()): "draft" | "due" | "looking" | "overdue" | "paid" | "nothing" {
  if (bill.status === "draft") return "draft";
  if (bill.claim) return "looking";
  if (bill.status === "paid") return "paid";
  if (bill.total_santim <= 0) return "nothing";
  if (bill.due_at && new Date(bill.due_at).getTime() <= now.getTime()) return "overdue";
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
