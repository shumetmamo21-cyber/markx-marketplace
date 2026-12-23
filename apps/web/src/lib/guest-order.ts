// A guest's order is found again only by its link (C-07, D-108), and the page
// showed that link once: whoever loaded it again, or whose phone had thrown
// the page away meanwhile, had lost their order. Now the tab keeps the key the
// order was placed with, and MarkX gives the link again for it (D-128).
//
// Safe on a phone others use too: the key alone opens nothing. MarkX wants
// this browser's own cookie with it, which no script can read, and answers
// only for `KEPT_MINUTES` after the order. No other tab sees the key; it ends
// with the tab, is in no address and no history, and goes at once when the
// guest takes the link away with the button beside it.

/** PROVISIONAL P-128-3, as the API has it (`GUEST_LINK_AGAIN`). */
export const KEPT_MINUTES = 30;

const KEY = "markx-guest-order";

/** Null where a browser has no storage or refuses it, as in some private
 * windows: the link is then shown once, as before. */
function tab<Answer>(ask: (storage: Storage) => Answer): Answer | null {
  try {
    return ask(window.sessionStorage);
  } catch {
    return null;
  }
}

/** Just before the order is sent: its answer may be lost with the connection. */
export function keepKey(key: string): void {
  tab((storage) => storage.setItem(KEY, key));
}

export function keptKey(): string | null {
  return tab((storage) => storage.getItem(KEY));
}

export function forgetKey(): void {
  tab((storage) => storage.removeItem(KEY));
}
