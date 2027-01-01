import { accountHref } from "./account-parts";
import { formatRate } from "./bills";
import { formatDate, formatDateTime, formatPrice } from "./format";
import { fill, type Locale, type Messages } from "./i18n";
import { sayWhen } from "./shop-hours";

/** Whether a day (`2027-01-10`, or none) has begun in Addis Ababa: from then on the shop is back. */
const isOver = (day: string, now: Date) => day !== "" && new Date(`${day}T00:00:00+03:00`) <= now;

type Notification = { template: string; params: Record<string, unknown> };

/** A notification in the reader's language: its template's words with the
 * order code filled in, and the page it leads to. A template the app has no
 * words for gets a generic line, never the code. */
export function describeNotification(t: Pick<Messages, "notifications" | "opening"> & { labels?: Pick<Messages["labels"], "sellerRole" | "staffRole"> }, lang: Locale, n: Notification, now = new Date()): { text: string; href: string | null } {
  const words: Record<string, string> = t.notifications;
  const code = typeof n.params.order_code === "string" ? n.params.order_code : "";
  const opens = whenItOpens(n, lang, t) ?? ordersWaited(n, lang);
  const filled = fill(words[(opens?.template ?? stepOf(n)).replace(/\./g, "_")] ?? t.notifications.unknown, { code, when: opens?.when ?? "", days: answerDays(n.params), count: typeof n.params.count === "number" ? n.params.count : 0, ...priceFigures(n.params, lang), ...postsBrought(n.params), ...askedWords(n.params), ...rulesDay(n.params, lang), ...arrivalDay(n.params, lang), ...restDay(n.params, lang), ...suggested(n.params, lang), ...stepWords(t, n, lang) });
  // "A member made …", for an account that has neither a name nor a number to call it by (D-190).
  const said = filled.startsWith(t.notifications.somebody) ? filled.charAt(0).toUpperCase() + filled.slice(1) : filled;
  // One part of an order from several shops (D-181): without the shop it would be said of all of it.
  // A reminder to pick goods up, sent while the shop was closed (D-186); no longer once it has opened (D-192).
  const shut = typeof n.params.closed_until === "string" && new Date(n.params.closed_until) > now ? `${said} ${fill(t.notifications.closedUntil, { when: formatDateTime(n.params.closed_until, lang) })}` : said;
  // Or while it takes a break: what it has accepted goes on, so the buyer calls first (D-187).
  const away = typeof n.params.away_back_on !== "string" || isOver(n.params.away_back_on, now) ? shut : `${shut} ${n.params.away_back_on ? fill(t.notifications.shopAway, { day: formatDate(n.params.away_back_on, lang) }) : t.notifications.shopAwayNoDay}`;
  const kept = typeof n.params.last_day === "string" ? `${away} ${fill(t.notifications.keptUntil, { day: formatDate(n.params.last_day, lang) })}` : away;
  const part = typeof n.params.part_of_shop === "string" ? `${kept} ${fill(t.notifications.partOfShop, { shop: n.params.part_of_shop })}` : kept;
  // It came to nothing, and another shop has it: one message for both (D-200).
  const text = n.params.elsewhere ? `${part} ${t.notifications.elsewhere}` : part;
  const p = n.params;
  // What came while the shop was closed, and a day of rest for everybody (D-184).
  if (n.template === "seller.orders_waited" && typeof p.seller_id === "string") return { text, href: `/${lang}/seller/${p.seller_id}/orders` };
  if (n.template === "seller.rest_day" && typeof p.seller_id === "string") return { text, href: `/${lang}/seller/${p.seller_id}/hours` };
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
  // Away because orders passed, and back (D-171): the page with the press for each.
  if ((n.template === "seller.away_unanswered" || n.template === "seller.back_open") && typeof p.seller_id === "string") return { text, href: `/${lang}/seller/${p.seller_id}/hours` };
  // The shop's own posts have arrived (D-210).
  if (n.template === "seller.posts_brought" && typeof p.seller_id === "string") return { text, href: `/${lang}/seller/${p.seller_id}/posts` };
  // An important step of somebody else (D-190): the team, the fees or the setting it was about.
  // To the person themselves: nothing that is closed to them, and never the shop.
  if (n.template === "staff.you_role" || n.template === "staff.you_switched_on") return { text, href: `/${lang}/admin` };
  if (n.template === "seller.you_taken_off" || n.template === "staff.you_switched_off") return { text, href: null };
  if (n.template.startsWith("seller.team_") && typeof p.seller_id === "string") return { text, href: `/${lang}/seller/${p.seller_id}/team` };
  if (n.template.startsWith("staff.team_")) return { text, href: `/${lang}/admin/staff` };
  if (n.template === "staff.fee_rule") return { text, href: `/${lang}/admin/fees` };
  if (n.template === "staff.setting") return { text, href: `/${lang}/admin/settings${typeof p.key === "string" ? `#${p.key}` : ""}` };
  // A question to a shop, and what became of it (D-172).
  if (n.template === "question.asked_for_seller" && typeof p.seller_id === "string") return { text, href: `/${lang}/seller/${p.seller_id}/questions` };
  if (n.template.startsWith("question.")) return { text, href: typeof p.product_slug === "string" ? `/${lang}/p/${p.product_slug}#questions` : null };
  // What MarkX decided about a product that the shop suggested (D-195): where it says its price.
  if ((n.template === "seller.product_added" || n.template === "seller.product_merged") && typeof p.seller_id === "string" && typeof p.product_slug === "string") return { text, href: `/${lang}/seller/${p.seller_id}/offers/new?product=${p.product_slug}` };
  if (n.template === "seller.paper_refused" && typeof p.seller_id === "string") return { text, href: `/${lang}/seller/${p.seller_id}/documents` };
  if (n.template === "seller.product_declined") return { text, href: null };
  if (n.template === "review.hidden" || n.template === "review.shown_again") return { text, href: `/${lang}/reviews` };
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
  if (n.template === "auth.deletion_asked") return { text, href: `/${lang}/delete-account` };
  if (n.template.startsWith("auth.")) return { text, href: `${accountHref(lang, "security")}${n.template === "auth.new_sign_in" ? "#security" : ""}` };
  return { text, href: null };
}

/** An order that was sent while its shop was closed says so, and when it opens (D-171). */
function whenItOpens(n: Notification, lang: Locale, t: Pick<Messages, "opening">): { template: string; when: string } | null {
  if (n.template !== "order.placed" || typeof n.params.opens_at !== "string") return null;
  return { template: n.params.one_shop === false ? "order.placed_not_all_open" : "order.placed_closed", when: sayWhen(n.params.opens_at, lang, t.opening) };
}

/** How many orders came while the shop was closed, and until when they wait (D-184). */
function ordersWaited(n: Notification, lang: Locale): { template: string; when: string } | null {
  if (n.template !== "seller.orders_waited" || typeof n.params.until !== "string") return null;
  return { template: n.params.count === 1 ? "seller.orders_waited_one" : n.template, when: formatDateTime(n.params.until, lang) };
}

/** What is written in a setting is told only where it is a number or a switch (D-190). */
function stepOf(n: Notification): string {
  if (n.template === "staff.setting" && n.params.value === undefined) return "staff.setting_text";
  return n.template === "staff.fee_rule" && typeof n.params.cap_santim !== "number" ? "staff.fee_rule_no_cap" : n.template;
}

/** Who took an important step, whom it was about, and what (D-190). */
function stepWords(t: Parameters<typeof describeNotification>[0], { template, params: p }: Notification, lang: Locale): Record<string, string> {
  if (typeof p.at !== "string") return {};
  const w = t.notifications;
  const name = (value: unknown) => (typeof value === "string" && value ? value : w.somebody);
  const roles: Record<string, string> = (template.startsWith("seller.") ? t.labels?.sellerRole : t.labels?.staffRole) ?? {};
  const role = String(p.role ?? "");
  return {
    who: name(p.who),
    person: name(p.person),
    shop: typeof p.shop_name === "string" ? p.shop_name : "",
    role: roles[role] ?? role,
    // In its own words (D-200); a message of before has only its name.
    key: String(p[`words_${lang}`] ?? p.key ?? ""),
    value: typeof p.value === "boolean" ? (p.value ? w.on : w.off) : String(p.value ?? ""),
    ...(typeof p.rate_bps === "number" ? { rate: formatRate(p.rate_bps) } : {}),
    ...(typeof p.cap_santim === "number" ? { cap: formatPrice(p.cap_santim, lang) } : {}),
    ...(typeof p.valid_from === "string" ? { day: formatDate(p.valid_from, lang) } : {}),
  };
}

/** A day of rest for everybody, with the name that MarkX gave it (D-184). */
function restDay(p: Record<string, unknown>, lang: Locale): Record<string, string> {
  const name = p[`name_${lang}`];
  return typeof name === "string" && typeof p.day === "string" ? { day: formatDate(p.day, lang), name } : {};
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
export function pricesText(t: Pick<Messages, "notifications" | "opening">, lang: Locale, prices: { hidden: number; soon: number; first_day: string | null; limit_days: number }): string {
  const template = prices.hidden ? (prices.soon ? "seller.prices_hidden_and_ending" : "seller.prices_hidden") : "seller.prices_ending";
  return describeNotification(t, lang, { template, params: { ...prices } }).text;
}

/** The person's own words, and the note staff wrote to them (D-140). */
function askedWords(p: Record<string, unknown>): Record<string, string> {
  return { words: typeof p.words === "string" ? p.words : "", note: typeof p.note === "string" && p.note ? ` ${p.note}` : "" };
}

/** The product that a shop suggested, by its name in the reader's language (D-195). */
function suggested(p: Record<string, unknown>, lang: Locale): Record<string, string> {
  const name = p[`product_${lang}`] ?? p.product_en ?? p.product_am;
  return typeof name === "string" ? { product: name } : {};
}

/** The day on which goods from another town should arrive (D-180). */
function arrivalDay(p: Record<string, unknown>, lang: Locale): Record<string, string> {
  return typeof p.arrives_on === "string" ? { day: formatDate(p.arrives_on, lang) } : {};
}

/** A version of MarkX's rules and the day from which it holds (D-155). */
function rulesDay(p: Record<string, unknown>, lang: Locale): Record<string, string> {
  return typeof p.holds_from === "string" ? { day: formatDate(p.holds_from, lang), version: typeof p.version === "number" ? String(p.version) : "" } : {};
}

/** How many drafts came of a shop's own posts (D-210). */
function postsBrought(params: Record<string, unknown>): Record<string, number> {
  return Object.fromEntries(["drafts", "ready", "need"].map((name) => [name, typeof params[name] === "number" ? (params[name] as number) : 0]));
}
