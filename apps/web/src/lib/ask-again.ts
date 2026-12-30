import { STEP_KEY } from "./api/browser";
import type { Messages } from "./i18n";

// The words of an important step that asks once more who does it (D-190), and what was typed for it
// while its owner signs in again and comes back.

/** What the API asks for: nothing within ten minutes of the sign-in or of the last answer, else the
 * password, or a new sign-in where the account has none. */
export type Proof = "none" | "password" | "sign_in";

export type AskWords = { lead: string; password: string; forgot: string; signInLead: string; signInAgain: string; go: string };

type Why = "team" | "close" | "staff" | "all";

/** Why it is asked, in one sentence, and what then holds. The staff password for MarkX's staff. */
export function askWords(t: Pick<Messages, "askAgain">, why: Why): AskWords {
  const a = t.askAgain;
  const staff = why === "staff" || why === "all";
  return { lead: `${a[why]} ${a.holds}`, password: staff ? a.staffPassword : a.password, forgot: staff ? a.staffForgot : a.forgot, signInLead: `${a[why]} ${a.signInLead}`, signInAgain: a.signInAgain, go: a.go };
}

/** PROVISIONAL (P-190-5): signing in again takes a minute or two; the step then waits no longer
 * than a sign-in counts as recent, and a little more. */
export const KEPT_MS = 15 * 60_000;

type Values = Record<string, string>;
type Kept = { who: string; step: string; at: number; values: Values };

/** Before somebody signs in again: what they typed, in this tab alone, for them and for this step.
 * Never a password. */
export function keepStep(who: string, step: string, values: Values, now = Date.now()): void {
  try {
    sessionStorage.setItem(STEP_KEY, JSON.stringify({ who, step, at: now, values } satisfies Kept));
  } catch {
    // a phone that keeps nothing: the step begins anew
  }
}

/** Once, for the same person who comes back to the same step; for anybody else it is gone. */
export function takeStep(who: string, step: string, now = Date.now()): Values | null {
  try {
    const kept = JSON.parse(sessionStorage.getItem(STEP_KEY) ?? "null") as Kept | null;
    // Another step of the same page finds its own.
    if (!kept || (kept.who === who && kept.step !== step)) return null;
    sessionStorage.removeItem(STEP_KEY);
    return kept.who === who && now >= kept.at && now - kept.at < KEPT_MS ? kept.values : null;
  } catch {
    return null;
  }
}
