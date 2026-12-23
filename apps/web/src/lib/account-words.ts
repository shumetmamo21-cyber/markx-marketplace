import type { ErrorTexts, Messages } from "./i18n";

// What the forms of the account send along of MarkX's words: only their own.
// The plain account page has every one of these forms, and the words of every
// refusal of the site alone are 8 KB on each page that carries them (page
// weight, D-084, D-124).

/** Every refusal with words of its own that the account's forms can come back
 * with: from the account's routes and services (apps/api/markx/accounts), the
 * photo of a gate (images/gate_photos.py) and the checks on any request
 * (core). `account-words.test.ts` reads the API's code and names one that is
 * missing here. Any other reads as `unknown`, as one without words does. */
export const ACCOUNT_ERRORS = [
  "account_blocked",
  "account_not_found",
  "account_password_required",
  "already_signed_in",
  "bot_check_failed",
  "current_password_paused",
  "current_password_required",
  "current_password_wrong",
  "customer_session_required",
  "data_request_closed",
  "data_request_not_found",
  "data_request_unanswered",
  "data_requests_waiting",
  "email_address_paused",
  "email_already_added",
  "email_already_confirmed",
  "email_in_use",
  "email_invalid",
  "email_link_invalid",
  "email_password_invalid",
  "email_requests_paused",
  "email_sending_off",
  "email_unavailable_now",
  "gate_photo_not_available",
  "image_empty",
  "image_not_a_photo",
  "image_too_large",
  "invitation_not_available",
  "name_required",
  "network_unavailable",
  "no_password_yet",
  "not_authenticated",
  "number_does_not_sign_in",
  "order_not_found",
  "otp_slowed",
  "password_attempts_paused",
  "password_sign_in_paused",
  "password_sign_in_slowed",
  "password_too_easy",
  "password_too_long",
  "password_too_short",
  "permission_denied",
  "phone_invalid",
  "photo_file_missing",
  "pictures_busy",
  "rate_limited",
  "recent_sign_in_required",
  "recovery_approval_by_someone_else",
  "recovery_check_required",
  "recovery_code_invalid",
  "recovery_details_wrong",
  "recovery_no_history",
  "recovery_not_waiting_for_approval",
  "recovery_request_not_found",
  "recovery_through_telegram",
  "registrations_paused",
  "seller_closed",
  "seller_not_found",
  "seller_session_required",
  "server_unavailable",
  "sms_share_spent",
  "sms_sign_in_off",
  "staff_account_keeps_telegram",
  "staff_account_not_recoverable",
  "staff_credentials_invalid",
  "staff_locked",
  "staff_telegram_required",
  "storage_unavailable",
  "telegram_already_connected",
  "telegram_already_linked",
  "telegram_choice_not_waiting",
  "telegram_code_not_waiting",
  "telegram_code_six_digits",
  "telegram_connect_waiting",
  "telegram_data_expired",
  "telegram_data_used",
  "telegram_linking_unavailable",
  "telegram_none_to_remove",
  "telegram_not_linked",
  "telegram_recall_invalid",
  "telegram_removal_after_recovery",
  "telegram_removal_by_someone_else",
  "telegram_removal_needs_email",
  "telegram_removal_not_found",
  "telegram_removal_not_waiting",
  "telegram_removal_open",
  "telegram_removal_unchecked",
  "telegram_removal_waits",
  "telegram_sign_in_busy",
  "telegram_sign_in_unavailable",
  "too_many_addresses",
  "unknown",
  "validation_failed",
] as const satisfies readonly (keyof Messages["apiErrors"])[];

export type AccountErrors = Pick<Messages["apiErrors"], (typeof ACCOUNT_ERRORS)[number]>;

/** The same table for every form of one page, so that the page carries it once. */
export function accountErrors(t: Pick<Messages, "apiErrors">): AccountErrors {
  return Object.fromEntries(ACCOUNT_ERRORS.map((code) => [code, t.apiErrors[code]])) as AccountErrors;
}

const FORMS = [
  "name", "language", "languageAm", "languageEn", "save", "saved", "addressRemove", "markRead", "requestKind", "requestNote", "requestSend", "requestSent", "signOutEverywhere", "telegram", "gateTitle", "gateLead", "gateChoose", "gateUpload", "gateSaved", "gateRemove", "gateRemoved", "gateAlt", "recoveryCancel", "recoveryCancelled", "gateThere", "addressRemoved", "allRead",
] as const satisfies readonly (keyof Messages["account"])[];
export type AccountFormTexts = ErrorTexts & { account: Pick<Messages["account"], (typeof FORMS)[number]> };

export function accountWords(account: Messages["account"]): AccountFormTexts["account"] {
  return Object.fromEntries(FORMS.map((key) => [key, account[key]])) as AccountFormTexts["account"];
}

const ADDRESS = ["recipient", "phone", "area", "chooseArea", "landmark", "notes", "saveAddress", "addressSaved", "useSaved", "signIn"] as const satisfies readonly (keyof Messages["checkout"])[];
export type AddressTexts = ErrorTexts & { checkout: Pick<Messages["checkout"], (typeof ADDRESS)[number]> };

/** The words of the form for a new address. */
export function addressWords(c: Messages["checkout"]): AddressTexts["checkout"] {
  return Object.fromEntries(ADDRESS.map((word) => [word, c[word]])) as AddressTexts["checkout"];
}
