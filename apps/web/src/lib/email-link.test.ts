// Links by email (D-122): confirming an address and "Forgot password?". Every
// test here fails on the code before D-122.
import { readdirSync, readFileSync } from "node:fs";
import { join } from "node:path";
import { fileURLToPath } from "node:url";

import { describe, expect, it } from "vitest";

import am from "../../messages/am.json";
import en from "../../messages/en.json";
import openapi from "./api/openapi.json";
import { emailLink, type EmailLinkKind, forgetLink, keepOpened, putAway, type Tab } from "./email-link";
import { confirmWords, emailProblem, forgotWords, registerWords, resetWords, signInWords } from "./email-sign-in";
import { fill } from "./i18n";
import { A_BRAND, BRAND, BRAND_AM } from "@/lib/brand";

const src = fileURLToPath(new URL("..", import.meta.url));
const read = (...parts: string[]) => readFileSync(join(src, ...parts), "utf8");
const page = (name: string) => read("app", "[lang]", "(shop)", name, "page.tsx");
/** A file of the API, which these pages must agree with. */
const api = (...parts: string[]) => readFileSync(join(src, "..", "..", "api", "markx", ...parts), "utf8");

const TOKEN = "0a1b2c3d".repeat(8);
const OTHER = "f".repeat(64);
const ETHIOPIC = /[ሀ-፿]/;

/** One tab of a browser: its address and what it keeps. */
function tab(hash = "", { keeps = true, search = "" } = {}): Tab & { kept: Map<string, string>; address: () => string } {
  const kept = new Map<string, string>();
  const location = { hash, pathname: "/en/reset-password", search };
  const refuse = () => {
    throw new Error("SecurityError");
  };
  return {
    kept,
    location,
    address: () => `${location.pathname}${location.search}${location.hash}`,
    history: {
      replaceState: (_state: unknown, _title: string, url?: string | URL | null) => {
        const next = new URL(String(url), "https://markx.invalid");
        location.pathname = next.pathname;
        location.search = next.search;
        location.hash = next.hash;
      },
    },
    sessionStorage: {
      getItem: (key: string) => (keeps ? (kept.get(key) ?? null) : refuse()),
      setItem: (key: string, value: string) => (keeps ? void kept.set(key, value) : refuse()),
      removeItem: (key: string) => (keeps ? void kept.delete(key) : refuse()),
    },
  };
}

describe("another link opened in the same tab (D-163)", () => {
  it("is kept when the address was written back before the page heard of it", () => {
    const here = tab(`#${TOKEN}`);
    putAway(here, "rider");
    // The browser goes to the new link; the address is written back; then the page is told.
    here.location.hash = `#${OTHER}`;
    here.history.replaceState(null, "", "/en/reset-password");
    expect(emailLink(here, "rider")).toBe(TOKEN);
    keepOpened(here, "rider", `https://markx.invalid/en/reset-password#${OTHER}`);
    expect(emailLink(here, "rider")).toBe(OTHER);
    expect(here.address()).toBe("/en/reset-password");
  });
  it("is kept when the address is written back just after the page heard of it", () => {
    const here = tab(`#${TOKEN}`);
    putAway(here, "rider");
    here.location.hash = `#${OTHER}`;
    keepOpened(here, "rider", `https://markx.invalid/en/reset-password#${OTHER}`);
    here.history.replaceState(null, "", "/en/reset-password");
    putAway(here, "rider");
    expect(emailLink(here, "rider")).toBe(OTHER);
  });
  it("changes nothing for an address without a link", () => {
    const here = tab(`#${TOKEN}`);
    putAway(here, "rider");
    for (const to of ["https://markx.invalid/en/rider", "https://markx.invalid/en/rider#main", "https://markx.invalid/en/rider#"]) keepOpened(here, "rider", to);
    expect(emailLink(here, "rider")).toBe(TOKEN);
  });
  it("says nothing where the browser keeps nothing", () => {
    const here = tab("", { keeps: false });
    expect(() => keepOpened(here, "rider", `https://markx.invalid/en/rider#${OTHER}`)).not.toThrow();
  });
});

