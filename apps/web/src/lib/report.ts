import type { Messages } from "./i18n";

/** Every error with words of its own that a report can come back with: the
 * report route and its service (apps/api/markx/reports/router.py and
 * service.py) and the checks on any request (core/http.py). A dropped
 * connection or a server failure has the shared words of `ProblemNotice`;
 * any other code reads as `unknown`, as one without words always did. */
export const REPORT_ERRORS = [
  "already_reported",
  "customer_session_required",
  "rate_limited",
  "report_target_not_found",
  "validation_failed",
  "unknown",
] as const;

type ReportErrors = Pick<Messages["apiErrors"], (typeof REPORT_ERRORS)[number]>;

const picked = new WeakMap<Messages["apiErrors"], ReportErrors>();

/** What the API can refuse of hiding a shop or a person (D-216). */
export const HIDE_ERRORS = ["hidden_full", "own_store_hidden", "own_words_hidden", "words_not_found", "hidden_not_found", "customer_session_required", "rate_limited", "validation_failed", "unknown"] as const;
const HIDE_WORDS = ["shop", "shopLead", "shopYes", "person", "personDone", "toList", "back"] as const;
export type HideTexts = { hidden: Pick<Messages["hidden"], (typeof HIDE_WORDS)[number]>; apiErrors: Pick<Messages["apiErrors"], (typeof HIDE_ERRORS)[number]> };

const hides = new WeakMap<Messages["hidden"], HideTexts>();
/** One table for every button of a page, so that a page carries it once. */
export function hideTexts(t: Pick<Messages, "hidden" | "apiErrors">): HideTexts {
  let texts = hides.get(t.hidden);
  if (!texts) {
    texts = {
      hidden: Object.fromEntries(HIDE_WORDS.map((word) => [word, t.hidden[word]])) as HideTexts["hidden"],
      apiErrors: Object.fromEntries(HIDE_ERRORS.map((code) => [code, t.apiErrors[code]])) as HideTexts["apiErrors"],
    };
    hides.set(t.hidden, texts);
  }
  return texts;
}

/** The words a report form needs, and only those. A product page has a form
 * for the product and one for each offer and each review: given the whole
 * error table, every visit carried every error text of the site, about 6 KB
 * (page weight, D-084). Every form gets the same table, so a page carries it
 * once. A shop's own listing (D-114) is reported as a listing. */
export function reportTexts(t: Messages, ownListing = false) {
  let apiErrors = picked.get(t.apiErrors);
  if (!apiErrors) {
    apiErrors = Object.fromEntries(REPORT_ERRORS.map((code) => [code, t.apiErrors[code]])) as ReportErrors;
    picked.set(t.apiErrors, apiErrors);
  }
  const report = ownListing ? { ...t.report, product: t.report.offer } : t.report;
  return { report, apiErrors, reasons: t.labels.reportReason };
}
