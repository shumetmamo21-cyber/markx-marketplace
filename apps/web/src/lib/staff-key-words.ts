import type { ErrorTexts, Messages } from "./i18n";

/** Every refusal that the pages for staff's own keys can get (D-151);
 * `staff-keys.test.ts` holds the list to the API's own code. */
export const STAFF_KEY_ERRORS = [
  "authenticator_link_ended",
  "authenticator_setup_ended",
  "network_unavailable",
  "not_authenticated",
  "own_account",
  "password_too_short",
  "permission_denied",
  "rate_limited",
  "seller_closed",
  "seller_not_found",
  "seller_session_required",
  "server_unavailable",
  "sign_in_busy",
  "staff_code_invalid",
  "staff_credentials_invalid",
  "staff_locked",
  "staff_not_found",
  "staff_password_required",
  "staff_password_same",
  "staff_password_wrong",
  "staff_setup_missing",
  "staff_speak_first",
  "staff_switched_off",
  "staff_telegram_required",
  "unknown",
  "validation_failed",
] as const satisfies readonly (keyof Messages["apiErrors"])[];

/** Their refusals and nothing else; a wrong password or code in words of its own, because no
 * phone number is asked for here. */
export function staffKeyErrors(t: Pick<Messages, "apiErrors" | "staffKeys">): ErrorTexts["apiErrors"] {
  const own = Object.fromEntries(STAFF_KEY_ERRORS.map((code) => [code, t.apiErrors[code]])) as ErrorTexts["apiErrors"];
  return { ...own, staff_credentials_invalid: t.staffKeys.wrong };
}

// Only a link of this very site is ever shown.
const LINK = /^(https?:\/\/[^/?#]+)\/(am|en)\/admin\/new-authenticator#[0-9a-f]{64}$/;

export function safeAuthenticatorLink(link: string | null | undefined, origin: string): string | null {
  return link && LINK.exec(link)?.[1] === origin ? link : null;
}

/** Only the key of an authenticator app is ever opened. */
export function safeKeyAddress(uri: string): string | null {
  return /^otpauth:\/\/totp\/[^?#]+\?[^#]+$/.test(uri) ? uri : null;
}

const LOST = ["lost", "whatLost", "lostAuthenticator", "lostPassword", "lostBoth", "spoken", "goOn", "wasLost", "lostAsk", "lostAskName", "lostYes", "lostNo", "linkFor", "linkLead", "linkUntil", "copyLink", "copied", "copyLinkFailed"] as const satisfies readonly (keyof Messages["staffKeys"])[];
export type LostTexts = ErrorTexts & { staffKeys: Pick<Messages["staffKeys"], (typeof LOST)[number]> };

/** What stands beside each member of staff. */
export function lostWords(t: Pick<Messages, "apiErrors" | "staffKeys">): LostTexts {
  return { apiErrors: staffKeyErrors(t), staffKeys: Object.fromEntries(LOST.map((word) => [word, t.staffKeys[word]])) as LostTexts["staffKeys"] };
}
