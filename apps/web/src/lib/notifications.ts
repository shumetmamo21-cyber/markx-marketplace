import { accountHref } from "./account-parts";
import { fill, type Locale, type Messages } from "./i18n";

type Notification = { template: string; params: Record<string, unknown> };

/** A notification in the reader's language: its template's words with the
 * order code filled in, and the page it leads to. A template the app has no
 * words for gets a generic line, never the code. */
export function describeNotification(t: Pick<Messages, "notifications">, lang: Locale, n: Notification): { text: string; href: string | null } {
  const words: Record<string, string> = t.notifications;
  const code = typeof n.params.order_code === "string" ? n.params.order_code : "";
  const text = fill(words[n.template.replace(/\./g, "_")] ?? t.notifications.unknown, { code });
  const p = n.params;
  if (typeof p.seller_id === "string" && typeof p.seller_order_id === "string") return { text, href: `/${lang}/seller/${p.seller_id}/orders/${p.seller_order_id}` };
  // MarkX's monthly fee bill (D-116) opens the bill itself.
  if (typeof p.seller_id === "string" && typeof p.bill_id === "string") return { text, href: `/${lang}/seller/${p.seller_id}/bills/${p.bill_id}` };
  if (typeof p.order_id === "string") return { text, href: `/${lang}/orders/${p.order_id}` };
  // Someone accepted an invitation (D-127): where whoever made it confirms them.
  if (n.template === "seller.invitation_accepted" && typeof p.seller_id === "string") return { text, href: `/${lang}/seller/${p.seller_id}/team` };
  if (n.template === "staff.invitation_accepted") return { text, href: `/${lang}/admin/staff` };
  if (n.template === "staff.invitation_confirmed") return { text, href: `/${lang}/admin` };
  if (n.template === "seller.payment_details_changed" && typeof p.seller_id === "string") return { text, href: `/${lang}/seller/${p.seller_id}/buyers-pay` };
  if (typeof p.seller_id === "string") return { text, href: `/${lang}/seller/${p.seller_id}` };
  if (n.template.startsWith("review.")) return { text, href: `/${lang}/reviews` };
  if (n.template === "account.data_request_answered") return { text, href: `${accountHref(lang, "help")}#privacy` };
  // About signing in: the part of the account where it is put right. "Sign out
  // on every device" is what the warning about a strange sign-in asks for.
  if (n.template.startsWith("auth.")) return { text, href: `${accountHref(lang, "security")}${n.template === "auth.new_sign_in" ? "#security" : ""}` };
  return { text, href: null };
}
