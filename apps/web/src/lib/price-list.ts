import type { components } from "./api/schema";
import { fill, type Messages } from "./i18n";

// The price list for a shop's own channel (S-10, D-188): where the shop puts right what the API
// says is in the way. What stands in the list, and every reason, is the API's.

type LeftOut = Pick<components["schemas"]["PriceListLeftOutOut"], "reason" | "is_own_listing" | "product_id" | "offers_before">;
type Texts = Pick<Messages, "seller" | "hours" | "menu" | "digitalPay">;
/** `needs`: what this member's role has to allow, or the page would only refuse them. */
export type Way = { href: string; label: string; needs: string | null };

/** The way to put right why one product is left out; null when nothing is to be done. */
export function wayBack(one: LeftOut, lang: string, sellerId: string, t: Texts): Way | null {
  const base = `/${lang}/seller/${sellerId}`;
  const s = t.seller;
  switch (one.reason) {
    case "sold_out":
    case "paused":
    case "old_price":
      // The list of offers begins with this one.
      return { href: `${base}/offers?before=${one.offers_before}`, label: s.priceListOpenOffer, needs: "manage_offers" };
    case "nowhere_to_pay":
      // Only the owner writes it; everybody else reads who does.
      return { href: `${base}/buyers-pay`, label: t.digitalPay.navLabel, needs: "change_payout_account" };
    case "no_file":
    case "no_photo":
      return { href: `${base}/listings/${one.product_id}`, label: s.priceListOpenOwn, needs: "manage_offers" };
    case "not_in_catalogue":
      return { href: `${base}/listings/new`, label: s.priceListSellOwn, needs: "manage_offers" };
    case "no_photo_markx":
    case "taken_down":
      return { href: `/${lang}/help`, label: t.menu.help, needs: null };
    default:
      return null;
  }
}

/** The way to put right why nobody can order from the shop at all. */
export function wayToOpen(reason: string | null, lang: string, sellerId: string, t: Texts): Way {
  const base = `/${lang}/seller/${sellerId}`;
  const s = t.seller;
  switch (reason) {
    case "bill":
      return { href: `${base}/bills`, label: s.navBills, needs: "see_statements" };
    case "away":
    case "closed":
      return { href: `${base}/hours`, label: t.hours.menu, needs: "edit_store" };
    case "suspended":
      return { href: `/${lang}/help`, label: t.menu.help, needs: null };
    case "nothing":
    case "digital":
    case "empty":
      return { href: `${base}/offers`, label: s.navOffers, needs: "manage_offers" };
    case "group":
      return { href: `${base}/price-list`, label: s.priceListAll, needs: null };
    default:
      return { href: base, label: s.navHome, needs: null };
  }
}

/** What the shop reads about the products that did not fit: a list of one category is only spoken of
 * where it holds more of them. Null when all fit. */
export function moreWords(list: { more: number; never: number }, t: Pick<Messages, "seller">): string | null {
  const s = t.seller;
  if (!list.more) return null;
  if (list.never === 0) return list.more === 1 ? s.priceListMoreOne : fill(s.priceListMore, { more: list.more });
  if (list.never < list.more) return fill(s.priceListMoreSome, { more: list.more });
  return list.more === 1 ? s.priceListMoreNoneOne : fill(s.priceListMoreNone, { more: list.more });
}

/** Shares the words by themselves, so that the shop's link stays at their end: Telegram's own
 * share address (`t.me/share/url`) puts a link before the words, and takes no text as long as this.
 * "shared", or "closed" by the person; "no" where a browser has nothing for sharing. */
export async function shareWords(text: string, share: ((data: { text: string }) => Promise<void>) | undefined): Promise<"shared" | "closed" | "no"> {
  if (!share) return "no";
  try {
    await share({ text });
    return "shared";
  } catch (error) {
    return error instanceof Error && error.name === "AbortError" ? "closed" : "no";
  }
}

const ERRORS = ["price_list_empty", "telegram_may_not_write", "telegram_messages_off", "telegram_not_connected", "telegram_unreachable", "network_unavailable", "rate_limited", "unknown"];

/** The words for a list that could not be sent into the chat (D-202). */
export const listErrors = (t: Pick<Messages, "apiErrors">) => Object.fromEntries(Object.entries(t.apiErrors).filter(([code]) => ERRORS.includes(code))) as Pick<Messages["apiErrors"], "unknown">;
