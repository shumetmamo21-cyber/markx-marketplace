// Which tab is the app (D-204). The app opens a page of the site with the word `app` in its address
// (`apps/android`), and `proxy.ts` answers with the few lines of `appBegins`. A phone's browser and the app have the same cookies, so the tab remembers it for itself, and whichever
// tab is looked at says each time which of the two it is: the server then shows nothing digital in the app.

const APP_KEY = "markx_app";

/** What the app gets when it asks for a page with the word `app` in its address: a few lines that mark this
 * tab, and go on to the page itself. So the tab knows it also where that page leads on to another one, such
 * as the one for signing in; and where nothing comes, nothing stays behind for the browser beside it. */
export const appBegins = (secure: boolean) => `<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width"><title>…</title><script>(${mark.toString()})(window,document,"${APP_KEY}","${secure ? "__Host-" : "markx_"}shell=app; Path=/; SameSite=Lax${secure ? "; Secure" : ""}")</script>`;

function mark(w: Window, d: Document, key: string, cookie: string) {
  try {
    w.sessionStorage.setItem(key, "1");
    d.cookie = cookie;
  } catch {
    // a browser that keeps nothing is no app
  }
  const to = new URL(w.location.href);
  to.searchParams.delete("app");
  w.location.replace(to.href);
}

function which(w: Window, d: Document, key: string, name: string, more: string) {
  // Short, because every page carries it. A browser that keeps nothing is no app.
  try {
    const said = () => d.cookie.includes(`${name}=app`);
    // "1": the app; and behind it a sign for each time that a page was asked for again.
    const kept = w.sessionStorage.getItem(key) ?? "0";
    const app = kept[0] === "1";
    const before = said();
    const say = () => {
      if (!d.hidden && said() !== app) d.cookie = `${name}=${app ? "app" : "; Max-Age=0"}; Path=/; SameSite=Lax${more}`;
    };
    say();
    d.addEventListener("visibilitychange", say);
    // The server made this page for the other one. Never twice, where a browser takes no cookie.
    if (before !== app && said() === app) return w.location.reload();
    // Nor is the word always with the request that follows it: a browser writes its cookies a moment later. So the
    // page says for whom it was made (`data-app`). Three times at most, in a row.
    d.addEventListener("DOMContentLoaded", () => {
      const made = d.getElementById("main")?.dataset.app;
      const wrong = made !== undefined && !!made !== app && said() === app && kept.length < 4;
      if (wrong || kept.length > 1) w.sessionStorage.setItem(key, wrong ? `${kept}.` : kept.charAt(0));
      if (wrong) w.location.reload();
    });
  } catch {}
}

export const whichShell = (secure: boolean) => `(${which.toString()})(window,document,"${APP_KEY}","${secure ? "__Host-" : "markx_"}shell","${secure ? "; Secure" : ""}")`;
