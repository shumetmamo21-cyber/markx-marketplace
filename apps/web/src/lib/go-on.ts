/** PROVISIONAL (P-211-3). Longer than any page takes that still comes. */
export const NOT_COMING_MS = 20_000;

/** To another page, after a press that worked. A network can swallow the answer of a page without a word, and
 * nothing ends such a waiting: "Creating your account…" stood there for ever, although the account was there
 * (D-211). Then the browser opens the page by itself. */
export function goOn(router: { replace: (to: string) => void; refresh: () => void }, to: string): void {
  const from = location.href;
  router.replace(to);
  router.refresh();
  setTimeout(() => {
    if (location.href === from && new URL(to, from).href !== from) location.assign(to);
  }, NOT_COMING_MS);
}