describe("the link in the address (D-122)", () => {
  it("is read from what stands after the #", () => {
    expect(emailLink(tab(`#${TOKEN}`), "reset")).toBe(TOKEN);
    expect(emailLink(tab(`#${TOKEN.toUpperCase()}`), "reset")).toBe(TOKEN);
    // What a mail program may have added behind it.
    for (const after of [".", ")", "&utm_source=mail", "?x=1", "%20"]) expect(emailLink(tab(`#${TOKEN}${after}`), "reset"), after).toBe(TOKEN);
  });

  it("is nothing else: not the link to the page's content, not half a link", () => {
    for (const hash of ["", "#", "#main", "#sign-in-ways", `#${TOKEN.slice(1)}`, `#${TOKEN}0`, `#x${TOKEN}`, "#<script>"]) {
      expect(emailLink(tab(hash), "confirm"), hash).toBeNull();
    }
  });

  it("is what the API makes: 64 letters and digits after the # of the two pages", () => {
    const links = api("accounts", "email_links.py");
    expect(links).toContain("return secrets.token_hex(32)");
    expect(links).toContain('{EmailLinkPurpose.CONFIRM: "confirm-email", EmailLinkPurpose.RESET: "reset-password"}');
    expect(page("confirm-email")).toContain("<ConfirmEmail");
    expect(page("reset-password")).toContain("<ResetPasswordForm");
  });

  it("leaves the address as soon as the page has read it, and stays in this tab", () => {
    const here = tab(`#${TOKEN}`, { search: "?x=1" });
    putAway(here, "reset");
    expect(here.address()).toBe("/en/reset-password?x=1");
    expect(emailLink(here, "reset")).toBe(TOKEN);
    // Each page finds its own link only.
    expect(emailLink(here, "confirm")).toBeNull();
    forgetLink(here, "reset");
    expect(emailLink(here, "reset")).toBeNull();
    expect(here.kept.size).toBe(0);
    // Asked to put it away once more, a moment later: a forgotten link stays forgotten.
    putAway(here, "reset");
    expect(here.kept.size).toBe(0);
  });

  it("gives way to a newer link opened in the same tab", () => {
    const here = tab(`#${TOKEN}`);
    putAway(here, "confirm");
    here.location.hash = `#${OTHER}`;
    expect(emailLink(here, "confirm")).toBe(OTHER);
    putAway(here, "confirm");
    expect(emailLink(here, "confirm")).toBe(OTHER);
    expect(here.address()).toBe("/en/reset-password");
  });

  it("still works in a browser that keeps nothing: it stays in the address", () => {
    const here = tab(`#${TOKEN}`, { keeps: false });
    putAway(here, "reset");
    expect(here.address()).toBe(`/en/reset-password#${TOKEN}`);
    expect(emailLink(here, "reset")).toBe(TOKEN);
    expect(() => forgetLink(here, "reset")).not.toThrow();
    expect(emailLink(tab("", { keeps: false }), "reset")).toBeNull();
  });

  it("does not touch another part of the address", () => {
    const here = tab("#main");
    putAway(here, "reset" satisfies EmailLinkKind);
    expect(here.address()).toBe("/en/reset-password#main");
  });
});

