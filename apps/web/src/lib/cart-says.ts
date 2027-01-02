import type { Locale, Messages } from "./i18n";
import { fill } from "./i18n";
import { itemNeeds, type Seen } from "./cart-words";
import { howMany, type UnitWords } from "./units";

type T = { cart: Messages["cart"]; digital: Pick<Messages["digital"], "cartMixed">; units: UnitWords };

/** What only the cart has room to say (D-211, D-212, D-215): both checkouts lead back to it. */
function own(t: T, { problem, unit, available, most_per_order: most }: Seen): string {
  if (problem === "digital_not_here") return t.cart.problem_not_here;
  if (problem === "shop_takes_none_from_you") return t.cart.problem_refused;
  // Not one is left, and its page has the other sizes.
  if (problem === "out_of_stock") return t.cart.problem_none_left;
  // How many there are, where there are fewer than the buyer wants; and how many the shop gives.
  if (problem === "not_enough_stock" && available > 0) return fill(t.cart.problem_only, { count: howMany(available, unit, t.units) });
  if (problem === "most_per_order" && most !== null) return fill(t.cart.problem_most, { count: howMany(most, unit, t.units) });
  return "";
}

/** `itemNeeds`, in the cart itself. */
export const needsInTheCart = (t: T, item: Seen, lang: Locale): string[] => itemNeeds(t, item, lang, own(t, item));
