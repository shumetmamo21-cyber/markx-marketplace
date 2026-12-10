// F-35, decided by the founder (D-120): when someone continues with Telegram
// and no MarkX account has that Telegram account, the box asks first, "Create
// a new account" or "Sign in with email and connect Telegram", and nothing is
// made until they choose. Each test here fails on the code before D-120.
import { readFileSync } from "node:fs";
import { join } from "node:path";

import { describe, expect, it } from "vitest";

import am from "../../messages/am.json";
import en from "../../messages/en.json";
import openapi from "./api/openapi.json";
import { signInStep } from "./telegram-sign-in";

const ETHIOPIC = /[ሀ-፿]/;
const CHOICE_WORDS = [
  "choose_title",
  "choose_lead",
  "choose_create",
  "choose_email",
  "connect_lead",
  "connect_email",
  "connect_password",
  "connect_forgot",
  "connect_submit",
  "connecting",
  "choose_back",
  "not_connected",
  "continue",
] as const;

describe("asking before Telegram makes a new account (F-35, D-120)", () => {
  it("shows the question while the API waits for the choice, and keeps asking the API", () => {
    // Kept asking: the person may choose with the bot's buttons instead.
    expect(signInStep({ state: "choosing" })).toEqual({ status: "choosing", poll: true });
  });

  it("has every word of the question in both languages", () => {
    for (const key of CHOICE_WORDS) {
      expect(en.auth.telegram[key], key).toBeTruthy();
      expect(am.auth.telegram[key], key).toMatch(ETHIOPIC);
    }
    expect(en.auth.telegram.choose_create).toBe("Create a new account");
    expect(en.auth.telegram.choose_email).toBe("Sign in with email and connect Telegram");
    expect(en.auth.telegram.choose_lead).toContain("Nothing is made until you choose");
  });

  it("has words in both languages for every reason the API may give, the new ones included", () => {
    const schema = openapi.components.schemas.TelegramWebSignInStateOut.properties.reason.anyOf[0];
    const reasons = (schema as { enum: string[] }).enum;
    expect(reasons).toEqual(expect.arrayContaining(["account_has_other_telegram", "telegram_in_use"]));
    for (const reason of reasons) {
      const key = `refused_${reason}` as keyof typeof en.auth.telegram;
      expect(en.auth.telegram[key], reason).toBeTruthy();
      expect(am.auth.telegram[key as keyof typeof am.auth.telegram], reason).toMatch(ETHIOPIC);
    }
    for (const code of ["telegram_choice_not_waiting", "telegram_sign_in_busy", "telegram_not_linked"] as const) {
      expect(en.apiErrors[code]).toBeTruthy();
      expect(am.apiErrors[code]).toMatch(ETHIOPIC);
    }
  });

  it("offers both choices and sends each to its own route", () => {
    const box = readFileSync(join(__dirname, "../components/TelegramSignIn.tsx"), "utf8");
    expect(box).toContain('step.status === "choosing"');
    expect(box).toContain("g.choose_create");
    expect(box).toContain("g.choose_email");
    expect(box).toContain('"/api/v1/auth/telegram/sign-in/create"');
    expect(box).toContain('"/api/v1/auth/telegram/sign-in/connect-email"');
  });
});