describe("the pages of the two links", () => {
  const parts = read("components", "EmailLinks.tsx");
  const between = (from: string, to: string) => parts.slice(parts.indexOf(from), parts.indexOf(to));
  const reset = between("export function ResetPasswordForm", "/** Confirming the account's email address");
  const confirm = parts.slice(parts.indexOf("export function ConfirmEmail"));

  it("use the link only when the person presses the button, never on opening", () => {
    // Mail programs open links on their own, to check them.
    expect(confirm).toMatch(/onClick=\{async \(\) => \{[\s\S]*"\/api\/v1\/me\/email\/confirm"/);
    expect(reset).toMatch(/onSubmit=\{async \(event\) => \{[\s\S]*"\/api\/v1\/auth\/email\/reset"/);
    const hook = between("function useEmailLink", "/** A new password with the link");
    expect(hook).toContain("putAway(window, kind)");
    expect(hook).not.toContain("browserApi");
    // On opening, the reset page only asks whose account it is, which uses
    // nothing up (tests/api/test_d122_email_links.py); the confirm page asks nothing.
    const calls = (text: string) => [...text.matchAll(/browserApi\.POST\("([^"]+)"/g)].map((call) => call[1]);
    expect(calls(reset.slice(0, reset.indexOf("onSubmit")))).toEqual(["/api/v1/auth/email/reset/check"]);
    expect(calls(reset.slice(reset.indexOf("onSubmit")))).toEqual(["/api/v1/auth/email/reset"]);
    expect(calls(confirm)).toEqual(["/api/v1/me/email/confirm"]);
    expect(confirm).not.toContain("useEffect");
    for (const name of ["confirm-email", "reset-password"]) expect(page(name), name).not.toMatch(/\.POST\(|browserApi/);
  });

  it("ask someone who is not signed in to sign in first, and bring them back", () => {
    expect(confirm).toContain("const here = `/${lang}/confirm-email`;");
    expect(confirm).toContain("`/${lang}/sign-in?next=${encodeURIComponent(here)}`");
    // The link itself is never in an address the sign-in page gets.
    expect(confirm).not.toMatch(/next=\$\{[^}]*token/);
  });

  it("say whose account a link opens before a password is typed", () => {
    // Someone may send another person the link to their own account.
    expect(reset.indexOf("fill(e.resetFor, { email: owner.email })")).toBeGreaterThan(-1);
    expect(reset.indexOf("fill(e.resetFor, { email: owner.email })")).toBeLessThan(reset.indexOf('name="new_password"'));
    for (const messages of [en, am]) expect(fill(messages.email.resetFor, { email: "a…@example.com" })).toContain("a…@example.com");
  });

  it("say something from the first moment, before the page's scripts run", () => {
    expect(parts).not.toMatch(/token === undefined\) return null/);
    for (const pick of [resetWords, confirmWords]) for (const messages of [en, am]) expect(pick(messages.email).askingLink).toBeTruthy();
  });

  it("lead on from a staff session and from one that ended meanwhile", () => {
    expect(confirm).toMatch(/"customer_session_required" \? \([\s\S]*<SignOutButton label=\{signOut\} home=\{here\} \/>/);
    expect(confirm).toMatch(/"not_authenticated" \? <Link href=\{signIn\}/);
  });

  it("are not for search engines", () => {
    for (const name of ["confirm-email", "reset-password"]) expect(page(name), name).toContain("robots: { index: false }");
  });

  it("work also when email was switched off since: they never ask whether it is on", () => {
    for (const name of ["confirm-email", "reset-password"]) expect(page(name), name).not.toContain("getEmailOffer");
  });
});

describe("“Forgot password?” with email switched on", () => {
  it(`offers a link by email first, then Telegram, then ${BRAND} support`, () => {
    const forgot = page("forgot-password");
    const email = forgot.indexOf("<ForgotForm");
    expect(email).toBeGreaterThan(-1);
    expect(forgot.indexOf("e.wayTelegramText")).toBeGreaterThan(email);
    expect(forgot.indexOf("e.wayStaffText")).toBeGreaterThan(forgot.indexOf("e.wayTelegramText"));
    for (const [messages, titles] of [
      [en, ["1. By email", "2. With Telegram", `3. With ${BRAND} support`]],
      [am, ["1. በኢሜይል", "2. በቴሌግራም", `3. በ${BRAND_AM} ድጋፍ`]],
    ] as const) {
      expect([messages.email.wayEmailTitle, messages.email.wayTelegramSecond, messages.email.wayStaffThird]).toEqual(titles);
    }
  });

  it("is the page it was while email is off", () => {
    const forgot = page("forgot-password");
    expect(forgot).toContain("const byEmail = offer.on && methods.email;");
    expect(forgot).toMatch(/\{byEmail \? \(\s*<section aria-labelledby="way-email"/);
    for (const [on, off] of [
      ["forgotLeadEmail", "forgotLead"],
      ["wayTelegramSecond", "wayTelegramTitle"],
      ["wayStaffThird", "wayStaffTitle"],
    ]) {
      expect(forgot, off).toContain(`{byEmail ? e.${on} : e.${off}}`);
    }
    // Where Telegram is switched off it is no way, and nothing is said of it (D-200).
    expect(forgot).toMatch(/\{methods\.telegram \? <section aria-labelledby="way-telegram"/);
    // When the API cannot be asked, email counts as off.
    expect(read("lib", "session.ts")).toContain("return { on: false, reset_minutes: 0, confirm_hours: 0 };");
  });

  it("gives one answer whether or not an account has the address", () => {
    expect(en.email.linkAsked).toMatch(new RegExp(String.raw`^If ${A_BRAND} account has this address, and the address is confirmed, `));
    expect(am.email.linkAsked).toMatch(new RegExp(String.raw`^ይህ አድራሻ ያለው የ${BRAND_AM} መለያ ካለ፣ አድራሻውም ከተረጋገጠ፣ `));
    // The page has no words that would tell the two apart.
    const form = read("components", "EmailLinks.tsx");
    expect(form.slice(form.indexOf("export function ForgotForm"), form.indexOf("function onNewLink"))).not.toMatch(/not_found|no account|unknown/i);
  });

  it("asks “are you a person” for this purpose, by the name the API checks", () => {
    expect(api("core", "botcheck.py")).toContain('FORGOT_PASSWORD_ACTION = "forgot_password"');
    expect(read("components", "TurnstileWidget.tsx")).toContain('FORGOT_PASSWORD_ACTION = "forgot_password"');
    expect(read("components", "EmailLinks.tsx")).toContain("action={FORGOT_PASSWORD_ACTION}");
  });
});

describe("registering and the account page", () => {
  it("say a link comes by email only where this server sends email", () => {
    expect(read("components", "EmailForms.tsx")).toMatch(/\{emailOn \? <p[^>]*>\{e\.confirmNote\}<\/p> : <p[^>]*>\{telegram \? e\.notConfirmedNote : e\.notConfirmedNoteNoTelegram\}<\/p>\}/);
    expect(page("register")).toContain("emailOn={offer.on}");
    const account = page("account");
    expect(account).toContain("{offer.on ? e.confirmWhy : e.notConfirmedWhy}");
    expect(account).toContain("{offer.on && !me.email_confirmed ? <SendConfirmation");
    expect(account).toContain("{me.email_confirmed ? e.confirmed : e.notConfirmed}");
    // Whether it helps is the API's to say: never for MarkX staff, who would
    // wait for a link that does not come (tests/api/test_d122_email_links.py).
    expect(account).toContain("const emailRecovery = me.email_recovery === true;");
    expect(page("confirm-email")).toContain("recovers: me.email_recovery ?? false");
    expect(read("components", "EmailLinks.tsx")).toContain("{(done ?? account)?.recovers ? <p>{e.confirmDoneLead}</p> : null}");
  });

  it("promise nothing that may not come: no link to staff, and no email while there is no room", () => {
    // Before the address is confirmed the page cannot know who is staff.
    expect(en.email.confirmWhy).toContain("can only go to a confirmed address");
    expect(am.email.confirmWhy).toContain("ወደተረጋገጠ አድራሻ ብቻ ነው");
    expect(en.email.confirmNote).toContain("If none comes, ask for a new one on your account page.");
    expect(am.email.confirmNote).toContain("ካልደረሰዎት ከመለያ ገጽዎ አዲስ ይጠይቁ።");
  });

  it("ask for the first email in the language of the page", () => {
    expect(read("components", "EmailSettings.tsx")).toMatch(/"\/api\/v1\/me\/email", \{ body: \{[^}]*language: lang \}/);
    expect(page("account")).toContain("<AddEmailForm lang={lang}");
  });

  it("point to “Forgot password?” by email only once the address is confirmed", () => {
    const settings = read("components", "EmailSettings.tsx");
    expect(settings).toContain("{needsCurrent && !emailRecovery ? <p");
    expect(settings).toMatch(/\{needsCurrent && emailRecovery \? \([\s\S]*\/forgot-password`/);
  });

  it("keep the sign-in page as light as it was", () => {
    // The new parts are in a file of their own, which that page never loads.
    expect(read("app", "[lang]", "(shop)", "sign-in", "page.tsx")).not.toContain("EmailLinks");
    expect(read("components", "EmailForms.tsx")).not.toMatch(/from "\.\/EmailLinks"/);
    expect(JSON.stringify(signInWords(en.email))).not.toContain(en.email.linkAsked);
  });

  it("send staff who chose a new password by email to Telegram first, as after a password", () => {
    expect(read("app", "[lang]", "admin", "sign-in", "page.tsx")).toContain('me?.sign_in_method === "email_link"');
  });
});

describe("the words", () => {
  const NEW = [...new Set([forgotWords, resetWords, confirmWords].flatMap((pick) => Object.keys(pick(en.email))))] as (keyof typeof en.email)[];
  const ALSO = [
    "forgotLeadEmail", "wayEmailTitle", "wayEmailText", "wayTelegramSecond", "wayStaffThird", "resetTitle", "confirmTitle",
    "confirmed", "confirmWhy", "sendConfirm", "confirmSent", "confirmNote", "changeForgotEmail",
  ] as const;

  it("are there in both languages, with no English left in the Amharic", () => {
    for (const key of [...NEW, ...ALSO]) {
      expect(en.email[key], key).toBeTruthy();
      expect(am.email[key], key).toMatch(ETHIOPIC);
      // Apart from a placeholder's name and the folder most mail programs call "spam".
      expect(am.email[key].replace(/\{\w+\}|\(spam\)/g, ""), key).not.toMatch(/[A-Za-z]{2,}/);
    }
    expect(registerWords(en.email).confirmNote).toBe(en.email.confirmNote);
  });

  it("say how long a link works, as the API says it", () => {
    const offer = openapi.components.schemas.EmailOfferOut.properties;
    expect(Object.keys(offer).sort()).toEqual(["confirm_hours", "on", "reset_minutes"]);
    for (const messages of [en, am]) {
      expect(fill(messages.email.linkAsked, { minutes: 45 })).toContain("45");
      expect(fill(messages.email.wayEmailText, { minutes: 45 })).toContain("45");
      expect(fill(messages.email.confirmSent, { hours: 12 })).toContain("12");
    }
  });

  it("tell people to look in the spam folder too", () => {
    for (const messages of [en, am]) for (const key of ["linkAsked", "confirmSent"] as const) expect(messages.email[key]).toContain("spam");
  });

  it("answer every refusal of the email routes, in both languages", () => {
    const codes = ["email_sending_off", "email_requests_paused", "email_address_paused", "email_unavailable_now", "email_already_confirmed", "email_link_invalid"] as const;
    const links = api("accounts", "email_links.py");
    for (const code of codes) {
      expect(links, code).toContain(`"${code}"`);
      for (const messages of [en, am]) {
        const said = emailProblem(messages, { error: { code, message: "", details: { retry_after_seconds: 7200 } } });
        expect(said, code).toBe(messages.apiErrors[code]);
        expect(said, code).not.toBe(messages.apiErrors.unknown);
      }
      expect(am.apiErrors[code], code).toMatch(ETHIOPIC);
    }
  });

  it("name no other way where there is none: an address is confirmed by email only", () => {
    for (const code of ["email_requests_paused", "email_unavailable_now"] as const) {
      expect(en.apiErrors[code]).toMatch(/Try again later\.$/);
      expect(am.apiErrors[code]).toMatch(/ቆይተው እንደገና ይሞክሩ።$/);
    }
  });

  it("no longer name one reason for the wait before Telegram, since a link by email causes it too", () => {
    for (const messages of [en, am]) {
      for (const words of [messages.auth.telegram.refused_recently_recovered, messages.apiErrors.telegram_connect_waiting, messages.account.telegramWaitUntil]) {
        expect(words).not.toMatch(new RegExp(String.raw`code from ${BRAND} support|ድጋፍ ኮድ`));
      }
    }
    expect(en.account.telegramWaitUntil).toContain("{time}");
  });
});

describe("a form that asks for a secret", () => {
  it("never puts it into the address, also when it is sent before the page's scripts run", () => {
    // Without a method the browser itself sends a form as "?password=…".
    const files = readdirSync(src, { recursive: true, encoding: "utf8" }).filter((name) => name.endsWith(".tsx"));
    // Or hold the field of `AskAgain`, inside their own form and not in one of its own (D-190).
    const askingAgain = (source: string) => [...source.matchAll(/<(?:AskAgain|MoneyProof)\b(?:(?!\/>)[\s\S])*?\/>/g)].some(([one]) => !/ own\b/.test(one));
    const asking = files.filter((name) => !name.endsWith("MoneyProof.tsx") && (/type="password"|one-time-code/.test(read(name)) || askingAgain(read(name))));
    expect(asking.length).toBeGreaterThanOrEqual(8);
    // A form of the Seller centre stands in the shape that all of them share (D-156).
    const shape = join("components", "seller", "SellerForm.tsx");
    const holding = asking.map((name) => (/<SellerForm\b/.test(read(name)) && !/<form\b/.test(read(name)) ? shape : name));
    expect(holding).toContain(shape);
    for (const name of [...holding, join("components", "EmailLinks.tsx")]) {
      const forms = read(name).match(/<form\b[\s\S]{0,200}?onSubmit/g) ?? [];
      expect(forms.length, name).toBeGreaterThan(0);
      for (const form of forms) expect(form, name).toContain('method="post"');
    }
    // And the code the buyer says at the door, on the shop's own order page.
    const handover = read("components", "SellerOrderActions.tsx").match(/<form\b(?:(?!<form\b)[\s\S])*?name="code"/)?.[0];
    expect(handover).toContain('method="post"');
  });
});
