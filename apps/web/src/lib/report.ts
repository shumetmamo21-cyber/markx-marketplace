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
