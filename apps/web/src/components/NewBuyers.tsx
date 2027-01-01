import { fill, type Locale, type Messages } from "@/lib/i18n";
import { serverApi } from "@/lib/api/server";
import { formatPrice } from "@/lib/price";

import { Note } from "./Note";

/** The most that somebody new may order for at once (P-108-2), where the page needs it. */
export const atMostAtFirst = async (): Promise<number | null> => (await (await serverApi()).GET("/api/v1/help", {}))?.data?.guest_order_at_most_santim ?? null;

/** What costs more than that says so where it stands, and not only at "Place order" (D-212). */
export function NewBuyers({ santim, most, lang, t }: { santim: number; most: number | null; lang: Locale; t: Pick<Messages, "cart"> }) {
  return most !== null && santim > most ? <div data-above-new-buyers=""><Note><p>{fill(t.cart.newBuyers, { amount: formatPrice(most, lang) })}</p></Note></div> : null;
}
