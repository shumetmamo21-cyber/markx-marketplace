import type { Locale, Messages } from "./i18n";
import { codeLabel } from "./labels";

/** The shop a person works in: the first of theirs that is not closed. An
 * application MarkX refused is a closed shop too (D-083); its owner may open
 * another (D-118), so it never stands in the way of that. */
export function openShop<T extends { status: string }>(shops: readonly T[]): T | undefined {
  return shops.find((shop) => shop.status !== "closed");
}

/** Why a screen of a shop does not work for someone with these shops, or null
 * when it does: their role does not allow it (blueprint C.3), or, for what
 * only a trading shop may do, the shop is not active. */
export function whyNot(shops: readonly { seller_id: string; status: string; capabilities: readonly string[] }[], sellerId: string, capability: string, trading: boolean): "permission_denied" | "seller_not_active" | null {
  const shop = shops.find((one) => one.seller_id === sellerId);
  if (!shop?.capabilities.includes(capability)) return "permission_denied";
  return trading && shop.status !== "active" ? "seller_not_active" : null;
}

/** Whether an application may still be changed and sent (blueprint D.3): one
 * not sent yet, or sent back for documents. The API refuses any other
 * (application_not_editable, application_locked). */
export function mayChangeApplication(reviewState: string): boolean {
  return reviewState === "draft" || reviewState === "needs_documents";
}

/** The papers that MarkX asks an applicant for, as the API has them (`REQUIRED_DOCUMENTS`); each
 * has a box on the page of the application (D-156). */
export const PAPERS = {
  business: ["owner_id", "business_licence", "tin_certificate", "shop_photo"],
  individual: ["owner_id"],
} as const;

/** The photo that counts of one paper: the one that staff accepted, else the last one. */
export function newestPaper<P extends { doc_type: string; review_status: string }>(papers: readonly P[], type: string): P | null {
  const mine = papers.filter((one) => one.doc_type === type);
  return mine.findLast((one) => one.review_status === "accepted") ?? mine.at(-1) ?? null;
}

/** What an application still lacks (the API's codes, `document:owner_id` and
 * the like), as one line of words; "" when it lacks nothing. A code without
 * words stands as it is: better odd than left out. */
export function stillMissing(t: { seller: Pick<Messages["seller"], "payoutTitle"> } & { labels: Pick<Messages["labels"], "docType"> }, lang: Locale, missing: readonly string[]): string {
  const DOCUMENT = "document:";
  const name = (item: string) =>
    item.startsWith(DOCUMENT) ? codeLabel(t, "docType", item.slice(DOCUMENT.length)) : item === "payout_account" ? t.seller.payoutTitle : item;
  return missing.map(name).join(lang === "am" ? "፣ " : ", ");
}
