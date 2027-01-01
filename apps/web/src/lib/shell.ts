// Which tab is the app (D-204). The app opens a page of the site with the word `app` in its address
// (`apps/android`), and `proxy.ts` takes it out again and says so once in a cookie. A phone's browser and
// the app have the same cookies, so the tab remembers it for itself, and whichever tab is looked at says
// each time which of the two it is: the server then shows nothing digital in the app.

const APP_KEY = "markx_app";

function which(w: Window, d: Document, key: string, name: string, more: string) {
  try {
    const said = () => (d.cookie.match(`(?:^|; )${name}=([^;]*)`) || [])[1] || "";
    if (said() === "new") w.sessionStorage.setItem(key, "1");
    const app = w.sessionStorage.getItem(key) ? "app" : "";
    const before = said();
    const say = () => {
      if (d.visibilityState !== "hidden" && said() !== app) d.cookie = `${name}=${app}; Path=/;${app ? "" : " Max-Age=0;"} SameSite=Lax${more}`;
    };
    say();
    d.addEventListener("visibilitychange", say);
    // The server made this page for the other one. Never twice, where a browser takes no cookie.
    if (before !== app && before !== "new" && said() === app) w.location.reload();
  } catch {
    // a browser that keeps nothing is no app
  }
}

export const whichShell = (secure: boolean) => `(${which.toString()})(window,document,"${APP_KEY}","${secure ? "__Host-" : "markx_"}shell","${secure ? "; Secure" : ""}")`;
