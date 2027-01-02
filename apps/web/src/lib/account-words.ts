import type { ErrorTexts, Messages } from "./i18n";
import type { FinderWords } from "./place-words";

// What the forms of the account send along of MarkX's words: only their own.
// The plain account page has every one of these forms, and the words of every
// refusal of the site alone are 8 KB on each page that carries them (page
// weight, D-084, D-124).

/** Every refusal with words of its own that the account's forms can come back
 * with: from the account's routes and services (apps/api/markx/accounts), the
 * photo of a gate (images/gate_photos.py) and the checks on any request
 * (core), without what only the staff area and the pages for signing in ask. `account-words.test.ts` reads the API's code and names one that is
 * missing here. Any other reads as `unknown`, as one without words does. */
export const ACCOUNT_ERRORS = [
  "account_blocked",
  "account_not_found",
  "account_password_required",
  "bot_check_failed",
  "current_password_paused",
  "current_password_required",
  "current_password_wrong",
  "customer_session_required",
  "data_requests_waiting",
  "email_address_paused",
  "email_already_added",
  "email_already_confirmed",
  "email_in_use",
  "email_invalid",
  "email_link_invalid",
  "email_requests_paused",
  "email_sending_off",
  "email_unavailable_now",
  "gate_photo_not_available",
  "image_empty",
  "image_not_a_photo",
  "image_too_large",
  "image_too_many_pixels",
  "name_required",
  "network_unavailable",
  "no_password_yet",
  "not_authenticated",
  "order_not_found",
  "password_too_easy",
  "password_too_long",
  "password_too_short",
  "permission_denied",
  "phone_invalid",
  "place_name_required",
  "photo_file_missing",
  "pictures_busy",
  "rate_limited",
  "recent_sign_in_required",
  "seller_closed",
  "seller_not_found",
  "seller_session_required",
  "server_unavailable",
  "sign_in_busy",
  "staff_account_keeps_telegram",
  "storage_unavailable",
  "telegram_already_connected",
  "telegram_already_linked",
  "telegram_code_not_waiting",
  "telegram_code_six_digits",
  "telegram_connect_waiting",
  "telegram_data_expired",
  "telegram_data_used",
  "telegram_linking_unavailable",
  "telegram_none_to_remove",
  "telegram_removal_after_recovery",
  "telegram_removal_needs_email",
  "telegram_removal_not_found",
  "telegram_removal_not_waiting",
  "telegram_removal_open",
  "telegram_removal_waits",
  "too_many_addresses",
  "unknown",
  "validation_failed",
] as const satisfies readonly (keyof Messages["apiErrors"])[];

export type AccountErrors = Pick<Messages["apiErrors"], (typeof ACCOUNT_ERRORS)[number]>;

/** Only the form that takes a Telegram account off for good can come back with these. Not
 * `telegram_removal_waits`: connecting another one meets it. */
const OF_TAKING_OFF = /^telegram_(?:none_to_remove|removal_(?!waits))/;

/** The same table for every form of one page, so that the page carries it once. `takesOff`: whether the
 * form that takes a Telegram account off is on it. */
export function accountErrors(t: Pick<Messages, "apiErrors">, takesOff = true): AccountErrors {
  return Object.fromEntries(ACCOUNT_ERRORS.filter((code) => takesOff || !OF_TAKING_OFF.test(code)).map((code) => [code, t.apiErrors[code]])) as AccountErrors;
}

const FORMS = [
  "name", "language", "languageAm", "languageEn", "save", "saved", "addressRemove", "markRead", "requestKind", "requestNote", "requestSend", "requestSent", "signOutEverywhere", "telegram", "gateTitle", "gateLead", "gateChoose", "gateUpload", "gateSaved", "gateRemove", "gateRemoved", "gateAlt", "recoveryCancel", "recoveryCancelled", "gateThere", "addressRemoved", "allRead", "placeThere", "placeAway", "placeGone",
] as const satisfies readonly (keyof Messages["account"])[];
export type AccountFormTexts = ErrorTexts & { account: Pick<Messages["account"], (typeof FORMS)[number]> };

export function accountWords(account: Messages["account"]): AccountFormTexts["account"] {
  return Object.fromEntries(FORMS.map((key) => [key, account[key]])) as AccountFormTexts["account"];
}

const ADDRESS = ["recipient", "phone", "phone2", "phone2Hint", "area", "landmark", "notes", "saveAddress", "addressSaved", "useSaved", "signIn"] as const satisfies readonly (keyof Messages["checkout"])[];
export type AddressTexts = ErrorTexts & Pick<Messages, "place"> & { town: FinderWords; checkout: Pick<Messages["checkout"], (typeof ADDRESS)[number]> };

/** The words of the form for a new address. */
export function addressWords(c: Messages["checkout"]): AddressTexts["checkout"] {
  return Object.fromEntries(ADDRESS.map((word) => [word, c[word]])) as AddressTexts["checkout"];
}
