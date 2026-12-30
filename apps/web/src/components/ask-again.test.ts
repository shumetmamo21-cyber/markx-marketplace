// D-190: an important step asks once more who does it, in its own place, and keeps what was typed.
// Without a browser; in a real one: e2e/important-steps.mjs.
import { readdirSync, readFileSync } from "node:fs";
import { join } from "node:path";
import { fileURLToPath } from "node:url";

import { createElement, type RefObject } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { beforeEach, describe, expect, it, vi } from "vitest";

import am from "../../messages/am.json";
import en from "../../messages/en.json";
import { askWords, keepStep, KEPT_MS, takeStep } from "@/lib/ask-again";
import { forgetDrafts, STEP_KEY } from "@/lib/api/browser";
import { describeNotification } from "@/lib/notifications";
import { type Ask, AskAgain } from "./AskAgain";

vi.mock("next/navigation", () => ({ useRouter: () => ({ refresh: () => undefined, push: () => undefined, replace: () => undefined }) }));

const both = [["en", en], ["am", am as unknown as typeof en]] as const;
const field = { current: null } as RefObject<HTMLInputElement | null>;
const ask = (needs: Ask["needs"], at = ""): Ask => ({ needs, at, leads: false, field, again: () => undefined, run: async (step) => step() });
const draw = (props: Parameters<typeof AskAgain>[0]) => renderToStaticMarkup(createElement(AskAgain, props)).replaceAll("&#x27;", "'");

describe("the question", () => {
  it.each(both)("says why in one sentence, and asks for the right password (%s)", (_, t) => {
    for (const why of ["team", "close", "staff", "all"] as const) {
      const words = askWords(t, why);
      const html = draw({ ask: ask("password"), words });
      expect(html).toContain(t.askAgain[why]);
      expect(html).toContain(why === "staff" || why === "all" ? t.askAgain.staffPassword : t.askAgain.password);
      // And what to do when it is forgotten: for staff it is another way.
      expect(html).toContain(why === "staff" || why === "all" ? t.askAgain.staffForgot : t.askAgain.forgot);
      // Read out with the field, sent by the form around it, and never kept by the phone for another one.
      expect(html).toMatch(/<p id="ask-again"[^>]*>[\s\S]*<input[^>]*aria-describedby="ask-again"/);
      expect(html).toMatch(/type="password"[^>]*autoComplete="current-password"/);
      expect(html).not.toContain("<form");
      expect(html).not.toContain("<button");
    }
  });

  it.each(both)("has a form and a button of its own where the step has none (%s)", (_, t) => {
    const html = draw({ ask: ask("password", "one"), at: "one", words: askWords(t, "team"), own: true });
    expect(html).toMatch(/<form[^>]* method="post"/);
    expect(html).toContain(`>${t.askAgain.go}</button>`);
  });

  it.each(both)("offers a new sign-in to an account without a password (%s)", (_, t) => {
    const html = draw({ ask: ask("sign_in"), words: askWords(t, "team"), back: "/en/sign-in?next=x" });
    expect(html).toContain(t.askAgain.signInLead);
    expect(html).toContain(t.askAgain.signInAgain);
    expect(html).not.toContain("password");
    // An account without a password signs in with Telegram or with a code.
    expect(html).not.toMatch(/Telegram|ቴሌግራም/);
  });

  it("is not there before it is needed, nor beside another step of the page", () => {
    const words = askWords(en, "team");
    expect(draw({ ask: ask("none"), words })).toBe("");
    expect(draw({ ask: ask("password", "one"), at: "two", words })).toBe("");
  });
});

