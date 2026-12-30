import type { Messages } from "./i18n";

/** Why a part of an order ended or moved (D-124), in words: what a shop or
 * a buyer wrote stands as they wrote it; what MarkX itself notes (nobody
 * answered in time, the kind of a problem, a decision) is a code, said in
 * the page's language. Null when nothing was noted. */
export function reasonText(t: Pick<Messages, "orders" | "problemType" | "decision">, reason: string | null | undefined): string | null {
  const noted = reason?.trim();
  if (!noted) return null;
  const words: Record<string, string> = {
    cancelled_by_buyer: t.orders.reason_cancelled_by_buyer,
    no_answer_in_time: t.orders.reason_no_answer_in_time,
    fulfilment_hold_expired: t.orders.reason_fulfilment_hold_expired,
    // The shop ended a digital order that was said to be paid (D-132).
    payment_not_received: t.orders.reason_payment_not_received,
    // In place of the code (D-183); and what staff decided (D-134).
    confirmed_by_phone: t.orders.reason_confirmed_by_phone,
    received_after_all: t.orders.reason_received_after_all,
    // MarkX staff ended one (D-135); their own words are in its messages.
    ended_by_staff: t.orders.reason_ended_by_staff,
    // What the rider chose at the door (D-161).
    rider_nobody_there: t.orders.reason_rider_nobody_there,
    rider_wrong_address: t.orders.reason_rider_wrong_address,
    rider_not_wanted: t.orders.reason_rider_not_wanted,
    rider_something_else: t.orders.reason_rider_something_else,
    ...t.problemType,
    ...t.decision,
  };
  return Object.hasOwn(words, noted) ? (words[noted] ?? noted) : noted;
}
