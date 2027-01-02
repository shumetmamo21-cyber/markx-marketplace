import { fill, type Locale, type Messages } from "@/lib/i18n";
import { serverApi } from "@/lib/api/server";
import { formatPrice } from "@/lib/price";

import { Note } from "./Note";

/** The most that somebody new may order for at once (P-108-2), where the page needs it. */
export const atMostAtFirst = async (): Promise<number | null> => (await (await serverApi()).GET("/api/v1/help", {}))?.data?.guest_order_at_most_santim ?? null;

/** Whom that limit does not hold: an account for which the API says so (D-108). Nobody signed in is new. */
export const notNew = (me: { limited_as_new?: boolean } | null | undefined) => me?.limited_as_new === false;

/** What costs as much, or more, says so where it stands, and not only at "Place order" (D-212): the delivery
 * counts too. */
export function NewBuyers({ santim, most, lang, t }: { santim: number; most: number | null; lang: Locale; t: Pick<Messages, "cart"> }) {
  return most !== null && santim >= most ? <div data-above-new-buyers=""><Note><p>{fill(t.cart.newBuyers, { amount: formatPrice(most, lang) })}</p></Note></div> : null;
}
