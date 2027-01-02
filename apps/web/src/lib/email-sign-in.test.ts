import { readFileSync } from "node:fs";
import { join } from "node:path";
import { fileURLToPath } from "node:url";

import { describe, expect, it } from "vitest";

import am from "../../messages/am.json";
import en from "../../messages/en.json";
import { addEmailWords, emailProblem, hintFor, recoverWords, recoveryCodeDigits, registerWords, settingsWords, shownAs, signInWords } from "./email-sign-in";
import { BRAND } from "@/lib/brand";

/** A source file of the app, under src/. */
const read = (...parts: string[]) => readFileSync(join(fileURLToPath(new URL("..", import.meta.url)), ...parts), "utf8");

// D-119: email and password for everyone, Telegram second.

const refusal = (code: string, details: Record<string, unknown> = {}) => ({ error: { code, message: "", message_key: `errors.${code}`, request_id: "r", details } });

describe("who the page says is signed in", () => {
  it("is the phone number, or for an account made with an email address, that address", () => {
    expect(shownAs({ phone: "+251911223344", email: "abebe@example.com", name: "Abebe" })).toBe("+251911223344");
    expect(shownAs({ phone: null, email: "abebe@example.com", name: "Abebe" })).toBe("abebe@example.com");
    expect(shownAs({ phone: null, email: null, name: "Abebe" })).toBe("Abebe");
  });
});

describe("the email forms' answers, in both languages", () => {
  it("say how long a password must be, as the API says it", () => {
    expect(emailProblem(en, refusal("password_too_short", { min_length: 12 }))).toBe("Use at least 12 characters for your password.");
    expect(emailProblem(am, refusal("password_too_short", { min_length: 12 }))).toContain("12");
    // Without the number, the plain words.
    expect(emailProblem(en, refusal("password_too_short"))).toBe(en.apiErrors.password_too_short);
  });

  it("say how many minutes a pause has left", () => {
    expect(emailProblem(en, refusal("password_sign_in_paused", { retry_after_seconds: 125 }))).toBe(
      "Too many tries. Wait 3 minutes and try again. Telegram helps only if you connected it to this account before. If not, press “Forgot password?”.",
    );
    // Where no password was asked for, the minutes alone (D-192).
    expect(emailProblem({ ...en, email: registerWords(en.email) }, refusal("registrations_paused", { retry_after_seconds: 125 }))).toBe("Too many tries. Wait 3 minutes and try again.");
    expect(emailProblem(am, refusal("password_attempts_paused", { retry_after_seconds: 60 }))).toContain("1");
    expect(emailProblem(en, refusal("registrations_paused"))).toBe(en.apiErrors.registrations_paused);
    // A number the API never sends is not believed.
    expect(emailProblem(en, refusal("password_sign_in_paused", { retry_after_seconds: -5 }))).toBe(en.apiErrors.password_sign_in_paused);
  });

  it("say after too many wrong passwords what helps, and nothing about whether there is an account (D-192)", () => {
    for (const t of [en, am]) {
      const words = { ...t, email: signInWords(t.email) };
      const help = [emailProblem(words, refusal("password_sign_in_paused", { retry_after_seconds: 60 })), emailProblem(words, refusal("password_attempts_paused", { retry_after_seconds: 60 })), emailProblem(words, refusal("password_sign_in_slowed", { retry_after_seconds: 60 })), emailProblem(words, refusal("password_sign_in_paused"))];
      for (const said of help) {
        // The button that stands under it, by its own name.
        expect(said).toContain(t === en ? "“Forgot password?”" : `«${am.email.forgot}»`);
        expect(said).toContain(t === en ? "Telegram helps only if you connected it to this account before" : "ቴሌግራም የሚረዳዎት ቀድመው ከዚህ መለያ ጋር ካገናኙት ብቻ ነው");
      }
    }
  });

  it("give one answer for an unknown address and a wrong password", () => {
    expect(emailProblem(en, refusal("email_password_invalid"))).toBe("That email address or password is not right.");
    expect(emailProblem(am, refusal("email_password_invalid"))).toBe(am.apiErrors.email_password_invalid);
  });

  it("never show a code the app has no words for", () => {
    expect(emailProblem(en, refusal("something_new"))).toBe(en.apiErrors.unknown);
    expect(emailProblem(en, null)).toBe(en.apiErrors.unknown);
  });

  it("have words for every refusal of the email routes and the recovery tool", () => {
    const codes = [
      "email_invalid", "name_required", "password_too_short", "password_too_long", "password_too_easy",
      "already_signed_in", "bot_check_failed", "registrations_paused", "password_attempts_paused",
      "password_sign_in_paused", "email_in_use", "email_password_invalid", "account_blocked",
      "email_already_added", "no_password_yet", "current_password_required", "current_password_wrong",
      "recovery_code_invalid", "account_not_found", "staff_account_not_recoverable", "conflict_own_account",
      "staff_telegram_required",
      // Ordering with no confirmed phone number: counted per network address (P-119-12).
      "unconfirmed_network_limit",
    ] as const;
    for (const code of codes) {
      for (const messages of [en, am]) {
        expect(emailProblem(messages, refusal(code)), code).not.toBe(messages.apiErrors.unknown);
      }
      expect(am.apiErrors[code], code).toMatch(/[ሀ-፿]/);
    }
  });
});

