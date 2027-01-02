// Email and password, for everyone (D-119): the words the email forms show.
// The API decides everything (who may sign in, how many tries, how long a
// pause lasts, how long a password must be); these only put its answers in
// the person's language.

import { errorCode } from "@/lib/api/browser";
import { detailsOf } from "@/lib/api/details";
import { apiErrorText, type ErrorTexts, fill, type Messages } from "@/lib/i18n";

type Person = { phone: string | null; email?: string | null; name?: string | null };

/** How the page names the person signed in: their phone number, or, for an
 * account made with an email address and no number yet, that address. */
export function shownAs(me: Person): string {
  return me.phone ?? me.email ?? me.name ?? "";
}

// The API's pauses (D-119, P-119-2 to P-119-7); each says how long is left.
const PAUSES = new Set(["password_sign_in_paused", "password_attempts_paused", "registrations_paused"]);

/** `pausedHelp`: where a password was asked for, what else opens the account (D-192). The same words
 * for everybody, so that they tell nobody whether there is an account, and what it is connected to. */
type Texts = ErrorTexts & { email: Pick<Messages["email"], "tooShort" | "pausedFor" | "botCheck"> & { pausedHelp?: string } };

/** The words an email form shows for the API's answer: the shortest password
 * allowed, and for a pause the minutes left, when the API says them. */
export function emailProblem(t: Texts, error: unknown): string {
  const code = errorCode(error);
  const details = detailsOf(error);
  if (code === "password_too_short" && isWhole(details.min_length, 1, 1000)) return fill(t.email.tooShort, { min: details.min_length });
  if (PAUSES.has(code) && isWhole(details.retry_after_seconds, 1, 86_400)) {
    return fill(t.email.pausedHelp ?? t.email.pausedFor, { minutes: Math.ceil(details.retry_after_seconds / 60) });
  }
  return apiErrorText(t, code);
}

function isWhole(value: unknown, low: number, high: number): value is number {
  return typeof value === "number" && Number.isInteger(value) && value >= low && value <= high;
}

/** The hint under a new password: "At least {min} characters", the API's
 * own setting (P-119-1). None when the API could not be asked. */
export function hintFor(e: Pick<Messages["email"], "passwordHint">, minLength: number): string | undefined {
  return minLength > 0 ? fill(e.passwordHint, { min: minLength }) : undefined;
}

// The words each email form shows, and no more: a page sends a form only
// what it shows, so the sign-in page stays within its weight (D-084) and no
// page carries the texts of the others.
const SIGN_IN = ["email", "password", "continue", "continuing", "forgot", "tooShort", "pausedFor", "pausedHelp", "botCheck"] as const;
const REGISTER = [
  "name", "email", "password", "passwordHint", "create", "creating", "notConfirmedNote", "notConfirmedNoteNoTelegram", "confirmNote",
  "tooShort", "pausedFor", "botCheck",
] as const;
// Links by email (D-122).
const FORGOT = ["email", "askLink", "askingLink", "linkAsked", "linkAskedNothing", "botCheckForgot", "tooShort", "pausedFor", "botCheck"] as const;
const RESET = [
  "resetFor", "resetLead", "resetNoLink", "resetDone", "askingLink", "askNewLink", "newPassword", "passwordHint", "setPassword", "settingPassword",
  "tooShort", "pausedFor", "botCheck",
] as const;
const CONFIRM = [
  "confirmLead", "confirm", "confirming", "confirmDone", "confirmDoneLead", "confirmSignIn", "confirmNoAddress", "confirmNoLink", "signInInstead", "toAccount", "askingLink", "askNewLink",
  "tooShort", "pausedFor", "botCheck",
] as const;
// The settings of the account page (D-119, D-122): for an account without an address, and for one that has it.
// The page is nearly full, and nobody needs both.
const ADD_EMAIL = ["email", "password", "passwordHint", "add", "added", "tooShort", "pausedFor", "botCheck"] as const;
const SETTINGS = [
  "password", "passwordHint", "sendConfirm", "confirmSent", "change", "changed", "changeTitle", "currentPassword", "changeWithTelegram",
  "newEmail", "correctLead", "correct", "correctSent",
  "newPassword", "changeForgot", "changeForgotNoTelegram", "changeForgotEmail", "forgot",
  "tooShort", "pausedFor", "botCheck",
] as const;
const RECOVER = ["email", "code", "codeHint", "newPassword", "passwordHint", "setPassword", "settingPassword", "tooShort", "pausedFor", "botCheck"] as const;

type EmailWords = Messages["email"];
export type SignInWords = Pick<EmailWords, (typeof SIGN_IN)[number]>;
export type RegisterWords = Pick<EmailWords, (typeof REGISTER)[number]>;
export type RecoverWords = Pick<EmailWords, (typeof RECOVER)[number]>;
export type ForgotWords = Pick<EmailWords, (typeof FORGOT)[number]>;
export type ResetWords = Pick<EmailWords, (typeof RESET)[number]>;
export type ConfirmWords = Pick<EmailWords, (typeof CONFIRM)[number]>;
export type AddEmailWords = Pick<EmailWords, (typeof ADD_EMAIL)[number]>;
export type SettingsWords = Pick<EmailWords, (typeof SETTINGS)[number]>;

function pick<K extends keyof EmailWords>(e: EmailWords, keys: readonly K[]): Pick<EmailWords, K> {
  return Object.fromEntries(keys.map((key) => [key, e[key]])) as Pick<EmailWords, K>;
}

export const signInWords = (e: EmailWords): SignInWords => pick(e, SIGN_IN);
export const registerWords = (e: EmailWords): RegisterWords => pick(e, REGISTER);
export const recoverWords = (e: EmailWords): RecoverWords => pick(e, RECOVER);
export const forgotWords = (e: EmailWords): ForgotWords => pick(e, FORGOT);
export const resetWords = (e: EmailWords): ResetWords => pick(e, RESET);
export const confirmWords = (e: EmailWords): ConfirmWords => pick(e, CONFIRM);
export const addEmailWords = (e: EmailWords): AddEmailWords => pick(e, ADD_EMAIL);
export const settingsWords = (e: EmailWords): SettingsWords => pick(e, SETTINGS);

/** A recovery code as typed or read out on the phone: digits only, at most
 * the 16 of a code (P-119-18). The API accepts spaces and dashes too; this
 * keeps the field tidy. */
export function recoveryCodeDigits(typed: string): string {
  return typed.replace(/[^0-9]/g, "").slice(0, 16);
}
