import { accountHref } from "./account-parts";
import { formatDate } from "./format";
import { fill, type Locale, type Messages } from "./i18n";

type Notification = { template: string; params: Record<string, unknown> };

/** A notification in the reader's language: its template's words with the
 * order code filled in, and the page it leads to. A template the app has no
 * words for gets a generic line, never the code. */
export function describeNotification(t: Pick<Messages, "notifications">, lang: Locale, n: Notification): { text: string; href: string | null } {
  const words: Record<string, string> = t.notifications;
  const code = typeof n.params.order_code === "string" ? n.params.order_code : "";
  const text = fill(words[n.template.replace(/\./g, "_")] ?? t.notifications.unknown, { code, days: answerDays(n.params), count: typeof n.params.count === "number" ? n.params.count : 0, ...priceFigures(n.params, lang), ...askedWords(n.params), ...rulesDay(n.params, lang) });
  const p = n.params;
  if (typeof p.seller_id === "string" && typeof p.seller_order_id === "string") return { text, href: `/${lang}/seller/${p.seller_id}/orders/${p.seller_order_id}` };
  // MarkX's monthly fee bill (D-116) opens the bill itself.
  if (typeof p.seller_id === "string" && typeof p.bill_id === "string") return { text, href: `/${lang}/seller/${p.seller_id}/bills/${p.bill_id}` };
  if (typeof p.order_id === "string") return { text, href: `/${lang}/orders/${p.order_id}` };
  // Someone accepted an invitation (D-127): where whoever made it confirms them.
  if (n.template === "seller.invitation_accepted" && typeof p.seller_id === "string") return { text, href: `/${lang}/seller/${p.seller_id}/team` };
  if (n.template === "staff.invitation_accepted") return { text, href: `/${lang}/admin/staff` };
  if (n.template === "staff.invitation_confirmed") return { text, href: `/${lang}/admin` };
  // What came in for MarkX's staff, and what waits (D-146): behind their own sign-in.
  if (n.template === "staff.news" || n.template === "staff.waiting") return { text, href: `/${lang}/admin` };
  // What happens with the orders, for the super administrator (D-165).
  if (n.template === "staff.order" || n.template === "staff.orders_at_night") return { text, href: `/${lang}/admin/orders${code ? `?code=${code}` : ""}` };
  if (n.template === "seller.payment_details_changed" && typeof p.seller_id === "string") return { text, href: `/${lang}/seller/${p.seller_id}/buyers-pay` };
  // Prices nobody confirmed (D-139): where one press confirms them.
  if (n.template.startsWith("seller.prices_") && typeof p.seller_id === "string") return { text, href: `/${lang}/seller/${p.seller_id}/offers` };
  if (typeof p.seller_id === "string") return { text, href: `/${lang}/seller/${p.seller_id}` };
  // What somebody asked for (D-140): the product, when MarkX has it now.
  if (n.template === "request.added" && typeof p.product_slug === "string") return { text, href: `/${lang}/p/${p.product_slug}` };
  // MarkX's terms for buyers or its privacy notice (D-155): that very version, also before its day.
  if (n.template.startsWith("rules.")) return { text, href: `/${lang}/rules/${n.template === "rules.privacy" ? "privacy" : "buyers"}${typeof p.version === "number" ? `?version=${p.version}` : ""}` };
  if (n.template.startsWith("review.")) return { text, href: `/${lang}/reviews` };
  if (n.template === "account.data_request_answered") return { text, href: `${accountHref(lang, "help")}#privacy` };
  // About signing in: the part of the account where it is put right. "Sign out
  // on every device" is what the warning about a strange sign-in asks for.
  if (n.template.startsWith("auth.")) return { text, href: `${accountHref(lang, "security")}${n.template === "auth.new_sign_in" ? "#security" : ""}` };
  return { text, href: null };
}

/** For how many days staff may be answered who ended an order (D-135). A message written
 * before D-145 does not say: it was seven. */
const answerDays = (p: Record<string, unknown>) => (typeof p.days === "number" ? p.days : 7);

/** What a message about a shop's prices counts (D-139), and its day in words. */
function priceFigures(p: Record<string, unknown>, lang: Locale): Record<string, string | number> {
  const whole = (value: unknown) => (typeof value === "number" ? value : 0);
  return { hidden: whole(p.hidden), soon: whole(p.soon), limit: whole(p.limit_days), day: typeof p.first_day === "string" ? formatDate(p.first_day, lang) : "" };
}

/** The same words for the top of the Seller centre. */
export function pricesText(t: Pick<Messages, "notifications">, lang: Locale, prices: { hidden: number; soon: number; first_day: string | null; limit_days: number }): string {
  const template = prices.hidden ? (prices.soon ? "seller.prices_hidden_and_ending" : "seller.prices_hidden") : "seller.prices_ending";
  return describeNotification(t, lang, { template, params: { ...prices } }).text;
}

/** The person's own words, and the note staff wrote to them (D-140). */
function askedWords(p: Record<string, unknown>): Record<string, string> {
  return { words: typeof p.words === "string" ? p.words : "", note: typeof p.note === "string" && p.note ? ` ${p.note}` : "" };
}

/** A version of MarkX's rules and the day from which it holds (D-155). */
function rulesDay(p: Record<string, unknown>, lang: Locale): Record<string, string> {
  return typeof p.holds_from === "string" ? { day: formatDate(p.holds_from, lang), version: typeof p.version === "number" ? String(p.version) : "" } : {};
}
