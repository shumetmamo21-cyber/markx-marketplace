// Whose page this is (D-202). Telegram's start-up data says whose Telegram signed it, not whose phone
// shows the page: put behind the address of a link and passed on, it would sign its reader in as
// somebody else. Telegram opens a page itself, and then no other site led there. Where one did, what
// stands behind the # is thrown away before anything reads it, and the page is an ordinary one.
//
// A page of Telegram's own site that shows this one inside it is another site too. There nothing is
// done with the data at all, and only the page that was meant is read from it (`/tg`).

/** Whether another site led here, as the browser itself says it; an old browser says nothing. */
export const ledByAnotherSite = (site: string | null): boolean => site === "cross-site" || site === "same-site";

function forget(w: Window) {
  if (w.parent === w && w.location.hash.indexOf("tgWebAppData") >= 0) w.history.replaceState(null, "", w.location.pathname + w.location.search);
}

/** Runs in the page before anything else. */
export const FORGET_START_UP = `(${forget.toString()})(window)`;
