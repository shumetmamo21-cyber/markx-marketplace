// The few lines that every page carries for a phone that keeps MarkX (D-203): they start its worker,
// hold back the browser's own question about the home screen until MarkX asks (`HomeScreen.tsx`), and
// fetch what is needed when the network goes. In a script of its own, so that a browser that is too old
// for it leaves the rest of the page alone. Sent as text: nothing from outside may be used.

declare global {
  interface Window {
    markxGone?: { why: string; again?: (why: string) => void };
    /** The browser's own question, whether MarkX may stand on the home screen. */
    markxHome?: Event & { prompt: () => Promise<unknown> };
  }
}

function start(w: Window, d: Document, mine: string, ended: boolean) {
  // Nobody is signed in here, or not any more: no code of an account stays. The server says so too:
  // a sign-in that was ended on another phone leaves its cookie here.
  if (w.caches && (ended || d.cookie.indexOf("csrf=") < 0)) void w.caches.delete(mine);
  const has = w.navigator.serviceWorker;
  if (!has) return;
  const fetchIt = (why: string) => {
    if (w.markxGone) return w.markxGone.again && w.markxGone.again(why);
    if (!has.controller) return;
    w.markxGone = { why };
    d.head.appendChild(d.createElement("script")).src = "/gone.js";
  };
  for (const name of ["offline", "markx-lost"]) w.addEventListener(name, () => fetchIt("lost"));
  w.addEventListener("beforeinstallprompt", (event) => {
    event.preventDefault();
    w.markxHome = event as Window["markxHome"];
  });
  if (has.controller) has.addEventListener("controllerchange", () => fetchIt("new"));
  w.addEventListener("load", () => {
    has.register("/sw.js", { updateViaCache: "none" }).then(
      (it) => d.addEventListener("visibilitychange", () => void (d.visibilityState === "visible" && it.update().catch(() => 0))),
      () => 0,
    );
  });
}

export const startPhone = (mine: string, ended: boolean) => `(${start.toString()})(window,document,${JSON.stringify(mine)},${ended})`;