describe("each email form gets only its own words", () => {
  it("the sign-in page sends no recovery, account or registration texts", () => {
    const words = signInWords(en.email);
    expect(Object.keys(words).sort()).toEqual(["botCheck", "continue", "continuing", "email", "forgot", "password", "pausedFor", "pausedHelp", "tooShort"]);
    expect(JSON.stringify(words)).not.toContain(en.email.wayStaffText);
    expect(read("app", "[lang]", "(shop)", "sign-in", "page.tsx")).toContain("email: signInWords(e)");
    expect(read("app", "[lang]", "(shop)", "register", "page.tsx")).toContain("email: registerWords(e)");
    expect(read("app", "[lang]", "(shop)", "forgot-password", "page.tsx")).toContain("email: recoverWords(e)");
  });

  it("and every form still has each word it shows, in both languages", () => {
    for (const messages of [en, am]) {
      for (const words of [signInWords(messages.email), registerWords(messages.email), recoverWords(messages.email)]) {
        for (const [key, value] of Object.entries(words)) expect(value.trim(), key).not.toBe("");
      }
    }
    expect(hintFor(registerWords(en.email), 10)).toBe(hintFor(en.email, 10));
  });
});

describe("the password hint and the recovery code", () => {
  it("say the API's minimum, and nothing when the API could not be asked", () => {
    expect(hintFor(en.email, 10)).toBe("At least 10 characters. Choose one you use nowhere else.");
    expect(hintFor(am.email, 10)).toContain("10");
    expect(hintFor(en.email, 0)).toBeUndefined();
  });

  it("keep only the digits of a code read out on the phone", () => {
    expect(recoveryCodeDigits("1234 5678")).toBe("12345678");
    expect(recoveryCodeDigits(" 12-34-56-78 ")).toBe("12345678");
    // Codes are 16 digits since the review's fixes (P-119-18); this line
    // cut at 8 when they were 8 (D-119, "The fixes of the outside review").
    expect(recoveryCodeDigits("123456789")).toBe("123456789");
    expect(recoveryCodeDigits("1234 5678 9012 3456")).toBe("1234567890123456");
    expect(recoveryCodeDigits("1234-5678-9012-3456-7")).toBe("1234567890123456");
  });
});

