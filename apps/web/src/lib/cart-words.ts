import type { components } from "./api/schema";
import { formatPrice } from "./price";
import { fill, type Locale, type Messages } from "./i18n";
import type { CartAtCheckout } from "./order-words";
import { priced, type UnitWords } from "./units";

type Item = components["schemas"]["CartItemOut"];
export type Seen = Pick<Item, "price_changed" | "price_seen_santim" | "price_santim" | "problem" | "unit" | "unit_seen" | "available" | "most_per_order">;

/** What the cart and both checkouts say of an item: of the words about digital
 * items (D-115) only the one. */
export type CartWords = { cart: CartAtCheckout } & { digital: Pick<Messages["digital"], "cartMixed">; units: UnitWords };

/** At a checkout, which leads back to the cart: the cart says more of it (`cart-says.ts`). */
function problemText(t: CartWords, problem: string): string {
  if (problem === "buyer_note_required") return t.cart.problem_note;
  if (problem === "cart_mixes_digital") return t.digital.cartMixed;
  if (problem === "out_of_stock" || problem === "not_enough_stock") return t.cart.problem_out_of_stock;
  if (problem === "shop_takes_no_orders") return t.cart.problem_no_orders;
  if (problem.endsWith("_not_available")) return t.cart.problem_unavailable;
  if (problem === "choice_needed") return t.cart.problem_choice;
  return t.cart.problemGeneric;
}

/** What an item in the cart needs an answer to before it can be ordered: a
 * price that has changed since it was put in, an item that is gone. In the
 * cart, and at checkout, which leads back there (D-124). `own`: the cart's own
 * words for what is wrong. */
export function itemNeeds(t: CartWords, item: Seen, lang: Locale, own = ""): string[] {
  return [
    item.price_changed ? fill(t.cart.priceChanged, { before: priced(formatPrice(item.price_seen_santim, lang), item.unit_seen, t.units), after: priced(formatPrice(item.price_santim, lang), item.unit, t.units) }) : "",
    own || (item.problem ? problemText(t, item.problem) : ""),
  ].filter(Boolean);
}
