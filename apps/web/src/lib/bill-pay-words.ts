import type { ErrorTexts, Messages } from "./i18n";

/** The refusals that "I have paid" can come back with (D-175): of the bill, of the payment, and what
 * any request can meet. Any other reads as `unknown`. */
const REFUSALS = [
  "bill_claims_used_up",
  "bill_not_found",
  "bill_nothing_to_pay",
  "bill_payment_amount",
  "bill_payment_day",
  "bill_said_changed",
  "network_unavailable",
  "not_authenticated",
  "payment_reference_invalid",
  "permission_denied",
  "rate_limited",
  "seller_closed",
  "seller_session_required",
  "server_unavailable",
  "unknown",
  "validation_failed",
] as const satisfies readonly (keyof Messages["apiErrors"])[];

/** What the form sends to the browser of MarkX's words: only its own. */
export function sayPaidWords(t: Messages): Pick<Messages, "billPay"> & ErrorTexts {
  return { billPay: t.billPay, apiErrors: Object.fromEntries(REFUSALS.map((code) => [code, t.apiErrors[code]])) as ErrorTexts["apiErrors"] };
}
