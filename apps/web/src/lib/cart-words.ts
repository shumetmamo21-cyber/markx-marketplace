import type { components } from "./api/schema";
import { formatPrice } from "./price";
import { fill, type Locale, type Messages } from "./i18n";
import type { CartAtCheckout } from "./order-words";

type Item = components["schemas"]["CartItemOut"];

/** What the cart and both checkouts say of an item: of the words about digital
 * items (D-115) only the one. */
export type CartWords = { cart: CartAtCheckout } & { digital: Pick<Messages["digital"], "cartMixed"> };

function problemText(t: CartWords, problem: string): string {
  if (problem === "buyer_note_required") return t.cart.problem_note;
  // The cart has the words; both checkouts, which have no room for them, lead back there (D-211).
  if (problem === "digital_not_here") return ("problem_not_here" in t.cart ? String(t.cart.problem_not_here) : "") || t.cart.problemGeneric;
  if (problem === "cart_mixes_digital") return t.digital.cartMixed;
  // Not one is left, and its page has the other sizes: said where there is room for it (D-212).
  if (problem === "out_of_stock" && "problem_none_left" in t.cart) return String(t.cart.problem_none_left);
  if (problem === "out_of_stock" || problem === "not_enough_stock") return t.cart.problem_out_of_stock;
  if (problem === "shop_takes_no_orders") return t.cart.problem_no_orders;
  if (problem.endsWith("_not_available")) return t.cart.problem_unavailable;
  if (problem === "choice_needed") return t.cart.problem_choice;
  return t.cart.problemGeneric;
}

/** What an item in the cart needs an answer to before it can be ordered: a
 * price that has changed since it was put in, an item that is gone. In the
 * cart, and at checkout, which leads back there (D-124). */
export function itemNeeds(t: CartWords, item: Pick<Item, "price_changed" | "price_seen_santim" | "price_santim" | "problem">, lang: Locale): string[] {
  return [
    item.price_changed ? fill(t.cart.priceChanged, { before: formatPrice(item.price_seen_santim, lang), after: formatPrice(item.price_santim, lang) }) : "",
    item.problem ? problemText(t, item.problem) : "",
  ].filter(Boolean);
}
