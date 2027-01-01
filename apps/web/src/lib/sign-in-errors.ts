import type { Messages } from "./i18n";

// What the pages for signing in and for a new account send along of the words for a refusal (D-205): only
// those that they can meet. All of them together are ten kilobytes more on a page that has no room left.

/** Every refusal with words of its own from the account's part of the API, the pages inside Telegram, the
 * rules and the checks on any request. `sign-in-errors.test.ts` reads the API's code and names one that is
 * missing here. Any other reads as `unknown`, as one without words does. */
export const SIGN_IN_ERRORS = [
  "account_blocked", "account_not_found", "account_password_required", "already_signed_in", "bot_check_failed", "current_password_paused",
  "current_password_required", "current_password_wrong", "customer_session_required", "email_address_paused", "email_already_added",
  "email_already_confirmed", "email_in_use", "email_invalid", "email_link_invalid", "email_password_invalid", "email_requests_paused",
  "email_sending_off", "email_unavailable_now", "file_not_for_the_chat", "google_sign_in_unavailable", "invitation_not_available",
  "markx_rules_changed", "name_required", "network_unavailable", "no_password_yet", "not_authenticated", "number_does_not_sign_in", "otp_slowed",
  "password_attempts_paused", "password_sign_in_paused", "password_sign_in_slowed", "password_too_easy", "password_too_long", "password_too_short",
  "permission_denied", "phone_invalid", "pictures_busy", "price_list_empty", "rate_limited", "recent_sign_in_required",
  "recovery_approval_by_someone_else", "recovery_check_required", "recovery_code_invalid", "recovery_details_wrong", "recovery_no_history",
  "recovery_not_waiting_for_approval", "recovery_request_not_found", "recovery_through_telegram", "registrations_paused", "rules_not_accepted",
  "seller_closed", "seller_not_found", "seller_session_required", "server_unavailable", "sign_in_busy", "sms_share_spent", "sms_sign_in_off",
  "staff_account_not_recoverable", "staff_credentials_invalid", "staff_locked", "staff_password_required", "staff_telegram_required",
  "storage_unavailable", "telegram_already_connected", "telegram_already_linked", "telegram_app_being_removed", "telegram_app_has_account",
  "telegram_app_open_again", "telegram_choice_not_waiting", "telegram_code_not_waiting", "telegram_code_six_digits", "telegram_connect_waiting",
  "telegram_data_expired", "telegram_data_used", "telegram_linking_unavailable", "telegram_may_not_write", "telegram_messages_off",
  "telegram_not_connected", "telegram_not_linked", "telegram_removal_waits", "telegram_sign_in_busy", "telegram_sign_in_unavailable",
  "telegram_unreachable", "too_many_addresses", "unknown", "validation_failed",
] as const;

/** Kept under the name that every form knows: a form asks for a word by its code, and has no other. */
export const signInErrors = (t: Pick<Messages, "apiErrors">): Messages["apiErrors"] =>
  Object.fromEntries(SIGN_IN_ERRORS.map((code) => [code, t.apiErrors[code]])) as unknown as Messages["apiErrors"];
