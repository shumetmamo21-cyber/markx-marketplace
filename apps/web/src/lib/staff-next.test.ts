// D-150: a button in Telegram or an email leads staff to its list also when they have to
// sign in first, and nothing else leads anywhere but to "Today".
import { existsSync, readdirSync } from "node:fs";

import { NextRequest } from "next/server";
import { createElement, type ReactElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { beforeEach, describe, expect, it, vi } from "vitest";

import en from "../../messages/en.json";
import { STAFF_PAGES, STAFF_PLACE_HEADER, staffNext, staffSignIn } from "./staff-next";

vi.mock("server-only", () => ({}));
let me: object | null = null;
let headers = new Headers();
vi.mock("@/lib/session", () => ({
  getMe: async () => me,
  getSignedIn: async () => me,
  getSignInMethods: async () => ({ telegram: true, staff_phone_password: true }),
}));
vi.mock("@/lib/messages", () => ({ getMessages: async () => en }));
vi.mock("next/headers", () => ({ headers: async () => headers }));
vi.mock("next/navigation", async (original) => ({
  ...(await original<object>()),
  useRouter: () => ({}),
  redirect: (to: string) => {
    throw new Error(`redirect ${to}`);
  },
}));
// The three ways in, each saying where it leads.
const leads = (props: { next?: string; home?: string }) => createElement("i", { "data-to": props.next ?? props.home });
vi.mock("@/components/admin/StaffSignInForm", () => ({ StaffSignInForm: leads }));
vi.mock("@/components/admin/StaffStepForm", () => ({ StaffStepForm: leads }));
vi.mock("@/components/TelegramSignIn", () => ({ TelegramSignIn: leads }));
vi.mock("@/components/SignOutButton", () => ({ SignOutButton: leads }));

const DESK = new URL("../app/%5Blang%5D/admin/(desk)/", import.meta.url);
const LIST = "/am/admin/asked-for?status=to_call";

describe("where staff stand after signing in", () => {
  it("knows every page of the staff area", () => {
    const folders = readdirSync(DESK, { withFileTypes: true }).filter((entry) => entry.isDirectory()).map(({ name }) => name);
    expect([...STAFF_PAGES].sort()).toEqual(folders.sort());
    expect(existsSync(new URL("page.tsx", DESK))).toBe(true);
  });

  it.each([LIST, "/en/admin/sellers", "/en/admin/bills?status=draft", "/am/admin/sellers/0193a7c2-0000-7000-8000-000000000001"])("is %s", (place) => {
    expect(staffNext(place, "en")).toBe(place);
  });

  it.each([
    "/en/admin/sign-in", "/en/admin/sign-in?next=/en/admin/orders", "/en/admin/no-such-page", "/en/admin", "/en/orders", "/en/cart", "/en/administration/orders",
    "/en/admin/../cart", "/en/admin/%2e%2e/cart", "/en/admin/orders/..%2f..%2fcart", "/fr/admin/orders", "//evil.example/en/admin/orders",
    "https://evil.example/en/admin/orders", "/\\evil.example/en/admin/orders", "javascript:alert(1)", "", undefined,
  ])("is “Today” for %j", (place) => {
    expect(staffNext(place, "am")).toBe("/am/admin");
  });

  it("is said by the proxy, whatever the visitor's own request says", async () => {
    const { proxy } = await import("../proxy");
    const answer = proxy(new NextRequest(`https://markx.example${LIST}`, { headers: { [STAFF_PLACE_HEADER]: "/en/admin/orders" } }));
    expect(answer.headers.get(`x-middleware-request-${STAFF_PLACE_HEADER}`)).toBe(LIST);
  });
});

describe("on the way there", () => {
  const signIn = async (next?: string) => {
    const Page = ((await import("../app/[lang]/admin/sign-in/page")) as unknown as { default: (props: object) => Promise<ReactElement> }).default;
    return renderToStaticMarkup(await Page({ params: Promise.resolve({ lang: "am" }), searchParams: Promise.resolve(next ? { next } : {}) }));
  };
  const to = (html: string) => [...html.matchAll(/data-to="([^"]+)"/g)].map(([, one]) => one!.replaceAll("&amp;", "&"));
  beforeEach(() => {
    me = null;
    headers = new Headers();
  });

  it("the staff area sends whoever is not signed in to the sign-in that knows the list", async () => {
    const Layout = ((await import("../app/[lang]/admin/(desk)/layout")) as unknown as { default: (props: object) => Promise<ReactElement> }).default;
    const open = () => Layout({ children: null, params: Promise.resolve({ lang: "am" }) });
    headers.set(STAFF_PLACE_HEADER, LIST);
    await expect(open()).rejects.toThrow(`redirect ${staffSignIn(LIST, "am")}`);
    headers = new Headers({ [STAFF_PLACE_HEADER]: "/am/admin" });
    await expect(open()).rejects.toThrow(/redirect \/am\/admin\/sign-in$/);
    // Without the proxy's word, "Today".
    headers = new Headers();
    await expect(open()).rejects.toThrow(/redirect \/am\/admin\/sign-in$/);
  });

  it("each step of the sign-in keeps the list, and the last one opens it", async () => {
    // Telegram comes back to this page for the second step; phone and password go on at once.
    expect(to(await signIn(LIST))).toEqual([staffSignIn(LIST, "am"), LIST]);
    me = { session_kind: "user", sign_in_method: "telegram", phone: "+251911000900" };
    // With another Telegram account, back to the very same place (D-160).
    const another = `${staffSignIn(LIST, "am")}&way=telegram`;
    expect(to(await signIn(LIST))).toEqual([another, LIST]);
    // Signed in with an email address: out, and back to the same.
    me = { session_kind: "user", sign_in_method: "password", email: "a@example.com" };
    expect(to(await signIn(LIST))).toEqual([another]);
    me = { session_kind: "staff", staff: { role: "support" } };
    await expect(signIn(LIST)).rejects.toThrow(`redirect ${LIST}`);
  });

  it("anything else leads to “Today”", async () => {
    expect(to(await signIn("https://evil.example/am/admin/orders"))).toEqual(["/am/admin/sign-in", "/am/admin"]);
    expect(to(await signIn("/am/account"))).toEqual(["/am/admin/sign-in", "/am/admin"]);
    expect(to(await signIn())).toEqual(["/am/admin/sign-in", "/am/admin"]);
  });
});
