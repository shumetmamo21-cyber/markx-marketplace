import type { Messages } from "./i18n";

// Signing in with Google (D-205).

/** What the page needs to know before it shows the button. Google refuses the small browsers inside
 * other apps ("disallowed_useragent"), so nothing is offered there that cannot work. Apple's and
 * Google's own browsers say "Safari/"; an app's own window on an iPhone leaves that word out, and on
 * Android it says "; wv". Some apps write their names besides. */
export function googleWorksIn(agent: string): boolean {
  if (/FBAN|FBAV|FB_IAB|Instagram|BytedanceWebview|musical_ly|TikTok|Telegram|Snapchat|Twitter|LinkedInApp|Viber|MicroMessenger|imo|Line\/|; wv\)/i.test(agent)) return false;
  if (/iPhone|iPad|iPod/.test(agent)) return /Safari\//.test(agent);
  return true;
}

/** Google's page in this same tab, and nothing else: an address from the server's answer is looked at
 * before the browser goes there. `here`: a laptop's own site may go to a played Google beside it. */
export function safeGoogleAddress(address: string, here = window.location.hostname): string | null {
  try {
    const to = new URL(address);
    if (to.origin === "https://accounts.google.com") return to.href;
    return ["localhost", "127.0.0.1"].includes(here) && to.hostname === "127.0.0.1" ? to.href : null;
  } catch {
    return null;
  }
}

export type GoogleWords = Messages["google"];

/** The two words of the button, for a page that shows nothing else of it. */
export const googleWords = (t: Pick<Messages, "google">) => ({ continue: t.google.continue, starting: t.google.starting });

/** Why it did not work, in words. */
export function whyNot(words: GoogleWords, why: string | null | undefined): string {
  return (why && (words as Record<string, string>)[`why_${why}`]) || words.why_expired;
}
