// F-25, decided by the founder (D-130): a link to MarkX's bot opens nothing by
// itself. The bot shows a code, and the page on which the step began asks for
// it. Every test here fails on the code before D-130.
import { readFileSync } from "node:fs";
import { join } from "node:path";

import { describe, expect, it } from "vitest";

import am from "../../messages/am.json";
import en from "../../messages/en.json";
import openapi from "./api/openapi.json";
import { telegramPanel } from "./telegram";
import { codeDigits } from "./telegram-code";
import { signInStep } from "./telegram-sign-in";
import { BRAND } from "@/lib/brand";

const ETHIOPIC = /[ሀ-፿]/;
const read = (path: string) => readFileSync(join(__dirname, "..", path), "utf8");

describe("the code from the bot (F-25, D-130)", () => {
  it("reads a code as people type and paste it", () => {
    expect(codeDigits("123456")).toBe("123456");
    expect(codeDigits(" 123 456 ")).toBe("123456");
    expect(codeDigits("123-456")).toBe("123456");
    // The bot's whole message: the code stands first in it.
    expect(codeDigits(`012345\n\nThis is your code to sign in to ${BRAND}. 24 hours`)).toBe("012345");
    expect(codeDigits("٠١٢٣٤٥")).toBe("012345"); // Arabic-Indic
    expect(codeDigits("１２３４５６")).toBe("123456"); // full width
    expect(codeDigits("९८७६५४")).toBe("987654"); // Devanagari
    expect(codeDigits("12345678")).toBe("123456");
    expect(codeDigits("፩፪፫ abc")).toBe(""); // Ethiopic numerals have no zero
  });

  it("asks for it on the sign-in page and on the account page, and keeps asking the API", () => {
    expect(signInStep({ state: "waiting_for_code" })).toEqual({ status: "code", poll: true });
    const connection = { available: true, telegram_messages_on: true, state: "waiting_for_code" as const, expires_at: "2026-12-23T12:10:00Z" };
    const now = Date.parse("2026-12-23T12:00:00Z");
    expect(telegramPanel(connection, { link: null, requesting: false, now })).toMatchObject({ status: "code", tone: "waiting", cancel: true, poll: true, openLink: null });
    expect(telegramPanel(connection, { link: null, requesting: false, now: now + 11 * 60_000 })).toMatchObject({ status: "expired", poll: false });
  });

  it("shows the number keys and takes a code the phone offers", () => {
    const field = read("components/TelegramCode.tsx");
    expect(field).toContain('inputMode="numeric"');
    expect(field).toContain('autoComplete="one-time-code"');
    // No limit on the length: it would cut "123 456" before it is read.
    expect(field).not.toContain("maxLength");
    expect(field).toContain("codeDigits(event.target.value)");
  });

  it("is on every page that signs in with Telegram, the staff's included", () => {
    for (const page of ["(shop)/sign-in", "(shop)/register", "(shop)/forgot-password", "admin/sign-in"]) {
      expect(read(`app/[lang]/${page}/page.tsx`), page).toContain("telegramCode: t.telegramCode");
    }
    expect(read("app/[lang]/(shop)/account/page.tsx")).toContain("telegramCode: t.telegramCode");
  });

  it("says in both languages what the code is for, and never to give it away", () => {
    for (const key of Object.keys(en.telegramCode) as (keyof typeof en.telegramCode)[]) {
      expect(en.telegramCode[key], key).toBeTruthy();
      expect(am.telegramCode[key], key).toMatch(ETHIOPIC);
    }
    expect(en.telegramCode.never).toContain("Never give this code to anyone");
    expect(en.telegramCode.wrongLeft).toContain("{left}");
    expect(am.telegramCode.wrongLeft).toContain("{left}");
    for (const code of ["telegram_code_six_digits", "telegram_code_not_waiting", "account_password_required", "recent_sign_in_required"] as const) {
      expect(en.apiErrors[code]).toBeTruthy();
      expect(am.apiErrors[code]).toMatch(ETHIOPIC);
    }
  });

  it("no longer says that Telegram alone signs in or connects", () => {
    expect(en.auth.telegram.step4).toContain("type the code");
    expect(en.account.telegram.step3).toContain("code");
    expect(en.account.telegram.explain.notConnected).toContain("type the code");
    expect(openapi.paths).toHaveProperty("/api/v1/auth/telegram/sign-in/code");
    expect(openapi.paths).toHaveProperty("/api/v1/me/telegram/code");
  });
});

describe("what a new way into an account needs (D-130)", () => {
  it("asks for the password, or for a new sign-in, before it is refused", () => {
    const box = read("components/TelegramConnection.tsx");
    expect(box).toContain('needs === "password"');
    expect(box).toContain('needs === "sign_in"');
    const page = read("app/[lang]/(shop)/account/page.tsx");
    expect(page).toContain('proof === "none" ? <AddEmailForm');
    for (const key of ["passwordLead", "password", "signInLead", "signInAgain"] as const) {
      expect(en.account.telegram[key]).toBeTruthy();
      expect(am.account.telegram[key]).toMatch(ETHIOPIC);
    }
  });

  it("“Forgot password?” says for whom Telegram is the way", () => {
    const page = read("app/[lang]/(shop)/forgot-password/page.tsx");
    expect(page).toContain("byEmail ? e.wayTelegramTextEmail : e.wayTelegramText");
    expect(en.email.wayTelegramTextEmail).toContain("Only for an account whose email address is not confirmed");
    expect(am.email.wayTelegramTextEmail).toMatch(ETHIOPIC);
  });

  it("every message about signing in says what to do if it was not them", () => {
    for (const key of ["auth_new_sign_in", "auth_telegram_connected", "auth_email_added", "auth_email_corrected", "auth_password_changed"] as const) {
      expect(en.notifications[key], key).toContain("If it was not you");
      expect(am.notifications[key], key).toContain("እርስዎ ካልሆኑ");
    }
    expect(en.notifications.auth_recovery_code_issued).toContain("If you did not ask for it");
  });
});
