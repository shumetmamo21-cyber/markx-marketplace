import type { ErrorTexts, Messages } from "./i18n";

/** Every refusal the form for a review can get (D-150); `review-words.test.ts` holds the
 * list to the API's own code. */
export const REVIEW_ERRORS = [
  "network_unavailable",
  "not_authenticated",
  "order_not_found",
  "own_store_review",
  "permission_denied",
  "pictures_busy",
  "product_not_found",
  "rate_limited",
  "review_answered",
  "review_exists",
  "review_hidden",
  "review_limit",
  "review_not_found",
  "review_not_open",
  "review_not_published",
  "review_window_closed",
  "seller_closed",
  "seller_not_found",
  "seller_session_required",
  "server_unavailable",
  "storage_unavailable",
  "unknown",
  "validation_failed",
] as const satisfies readonly (keyof Messages["apiErrors"])[];

export function reviewErrors(t: Pick<Messages, "apiErrors">): ErrorTexts["apiErrors"] {
  return Object.fromEntries(REVIEW_ERRORS.map((code) => [code, t.apiErrors[code]])) as ErrorTexts["apiErrors"];
}