describe("what was typed", () => {
  const kept = new Map<string, string>();
  beforeEach(() => {
    kept.clear();
    const storage = { getItem: (key: string) => kept.get(key) ?? null, setItem: (key: string, value: string) => void kept.set(key, value), removeItem: (key: string) => void kept.delete(key) };
    vi.stubGlobal("sessionStorage", storage);
    vi.stubGlobal("localStorage", storage);
  });

  it("comes back once, to the same person, on the same step, for a short while", () => {
    keepStep("me", "invite:1", { name: "Sara" }, 1_000);
    expect(takeStep("me", "back:1", 2_000)).toBeNull(); // another part of the page asked first
    expect(takeStep("me", "invite:1", 2_000)).toEqual({ name: "Sara" });
    expect(takeStep("me", "invite:1", 2_000)).toBeNull();
    keepStep("me", "invite:1", { name: "Sara" }, 1_000);
    expect(takeStep("me", "invite:1", 1_000 + KEPT_MS)).toBeNull();
    keepStep("me", "invite:1", { name: "Sara" }, 1_000);
    expect(takeStep("somebody else", "invite:1", 2_000)).toBeNull();
    expect(kept.size).toBe(0);
  });

  it("is gone when somebody signs out for good", () => {
    keepStep("me", "invite:1", { name: "Sara" });
    forgetDrafts();
    expect(kept.has(STEP_KEY)).toBe(false);
    // The new sign-in of the question itself keeps it: written after everything else was forgotten.
    expect(readFileSync(new URL("./SignOutButton.tsx", import.meta.url), "utf8")).toMatch(/forgetDrafts\(\);\s*onOut\?\.\(\);/);
  });

  it("is never a password", () => {
    const src = fileURLToPath(new URL("..", import.meta.url));
    const files = readdirSync(src, { recursive: true, encoding: "utf8" }).filter((name) => name.endsWith(".tsx"));
    const keeping = files.map((name) => readFileSync(join(src, name), "utf8")).filter((source) => /\bkeep=\{\{/.test(source));
    expect(keeping.length).toBeGreaterThan(1);
    for (const source of keeping) expect(source.match(/keep=\{\{[\s\S]*?\}\}/)?.[0]).not.toMatch(/password/i);
    expect(readFileSync(new URL("./TeamInvitations.tsx", import.meta.url), "utf8")).toContain('const FIELDS = ["role", "name"] as const;');
  });
});

describe("the message about somebody else's step", () => {
  const params = { at: "2026-12-30T09:15:00+00:00", who: "Marta", person: "Tesfa", shop_name: "Alpha", seller_id: "s-1", role: "manager", key: "support.contact", rate_bps: 250, valid_from: "2027-01-01T00:00:00+03:00" };
  const TEMPLATES = ["seller.team_invited", "seller.team_link_ended", "seller.team_joined", "seller.team_put_back", "seller.team_taken_off", "seller.team_left", "staff.team_invited", "staff.team_link_ended", "staff.team_joined", "staff.team_role", "staff.team_taken_off", "staff.team_put_back", "staff.team_way_back", "staff.fee_rule", "staff.setting"];

  it.each(both)("names who it was, whom it was about and the role, and leads to the page (%s)", (lang, t) => {
    for (const template of TEMPLATES) {
      const role = template.startsWith("staff.") ? "support" : "manager";
      const { text, href } = describeNotification(t, lang, { template, params: { ...params, role } });
      expect(text, template).not.toMatch(/[{}]/);
      expect(text).not.toBe(t.notifications.unknown);
      expect(text).toContain(template === "seller.team_left" ? "Tesfa" : "Marta");
      if (/joined|put_back|taken_off|role|way_back/.test(template)) expect(text).toContain("Tesfa");
      if (text.includes("support") && template !== "staff.setting") throw new Error(`${template} shows a code: ${text}`);
      expect(href).toBe({ s: `/${lang}/seller/s-1/team`, t: `/${lang}/admin/staff`, f: `/${lang}/admin/fees`, k: `/${lang}/admin/settings#support.contact` }[template.startsWith("seller.") ? "s" : template === "staff.fee_rule" ? "f" : template === "staff.setting" ? "k" : "t"]);
    }
    expect(describeNotification(t, lang, { template: "staff.team_role", params: { ...params, role: "finance" } }).text).toContain(t.labels.staffRole.finance);
    const fee = (cap_santim: number | null) => describeNotification(t, lang, { template: "staff.fee_rule", params: { ...params, cap_santim } }).text;
    expect(fee(50_000)).toMatch(/2\.5%.*500/);
    expect(fee(null)).toContain("2.5%");
    expect(fee(null)).not.toMatch(/[{}]|500/);
  });

  it.each(both)("says the value of a number or a switch, and never what is written in a text (%s)", (lang, t) => {
    const said = (value?: unknown) => describeNotification(t, lang, { template: "staff.setting", params: { ...params, ...(value === undefined ? {} : { value }) } }).text;
    expect(said(7)).toContain("7");
    expect(said(false)).toContain(t.notifications.off);
    expect(said()).toContain("support.contact");
    expect(said()).not.toMatch(/undefined|null/);
  });

  it("calls an account without a name “a member”, where it has no number either", () => {
    expect(describeNotification(en, "en", { template: "seller.team_invited", params: { ...params, who: null } }).text).toMatch(/^A member made an invitation link.* take a member off the team\.$/);
  });

  it.each(both)("tells the person themselves, and leads nowhere that is closed to them (%s)", (lang, t) => {
    const leads = { "seller.you_taken_off": null, "staff.you_switched_off": null, "staff.you_switched_on": `/${lang}/admin`, "staff.you_role": `/${lang}/admin` };
    for (const [template, href] of Object.entries(leads)) {
      const said = describeNotification(t, lang, { template, params: { ...params, role: template.startsWith("staff.") ? "finance" : "manager" } });
      expect(said.href, template).toBe(href);
      expect(said.text).toContain("Marta");
      expect(said.text).not.toMatch(/[{}]/);
      if (template === "staff.you_role") expect(said.text).toContain(t.labels.staffRole.finance);
      if (template === "seller.you_taken_off") expect(said.text).toContain("Alpha");
    }
  });
});

describe("the third address of an order", () => {
  it.each(both)("is said to be the last one before it is sent, and then no other is offered (%s)", (_, t) => {
    const source = readFileSync(new URL("./KeepOrder.tsx", import.meta.url), "utf8");
    expect(source).toMatch(/addresses_left === 1 \? <p id="keep-last"[^\n]*\{k\.last\}/);
    expect(source).toMatch(/addresses_left === 0 \? <p[^\n]*\{k\.noMore\}/);
    expect(t.keep.correct).not.toMatch(/once|አንድ ጊዜ/);
  });
});
