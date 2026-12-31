// The web server's start-up check for staging and production (D-091).
//
// `node deploy/start.mjs` (the production image's command) runs this before
// it starts the server; a refused setting stops the container with a message
// that names the setting and never its value. On a laptop and in CI
// (MARKX_ENV unset, "local" or "test") nothing is required.
//
// The API has its own, stricter check (apps/api/markx/core/config.py); this
// one covers what only the web server reads.

import { howManyProcesses } from "./processes.mjs";

const REAL = new Set(["staging", "production"]);
const KNOWN = new Set(["", "local", "test", "staging", "production"]);

function origin(value) {
  try {
    const url = new URL(value);
    if (url.pathname !== "/" || url.search || url.hash || url.username || url.password) return null;
    if (!value.startsWith(`${url.protocol}//`) || value.endsWith("/")) return null;
    return url;
  } catch {
    return null;
  }
}

// Cloudflare's published Turnstile test keys look like "1x0000…AA"; a real
// site key starts "0x" (the API refuses the test keys the same way, D-085).
function isTurnstileTestKey(key) {
  return /^[123]x000000/.test(key);
}

/**
 * D-111: the "are you a person" check is switched off on purpose
 * (MARKX_BOT_CHECK_PROVIDER=off, the one setting in compose.env that the API
 * reads too; the founder's launch decision, PROVISIONAL P-111-1). Pages then
 * show no Turnstile widget, and no site key is needed.
 */
export function botCheckOff(env) {
  return (env.MARKX_BOT_CHECK_PROVIDER ?? "").trim() === "off";
}

// What the web server says at every start while the check is off on a real
// server, in English and in Amharic (the API says the same).
export const BOT_CHECK_OFF_WARNING = [
  "THE 'ARE YOU A PERSON' CHECK (TURNSTILE) IS OFF on this server (MARKX_BOT_CHECK_PROVIDER=off, " +
    "the founder's launch decision, PROVISIONAL P-111-1): pages show no check; only the API's rate " +
    "limits stop a robot. Switch it on with the site's own Turnstile widget as soon as possible.",
  "ማስጠንቀቂያ፦ «ሰው ነዎት?» የሚለው ማረጋገጫ (Turnstile) በዚህ ሰርቨር ላይ ጠፍቷል (MARKX_BOT_CHECK_PROVIDER=off፣ " +
    "የመሥራቹ የማስጀመሪያ ውሳኔ፣ ጊዜያዊ P-111-1)፦ ገጾቹ ምንም ማረጋገጫ አያሳዩም፤ ሮቦትን የሚያቆመው የሰርቨሩ የጥያቄ ገደብ ብቻ ነው። " +
    "በተቻለ ፍጥነት በጣቢያው የራሱ የTurnstile ማረጋገጫ ያብሩት።",
];

/** What the web server must say at start-up, in words; never a value. */
export function webEnvironmentWarnings(env) {
  const stage = (env.MARKX_ENV ?? "").trim();
  if (!REAL.has(stage)) return [];
  return botCheckOff(env) ? BOT_CHECK_OFF_WARNING : [];
}

/** Every problem with the web server's environment, in words. */
export function webEnvironmentProblems(env) {
  const stage = (env.MARKX_ENV ?? "").trim();
  if (!KNOWN.has(stage)) return [`MARKX_ENV must be local, test, staging or production, not "${stage}"`];
  if (!REAL.has(stage)) return [];

  const problems = [];
  try {
    howManyProcesses(env);
  } catch (error) {
    problems.push(error.message);
  }
  if (env.NODE_ENV !== "production") problems.push("NODE_ENV must be production");

  const api = origin(env.MARKX_API_ORIGIN ?? "");
  if (!api || !["http:", "https:"].includes(api.protocol)) {
    problems.push("MARKX_API_ORIGIN must be the API's internal origin, such as http://api:8000");
  }

  const site = origin(env.MARKX_PUBLIC_ORIGIN ?? "");
  if (!site || site.protocol !== "https:") {
    problems.push("MARKX_PUBLIC_ORIGIN must be the site's https:// origin, the same value the API has");
  }

  const media = origin(env.MARKX_MEDIA_ORIGIN ?? "");
  if (!media || media.protocol !== "https:") {
    problems.push("MARKX_MEDIA_ORIGIN must be the picture CDN's https:// origin");
  } else if (site && media.hostname === site.hostname) {
    problems.push("MARKX_MEDIA_ORIGIN must be on its own domain, not the site's");
  }

  // While the bot check is on, its widget needs the site's own real key. Off
  // (D-111), no widget is shown, so no key is needed or used.
  if (!botCheckOff(env)) {
    const siteKey = (env.MARKX_TURNSTILE_SITE_KEY ?? "").trim();
    if (!siteKey) problems.push("MARKX_TURNSTILE_SITE_KEY must be set (the public site key of the site's own widget)");
    else if (isTurnstileTestKey(siteKey)) problems.push("MARKX_TURNSTILE_SITE_KEY must be a real site key, not a Cloudflare test key");
  }

  if (env.MARKX_HSTS_MAX_AGE) problems.push("MARKX_HSTS_MAX_AGE is not used at run time; the reverse proxy sends HSTS (D-091)");
  return problems;
}
