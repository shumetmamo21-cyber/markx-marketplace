// What a form says of where one product goes (D-180; `OfferDelivery`).
import type { Goes } from "@/components/seller/OfferDelivery";

type Fields = { get(name: string): FormDataEntryValue | null };

/** With `goes`, the shop's own ways are chosen as one; without it, the two ways of old each by itself.
 * What goes nowhere can always be picked up. */
export function goesOf(form: Fields): Goes {
  const on = (name: string) => form.get(name) === "on";
  const goes = form.get("goes");
  if (goes === null) return { delivers_by_seller_rider: on("rider"), delivers_by_partner_courier: on("courier"), offers_shop_collection: on("collection"), own_town_only: on("own_town_only") };
  return { delivers_by_seller_rider: goes !== "nowhere", delivers_by_partner_courier: false, offers_shop_collection: goes === "nowhere" || on("collection"), own_town_only: goes === "here" };
}

/** The same from a form that the phone kept, or from another product: undefined while it says
 * nothing, and the shop's usual way stands. */
export function goesKept(values: Readonly<Record<string, string | undefined>>): Goes | undefined {
  const names = ["goes", "rider", "courier", "collection", "own_town_only"];
  if (names.every((name) => values[name] === undefined)) return undefined;
  return goesOf({ get: (name) => (name === "goes" ? values.goes || null : (values[name] ?? null)) });
}
