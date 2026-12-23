// What the "Sign in with Telegram" box shows (D-101). The API decides every
// state; this only chooses which part of the box is shown and whether to
// keep asking, so each state can be tested without a browser.
import type { components } from "./api/schema";

type Answer = components["schemas"]["TelegramWebSignInStateOut"];

/** What the box needs of the API's answer. */
export type TelegramSignInState = Pick<Answer, "state"> & Partial<Pick<Answer, "expires_at" | "reason" | "tries_left" | "choice">>;

export type SignInStatus = "start" | "waiting" | "code" | "choosing" | "signedIn" | "expired" | "refused";

export function signInStep(state: Pick<TelegramSignInState, "state">): { status: SignInStatus; poll: boolean } {
  switch (state.state) {
    case "waiting":
    case "waiting_for_phone":
      return { status: "waiting", poll: true };
    case "waiting_for_code":
      // F-25 (D-130): the bot shows a code, and it is typed here. Kept asked:
      // its time may end, or the person may have started again elsewhere.
      return { status: "code", poll: true };
    case "choosing":
      // F-35 (D-120): no MarkX account has this Telegram account; the person
      // chooses here or with the bot's buttons, so keep asking.
      return { status: "choosing", poll: true };
    case "signed_in":
      return { status: "signedIn", poll: false };
    case "expired":
      return { status: "expired", poll: false };
    case "refused":
      return { status: "refused", poll: false };
    default:
      return { status: "start", poll: false };
  }
}

const SIGN_IN_LINK = /^https:\/\/t\.me\/[A-Za-z0-9_]{5,32}\?start=si-[A-Za-z0-9_-]{43}$/;

/** Only a t.me link to the bot with a sign-in payload is ever shown. */
export function safeTelegramSignInLink(link: string | null | undefined): string | null {
  return link && SIGN_IN_LINK.test(link) ? link : null;
}
