import type { Messages } from "./i18n";

/** The words of an "Add to cart" button. `refused`: why the API did not take
 * the item, by its code, where "refresh and try again" would not help. */
export type AddToCartLabels = {
  add: string;
  adding: string;
  added: string;
  /** When the cart holds more than was just chosen: that many, `{count}`. */
  inCart: string;
  failed: string;
  refused: Partial<Record<string, string>>;
  cart: string;
};

export function addToCartLabels(t: Messages, add: string = t.product.addToCart): AddToCartLabels {
  return {
    add,
    adding: t.product.adding,
    added: t.product.added,
    inCart: t.product.inCart,
    failed: t.product.addFailed,
    refused: { cart_mixes_digital: t.apiErrors.cart_mixes_digital, cart_full: t.product.cartFull, shop_takes_no_orders: t.apiErrors.shop_takes_no_orders },
    cart: t.nav.cart,
  };
}
