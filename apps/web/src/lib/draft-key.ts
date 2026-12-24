/** Where the phone keeps what a shop typed for a new product (`listing-draft.ts`). In a
 * file of its own: every page with a sign-out button carries this much and no more. */
export const DRAFT_KEY = "markx_draft";

/** Somebody signs out: nothing they typed stays on the phone (D-147). */
export function forgetDrafts(): void {
  try {
    localStorage.removeItem(DRAFT_KEY);
  } catch {
    // no storage, so nothing was kept
  }
}
