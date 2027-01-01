import type { ErrorTexts, Messages } from "./i18n";

// What the pages of the two teams send along of MarkX's words: only their own
// (page weight, D-084, D-124, D-127). The words of every refusal of the site
// and of every staff form are 18 KB on a page that carries them all.

/** Every refusal with words of its own that a shop's team page, MarkX's staff
 * page and the page of an invitation can come back with: from the invitations
 * (apps/api/markx/teams), the parts of the shop's and the staff's services
 * about their teams, the older links of D-121, and the checks on any request.
 * `team-words.test.ts` reads the API's code and names one that is missing
 * here. Any other reads as `unknown`, as one without words does. */
export const TEAM_ERRORS = [
  "account_password_required",
  "already_member",
  "already_staff",
  "current_password_paused",
  "current_password_wrong",
  "customer_session_required",
  "individual_has_no_team",
  "invitation_already_confirmed",
  "invitation_ended",
  "invitation_not_accepted",
  "invitation_not_available",
  "invitation_not_found",
  "invitation_not_yours",
  "invitation_over",
  "last_super_admin",
  "member_back_over",
  "member_needs_approved_shop",
  "member_not_found",
  "name_required",
  "network_unavailable",
  "no_password_yet",
  "not_authenticated",
  "own_account",
  "own_invitation",
  "owner_cannot_be_removed",
  "password_too_short",
  "permission_denied",
  "rate_limited",
  "recent_sign_in_required",
  "role_not_available",
  "seat_limit_reached",
  "seller_closed",
  "seller_not_found",
  "seller_session_required",
  "server_unavailable",
  "sign_in_busy",
  "staff_code_invalid",
  "staff_locked",
  "staff_not_found",
  "staff_password_required",
  "staff_password_wrong",
  "staff_setup_missing",
  "staff_sign_in_again",
  "staff_telegram_required",
  "unknown",
  "validation_failed",
] as const satisfies readonly (keyof Messages["apiErrors"])[];

export type TeamErrors = Pick<Messages["apiErrors"], (typeof TEAM_ERRORS)[number]>;

/** The same table for everything on one page, so that the page carries it once. */
export function teamErrors(t: Pick<Messages, "apiErrors">): TeamErrors {
  return Object.fromEntries(TEAM_ERRORS.map((code) => [code, t.apiErrors[code]])) as TeamErrors;
}

const STAFF = ["done", "changeRole", "staffRole", "switchOff", "switchOn", "switchReason"] as const satisfies readonly (keyof Messages["admin"])[];
export type StaffAccountTexts = ErrorTexts & { admin: Pick<Messages["admin"], (typeof STAFF)[number]> };

/** The words of the forms beside each member of staff. */
export function staffAccountWords(a: Messages["admin"]): StaffAccountTexts["admin"] {
  return Object.fromEntries(STAFF.map((word) => [word, a[word]])) as StaffAccountTexts["admin"];
}

const LIST = ["leave", "leaveAsk", "leaveNo", "leaveYes", "memberBack", "memberIsBack", "memberRemove", "memberRemoved", "memberYou"] as const satisfies readonly (keyof Messages["seller"])[];
export type TeamListTexts = ErrorTexts & Pick<Messages, "invitation"> & { seller: Pick<Messages["seller"], (typeof LIST)[number]>; labels: Pick<Messages["labels"], "sellerRole"> };

/** The words of the list of a shop's team. */
export function teamListWords(s: Messages["seller"]): TeamListTexts["seller"] {
  return Object.fromEntries(LIST.map((word) => [word, s[word]])) as TeamListTexts["seller"];
}
