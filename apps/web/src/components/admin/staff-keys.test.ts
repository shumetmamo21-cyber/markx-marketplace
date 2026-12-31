// D-151: the pages on which staff change their own password and authenticator. Their words
// are held to the API's own code, only MarkX's own link and an authenticator's key are ever
// shown or opened, and the key says itself in three ways.
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";

import { createElement, type ReactElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { beforeEach, describe, expect, it, vi } from "vitest";

import am from "../../../messages/am.json";
import en from "../../../messages/en.json";
import { apiErrorText } from "@/lib/i18n";
import { lostWords, safeAuthenticatorLink, safeKeyAddress, STAFF_KEY_ERRORS, staffKeyErrors } from "@/lib/staff-key-words";
import { BRAND } from "@/lib/brand";

vi.mock("server-only", () => ({}));
vi.mock("next/navigation", async (original) => ({ ...(await original<object>()), useRouter: () => ({}), usePathname: () => "/en/admin/my-sign-in", useSearchParams: () => new URLSearchParams() }));
let me: { id: string; staff: object | null; phone?: string | null; email?: string; sign_in_method?: string } | null = null;
vi.mock("@/lib/session", () => ({ getMe: async () => me, getSignedIn: async () => me, getSignInMethods: async () => ({ telegram: true, staff_phone_password: true }) }));
vi.mock("@/lib/messages", () => ({ getMessages: async (lang: string) => (lang === "am" ? am : en) }));
const member = (over: object) => ({ id: "1", user_id: "u1", name: "Almaz", phone_last4: "0151", role: "support", is_active: true, locked_until: null, created_at: "2026-12-01T09:00:00Z", can_invite: false, ...over });
let staff: object[] = [];
vi.mock("@/lib/api/server", () => ({
  serverApi: async () => ({ GET: async (path: string) => ({ data: path === "/api/v1/admin/staff" ? staff : [], response: { status: 200 } }) }),
}));

const page = async (file: string, lang = "en", asked: Record<string, string> = {}) => {
  const Page = ((await import(/* @vite-ignore */ `../../app/[lang]/admin/${file}/page.tsx`)) as { default: (props: object) => Promise<ReactElement> }).default;
  return renderToStaticMarkup(createElement("div", null, await Page({ params: Promise.resolve({ lang }), searchParams: Promise.resolve(asked) })));
};
const read = (path: string) => readFileSync(fileURLToPath(new URL(`../../../../api/markx/${path}`, import.meta.url)), "utf8");
const part = (source: string, from: string, to: string) => {
  const start = source.indexOf(from);
  const end = source.indexOf(to, start);
  expect(start >= 0 && end > start, `${from} … ${to}`).toBe(true);
  return source.slice(start, end);
};

beforeEach(() => {
  me = { id: "me", staff: { role: "super_admin", capabilities: [] }, phone: "+251911000900" };
});

describe("staff's own keys", () => {
  it("come with every refusal their part of the API can give, and no others", () => {
    const admin = read("admin/service.py");
    const sources = [
      ...["teams/staff_keys.py", "accounts/deps.py", "accounts/proof.py", "core/http.py", "core/ratelimit.py", "core/errors.py", "core/turns/busy.py"].map(read),
      part(read("accounts/service.py"), "def _staff_failure", "def staff_sign_in("),
      part(admin, "def _staff(", "def invite_staff("),
      part(admin, "def make_authenticator_link", "def _end_open_staff_links"),
    ].join("\n");
    const given = Object.keys(en.apiErrors).filter((code) => sources.includes(`"${code}"`));
    expect(given).toEqual(expect.arrayContaining(["staff_password_same", "authenticator_link_ended", "authenticator_setup_ended", "staff_switched_off", "staff_locked", "staff_code_invalid"]));
    expect([...new Set([...given, "network_unavailable", "server_unavailable", "unknown"])].sort()).toEqual([...STAFF_KEY_ERRORS].sort());
  });

  it("read as they do everywhere, but for a wrong password or code: nobody typed a phone number here", () => {
    for (const messages of [en, am]) {
      const t = { apiErrors: staffKeyErrors(messages) };
      for (const code of STAFF_KEY_ERRORS) expect(apiErrorText(t, code), code).toBe(code === "staff_credentials_invalid" ? messages.staffKeys.wrong : messages.apiErrors[code]);
      expect(Object.values(lostWords(messages).staffKeys).every((words) => words.trim())).toBe(true);
    }
  });

  it("show only a link of this very site, and open only an authenticator's key", () => {
    const link = `https://markx.example/am/admin/new-authenticator#${"a1".repeat(32)}`;
    expect(safeAuthenticatorLink(link, "https://markx.example")).toBe(link);
    for (const other of [link.replace("markx.example", "evil.example"), link.slice(0, -1), link.replace("/admin/new-authenticator", "/invitation"), `javascript:${link}`, null, undefined]) {
      expect(safeAuthenticatorLink(other, "https://markx.example"), String(other)).toBeNull();
    }
    const key = `otpauth://totp/${BRAND}:%2B251911000900%202026-12-27?secret=EXAMPLEKEYNOTREALKEY&issuer=${BRAND}`;
    expect(safeKeyAddress(key)).toBe(key);
    for (const other of ["https://evil.example/totp/x?y", "javascript:alert(1)", "otpauth://hotp/x?secret=A", "otpauth://totp/x"]) expect(safeKeyAddress(other), other).toBeNull();
  });
});

describe("the pages", () => {
  it("“My sign-in” asks for what counts now, for both changes, in both languages", async () => {
    for (const [lang, t] of [["en", en], ["am", am]] as const) {
      const html = await page("(desk)/my-sign-in", lang);
      for (const words of [t.staffKeys.title, t.staffKeys.passwordTitle, t.staffKeys.authTitle, t.staffKeys.authLead]) expect(html).toContain(words);
      expect(html.match(/name="password"[^>]*autoComplete="current-password"|autoComplete="current-password"[^>]*name="password"/g)).toHaveLength(2);
      expect(html.match(/name="code"/g)).toHaveLength(2);
      // Typed twice: nobody can see it, and a slip would shut them out.
      expect(html.match(/autoComplete="new-password"/g)).toHaveLength(2);
      expect(html).not.toContain("data-new-key");
    }
  });

  it("“Staff” offers a link for each other member who is in use, and for nobody else", async () => {
    staff = [member({ id: "1" }), member({ id: "2", user_id: "me", name: "Myself" }), member({ id: "3", is_active: false }), member({ id: "4", can_invite: true })];
    expect((await page("(desk)/staff")).match(/data-lost=""/g)).toHaveLength(1);
  });

  it("the staff sign-in says who can help, to whoever has Telegram already and whoever has not", async () => {
    for (const who of [null, { id: "u1", staff: null, phone: "+251911990151", session_kind: "user" }]) {
      me = who;
      expect(await page("sign-in", "am")).toContain(am.staffKeys.signInHelp);
    }
  });

  it("the staff sign-in says which account is open and leads to another one, to everybody the same (D-160)", async () => {
    for (const [lang, t] of [["en", en], ["am", am]] as const) {
      const pages = [];
      // Somebody of the staff before the second step, and somebody else: MarkX says no difference.
      for (const more of [{}, { is_staff: true }, { name: "Almaz" }]) {
        me = { id: "u1", staff: null, phone: "+251911990151", ...more };
        pages.push(await page("sign-in", lang));
      }
      expect(new Set(pages).size).toBe(1);
      expect(pages[0]).toContain(t.staffKeys.openAccount.replace("{who}", "+251911990151"));
      expect(pages[0]).toContain(t.staffKeys.mustBeStaff);
      expect(pages[0]).toContain(t.staffKeys.another);
      expect(pages[0]!.indexOf(t.staffKeys.another)).toBeLessThan(pages[0]!.indexOf('name="password"'));
      // With an email address: no password is asked for, and the way is Telegram.
      me = { id: "u2", staff: null, phone: null, email: "somebody@example.com", sign_in_method: "password" };
      const html = await page("sign-in", lang);
      expect(html).toContain(t.staffKeys.openAccount.replace("{who}", "somebody@example.com"));
      expect(html).toContain(t.staffKeys.withTelegram);
      expect(html).not.toContain("<input");
    }
  });

  it("whoever comes from there signs in with Telegram and with nothing else", async () => {
    me = null;
    expect(await page("sign-in")).toContain('name="phone"'); // the backup of the staff, as before
    const html = await page("sign-in", "en", { way: "telegram" });
    expect(html).toContain("data-telegram-sign-in");
    expect(html).toContain(en.staffKeys.twoNumbers);
    expect(html).not.toContain("<input");
    expect(html).not.toContain("/en/sign-in?");
  });

  it("the link's page asks nobody for a password before it knows the link", async () => {
    for (const who of [null, { id: "u1", staff: null, phone: "+251911990151" }]) {
      me = who;
      const html = await page("new-authenticator");
      expect(html).toContain(en.staffKeys.pageTitle);
      expect(html).not.toContain("<input");
    }
  });
});
