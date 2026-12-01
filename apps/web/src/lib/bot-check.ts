import { botCheckOff } from "../../deploy/check-env.mjs";

// The public Turnstile site key the sign-in and guest checkout pages give
// their widget, read when the page is served (D-085). Undefined means no
// widget: no key is set (a laptop, CI), or the "are you a person" check is
// switched off on purpose (MARKX_BOT_CHECK_PROVIDER=off, D-111, the
// founder's PROVISIONAL launch decision P-111-1), when the API lets every
// request through and a widget would only slow people down.
export function turnstileSiteKey(env: Record<string, string | undefined> = process.env): string | undefined {
  if (botCheckOff(env)) return undefined;
  return env.MARKX_TURNSTILE_SITE_KEY || undefined;
}
