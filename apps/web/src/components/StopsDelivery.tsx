import { Fragment } from "react";

import type { components } from "@/lib/api/schema";
import { around, fill, type Locale, type Messages } from "@/lib/i18n";

import { ShopWords } from "./ShopWords";

type Item = components["schemas"]["CartItemOut"];

/** What of a shop's part keeps the rest in the shop's town (D-181): one parcel goes one way, so the
 * product that is not sent there is named, in the cart and at the checkout. `collectIn`: everything
 * can be picked up in this town as well. */
export function StopsDelivery({ items, place, collectIn, lang, t }: { items: readonly Item[]; place: string; collectIn: string | null; lang: Locale; t: Pick<Messages["cart"], "stops" | "stopsCollect"> }) {
  const stay = items.filter((item) => item.stops_delivery);
  const [before, after] = around(fill(t.stops, { place, goods: "{goods}" }), "goods");
  return (
    <span data-stops-delivery="">
      {before}
      {stay.map((item, at) => <Fragment key={item.offer_id}>{at ? ", " : ""}<ShopWords page={lang}>{item.product_name}</ShopWords></Fragment>)}
      {after}
      {collectIn ? ` ${fill(t.stopsCollect, { town: collectIn })}` : ""}
    </span>
  );
}

export const isStopped = (items: readonly Item[]) => items.some((item) => item.stops_delivery);
