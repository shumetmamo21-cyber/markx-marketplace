// The cookies that the website itself reads or writes, each bound to exactly this one
// address (F-33, D-197): over HTTPS their names begin with `__Host-`, which a browser takes from
// the address itself alone and gives to no other. A laptop has no HTTPS, and there they have
// their plain names. The API has the same names: `apps/api/markx/core/cookies.py`.
export type CookieBase = "session" | "csrf" | "cart" | "lang" | "place" | "in_tg" | "shell" | "hides";

export const cookieName = (cookie: CookieBase, secure: boolean) => (secure ? `__Host-${cookie}` : `markx_${cookie}`);

/** On the server: whether people reach this site over HTTPS. */
export const isSecure = (env: Record<string, string | undefined> = process.env) => (env.MARKX_PUBLIC_ORIGIN ?? "").startsWith("https://");

/** In a browser: whether this page came over HTTPS. */
export const isHttps = () => typeof location !== "undefined" && location.protocol === "https:";

/** In a browser: the value of a cookie that scripts may read. */
export function readCookie(cookie: CookieBase): string | undefined {
  const name = cookieName(cookie, isHttps());
  return document.cookie.split("; ").find((part) => part.startsWith(`${name}=`))?.slice(name.length + 1);
}

/** The line that sets one; no age (0) forgets it, and null keeps it until the browser is closed. */
export function cookieLine(cookie: CookieBase, value: string, maxAge: number | null, secure: boolean): string {
  return `${cookieName(cookie, secure)}=${value}; Path=/;${maxAge === null ? "" : ` Max-Age=${maxAge};`} SameSite=Lax${secure ? "; Secure" : ""}`;
}

const A_YEAR = 365 * 24 * 60 * 60;

/** In a browser: the language in which this visitor reads from now on. */
export function rememberLanguage(lang: string): void {
  document.cookie = cookieLine("lang", lang, A_YEAR, isHttps());
}