describe("one sign-in page and one registration page for everyone", () => {

  it("offer Continue with email, then Continue with Telegram, then a link to create an account", () => {
    const page = read("app", "[lang]", "(shop)", "sign-in", "page.tsx");
    const email = page.indexOf("<EmailSignInForm");
    const telegram = page.indexOf("<TelegramSignIn");
    const create = page.indexOf("/register");
    expect(email).toBeGreaterThan(-1);
    expect(telegram).toBeGreaterThan(email);
    expect(create).toBeGreaterThan(telegram);
    expect(page).toContain("label={e.continueTelegram}");
    expect(en.email.continue).toBe("Continue with email");
    expect(en.email.continueTelegram).toBe("Continue with Telegram");
    expect(en.email.createAccount).toBe("Create an account");
    for (const key of ["continue", "continueTelegram", "createAccount", "forgot", "create", "registerTitle"] as const) {
      expect(am.email[key], key).toMatch(/[ሀ-፿]/);
    }
  });

  it("make Continue with email the green, main button, and Telegram the outlined second one", () => {
    const forms = read("components", "EmailForms.tsx");
    expect(forms).toMatch(/const primary = "[^"]*\bbg-highland\b[^"]*\btext-white\b/);
    expect(forms).toContain("{busy ? e.continuing : e.continue}");
    const telegram = read("components", "TelegramSignIn.tsx");
    expect(telegram).toContain("className={quiet ? secondary : primary}");
  });

  it("register with name, email and password, and say every address is not yet confirmed", () => {
    const forms = read("components", "EmailForms.tsx");
    for (const name of ['name="name"', 'name="email"', 'name="password"', "action={REGISTER_ACTION}"]) expect(forms).toContain(name);
    expect(en.email.notConfirmedNote).toContain("not yet confirmed");
    expect(en.email.notConfirmedNoteNoTelegram).toContain("not yet confirmed");
    expect(en.email.notConfirmed).toBe("Not yet confirmed");
    expect(am.email.notConfirmed).toMatch(/[ሀ-፿]/);
  });

  it("name Telegram on the sign-in page only where this server offers it", () => {
    const page = read("app", "[lang]", "(shop)", "sign-in", "page.tsx");
    expect(page).toContain("{methods.telegram ? e.lead : e.leadEmailOnly}");
    for (const messages of [en, am]) expect(messages.email.leadEmailOnly).not.toMatch(/Telegram|ቴሌግራም/);
  });

  it(`point to Telegram for recovery only where this server can connect it, otherwise to ${BRAND} support`, () => {
    const forms = read("components", "EmailForms.tsx");
    expect(forms).toContain("{telegram ? e.notConfirmedNote : e.notConfirmedNoteNoTelegram}");
    expect(read("app", "[lang]", "(shop)", "register", "page.tsx")).toContain("telegram={methods.telegram}");
    const account = read("app", "[lang]", "(shop)", "account", "page.tsx");
    expect(account).toMatch(/telegram\.data\?\.available \? \(\s*telegram\.data\.state !== "connected" \? <p[^>]*>\{e\.telegramForRecovery\}/);
    expect(account).toContain("{e.staffForRecovery}");
    for (const messages of [en, am]) {
      expect(messages.email.notConfirmedNoteNoTelegram).not.toMatch(/Telegram|ቴሌግራም/);
      expect(messages.email.staffForRecovery).not.toMatch(/Telegram|ቴሌግራም/);
    }
  });

  it(`say plainly how to recover an account: through Telegram, or through ${BRAND} support`, () => {
    const page = read("app", "[lang]", "(shop)", "forgot-password", "page.tsx");
    expect(page.indexOf("e.wayTelegramText")).toBeGreaterThan(-1);
    expect(page.indexOf("e.wayStaffText")).toBeGreaterThan(page.indexOf("e.wayTelegramText"));
    expect(page).toContain("<RecoverForm");
    for (const messages of [en, am]) {
      for (const key of ["forgotTitle", "forgotLead", "wayTelegramTitle", "wayTelegramText", "wayStaffTitle", "wayStaffText", "code", "newPassword", "setPassword"] as const) {
        expect(messages.email[key].trim(), key).not.toBe("");
      }
    }
  });
});

// MarkX cannot tell that an email account and a Telegram account it has never
// seen together are one person's. Where a second account could start by
// accident, the page says so before it happens (D-119).
describe("where a second account could start by accident, the page says so first", () => {
  it("warn people who already use Telegram before the registration form, where this server has Telegram", () => {
    const page = read("app", "[lang]", "(shop)", "register", "page.tsx");
    expect(page).toMatch(/\{methods\.telegram \? <p[^>]*>\{e\.registerTelegramUsers\}<\/p> : null\}/);
    expect(page.indexOf("e.registerTelegramUsers")).toBeLessThan(page.indexOf("<RegisterForm"));
    expect(en.email.registerTelegramUsers).toMatch(/Telegram.*account page.*second/);
    expect(am.email.registerTelegramUsers).toMatch(/ቴሌግራም.*መለያ ገጽዎ.*ሁለተኛ/);
  });
  it("say under Continue with Telegram that it opens an email account only once Telegram is connected", () => {
    const page = read("app", "[lang]", "(shop)", "sign-in", "page.tsx");
    const branch = page.indexOf("{methods?.telegram ? (");
    const button = page.indexOf("label={e.continueTelegram}", branch);
    const note = page.indexOf('{methods.email ? <p className="text-sm text-slate">{e.telegramEmailNote}</p> : null}');
    expect(branch).toBeGreaterThan(-1);
    expect(note).toBeGreaterThan(button);
    expect(note).toBeLessThan(page.indexOf(") : null}", branch));
    expect(en.email.telegramEmailNote).toMatch(/email.*Telegram.*account page.*second/);
    expect(am.email.telegramEmailNote).toMatch(/ኢሜይል.*ቴሌግራም.*ሁለተኛ/);
  });
  it("name Telegram in “Forgot it?” only where Telegram opens this same account", () => {
    expect(read("components", "EmailSettings.tsx")).toContain("{telegramRecovery ? e.changeForgot : e.changeForgotNoTelegram}");
    const account = read("app", "[lang]", "(shop)", "account", "page.tsx");
    expect(account).toContain('telegramRecovery={telegram.data?.available === true && telegram.data.state === "connected"}');
    for (const messages of [en, am]) {
      expect(messages.email.changeForgotNoTelegram.trim()).not.toBe("");
      expect(messages.email.changeForgotNoTelegram).not.toMatch(/Telegram|ቴሌግራም/);
    }
  });
  it("go to the account page for an address that is missing, or for the one that is there, and never both", () => {
    const [without, having] = [addEmailWords(am.email), settingsWords(am.email)];
    expect(JSON.stringify(without)).not.toContain(am.email.changeTitle);
    expect(JSON.stringify(having)).not.toContain(am.email.added);
    // What the forms of `EmailSettings` read, all of it.
    const forms = read("components", "EmailSettings.tsx");
    const adds = forms.slice(forms.indexOf("export function AddEmailForm"), forms.indexOf("/** Email me the link"));
    for (const [, word] of adds.matchAll(/\be\.([a-zA-Z]+)/g)) expect(without, word).toHaveProperty(word!);
    for (const [, word] of forms.replace(adds, "").matchAll(/(?<![a-z])(?:e|t\.email)\.([a-zA-Z]+)/g)) expect(having, word).toHaveProperty(word!);
  });
});
