// The number on the header's cart (D-123). The server draws it with the page;
// when the cart changes in the browser, whatever changed it says so here and
// every number on the page follows, and so do the browser's other tabs, which
// show the same cart, without asking the server again.

import { browserApi } from "./api/browser";

const CHANGED = "markx:cart";

type Lines = { groups: readonly { items: readonly { quantity: number }[] }[] };

/** Items, not lines: two of one phone and three of another are five. */
export function itemsIn(cart: Lines): number {
  return cart.groups.reduce((all, group) => group.items.reduce((sum, item) => sum + item.quantity, all), 0);
}

/** The number as it is drawn: a round badge has room for two digits. */
export function countLabel(items: number): string {
  return items > 99 ? "99+" : String(items);
}

// One for the whole page, made when it is first needed. What it sends does
// not come back to it.
let tabs: BroadcastChannel | undefined;
const otherTabs = () => (tabs ??= new BroadcastChannel(CHANGED));

export function tellOtherTabs(items: number): void {
  otherTabs().postMessage(items);
}

export function tellCartCount(items: number): void {
  window.dispatchEvent(new CustomEvent<number>(CHANGED, { detail: items }));
  tellOtherTabs(items);
}

/** Calls `follow` with every new number; the result stops it. */
export function followCartCount(follow: (items: number) => void): () => void {
  const here = (event: Event) => follow((event as CustomEvent<number>).detail);
  const elsewhere = (event: MessageEvent<number>) => follow(event.data);
  const others = otherTabs();
  window.addEventListener(CHANGED, here);
  others.addEventListener("message", elsewhere);
  return () => {
    window.removeEventListener(CHANGED, here);
    others.removeEventListener("message", elsewhere);
  };
}

/** Counts again on the server, after something there changed the cart: an
 * order placed, or an old order's items put back in. */
export async function recountCart(): Promise<void> {
  const { data } = await browserApi.GET("/api/v1/cart/count", {});
  if (data) tellCartCount(data.items);
}
