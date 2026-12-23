import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it, vi } from "vitest";

import am from "../../messages/am.json";
import en from "../../messages/en.json";
import { TelegramConnection } from "./TelegramConnection";

vi.mock("next/navigation", () => ({ useRouter: () => ({ refresh: () => undefined, push: () => undefined }) }));

const connection = { available: true, telegram_messages_on: true, connected_at: null, link: null, tries_left: null, wrong_codes: false, wrong_code: false };
const later = "2999-01-01T00:00:00Z";

function page(state: string, proof: "none" | "password" | "sign_in", more: object = {}, t: typeof en = en) {
  const initial = { ...connection, state, expires_at: state === "pending" || state === "waiting_for_code" ? later : null, ...more } as Parameters<typeof TelegramConnection>[0]["initial"];
  return renderToStaticMarkup(createElement(TelegramConnection, { initial, lang: "en", t, proof, signIn: "/en/sign-in" }));
}

describe("connecting Telegram on the account page (D-130)", () => {
  it("asks for one thing at a time: nothing else beside the code or a waiting link", () => {
    for (const t of [en, am as typeof en]) {
      const g = t.account.telegram;
      for (const state of ["pending", "waiting_for_code"]) {
        for (const proof of ["password", "sign_in"] as const) {
          const html = page(state, proof, {}, t);
          expect(html, `${state} ${proof}`).not.toContain('type="password"');
          expect(html).not.toContain(g.passwordLead);
          expect(html).not.toContain(g.signInLead);
          expect(html).toContain(g.newLink); // which asks for it once it is pressed
        }
      }
    }
  });
  it("asks for the password, or a new sign-in, before a first link", () => {
    expect(page("not_connected", "password")).toContain('type="password"');
    expect(page("not_connected", "sign_in")).toContain(en.account.telegram.signInAgain);
    expect(page("not_connected", "none")).not.toContain('type="password"');
    expect(page("failed", "password", { wrong_codes: true })).toContain('type="password"');
  });
  it("says aloud that a code is waited for, and that it was wrong too often", () => {
    const said = (html: string) => /<p aria-live="polite" class="font-semibold">([^<]+)<\/p>/.exec(html)?.[1];
    const plain = (words: string) => words.replace(/&/g, "&amp;").replace(/'/g, "&#x27;");
    expect(said(page("waiting_for_code", "none"))).toBe(plain(en.account.telegram.explain.code));
    expect(said(page("failed", "none", { wrong_codes: true }))).toBe(plain(en.account.telegram.wrongCodes));
  });
  it("does not promise a new password through Telegram any more", () => {
    expect(en.account.telegram.lead).not.toMatch(/new password/);
    expect(en.admin.accountsThroughTelegram).toContain("Forgot password?");
    expect(am.admin.accountsThroughTelegram).toContain("የይለፍ ቃልዎን ረሱ?");
  });
});
