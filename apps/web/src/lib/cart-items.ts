import { things, type Unit } from "./units";

// Beside `cart-count.ts`, which every page has in its header: only what changes a cart counts it (D-215).

type Lines = { groups: readonly { items: readonly { quantity: number; unit: Unit }[] }[] };

/** Items, not lines: two of one phone and three of another are five; twelve kilos of one thing are one (D-215). */
export function itemsIn(cart: Lines): number {
  return things(cart.groups.flatMap((group) => group.items));
}
