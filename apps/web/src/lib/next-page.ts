// What an action has led to, for the page it goes on to (D-124): an order that
// was just placed, an offer just added, or a sign-out on every device. That
// page says so once. Kept in the browser's memory only: a reload, or the same
// address opened later, says nothing.
let done: { what: string; name: string } | null = null;

/** `name`: of what it was done to, for the page's words. */
export function tellNextPage(what: string | null, name = ""): void {
  done = what === null ? null : { what, name };
}

/** The name that came with it, or null when it was not just done. */
export function justDone(what: string): string | null {
  return done?.what === what ? done.name : null;
}
