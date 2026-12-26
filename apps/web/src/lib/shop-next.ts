import { safeNext } from "./safe-next";

/** The proxy says with this header which page of a shop was asked for: a page's frame cannot see
 * its own address. */
export const SHOP_PLACE_HEADER = "x-markx-shop-place";

/** Where somebody of a shop goes after signing in: the page of that shop that a button in an
 * email or in Telegram led to, such as a new order (D-166); anything else is the Seller centre. */
export function shopNext(value: string | null | undefined, lang: string): string {
  const centre = `/${lang}/seller`;
  const next = safeNext(value, centre);
  return /^\/(?:am|en)\/seller\/[0-9a-f-]{36}(?:\/[A-Za-z0-9-]+)*(?:\?.*)?$/.test(next) ? next : centre;
}
