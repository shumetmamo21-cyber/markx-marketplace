import type { components } from "./api/schema";
import { formatPrice } from "./format";
import { fill, type Locale, type Messages } from "./i18n";

type Item = components["schemas"]["CartItemOut"];

function problemText(t: Pick<Messages, "cart" | "digital">, problem: string): string {
  if (problem === "buyer_note_required") return t.cart.problem_note;
  if (problem === "cart_mixes_digital") return t.digital.cartMixed;
  if (problem === "out_of_stock" || problem === "not_enough_stock") return t.cart.problem_out_of_stock;
  if (problem.endsWith("_not_available")) return t.cart.problem_unavailable;
  return t.cart.problemGeneric;
}

/** What an item in the cart needs an answer to before it can be ordered: a
 * price that has changed since it was put in, an item that is gone. In the
 * cart, and at checkout, which leads back there (D-124). */
export function itemNeeds(t: Pick<Messages, "cart" | "digital">, item: Pick<Item, "price_changed" | "price_seen_santim" | "price_santim" | "problem">, lang: Locale): string[] {
  return [
    item.price_changed ? fill(t.cart.priceChanged, { before: formatPrice(item.price_seen_santim, lang), after: formatPrice(item.price_santim, lang) }) : "",
    item.problem ? problemText(t, item.problem) : "",
  ].filter(Boolean);
}
