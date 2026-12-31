// A buyer without an account keeps the order and finds it again (D-167), without a browser. In a real
// one: e2e/keep-order.mjs.
import { readFileSync } from "node:fs";

import { createElement, type ReactElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it, vi } from "vitest";

import am from "../../messages/am.json";
import en from "../../messages/en.json";
import { orderLink } from "@/lib/guest-checkout";
import { helpAnswers } from "@/lib/guide";
import type { Messages } from "@/lib/i18n";
import { KEEP_ERRORS, keepErrors } from "@/lib/page-errors";

vi.mock("server-only", () => ({}));
let ways: object | undefined;
vi.mock("@/lib/api/server", () => ({ serverApi: async () => ({ GET: async () => (ways ? { data: ways, response: { status: 200 } } : { error: {}, response: { status: 500 } }) }) }));

import LostOrderPage from "../app/[lang]/(shop)/lost-order/page";
import { BRAND, SHORTS } from "@/lib/brand";

const both = [["en", en], ["am", am]] as unknown as ["en" | "am", Messages][];
const read = (path: string) => readFileSync(new URL(path, import.meta.url), "utf8");
const page = async (lang: "en" | "am") => renderToStaticMarkup(createElement("div", null, (await LostOrderPage({ params: Promise.resolve({ lang }), searchParams: Promise.resolve({}) } as never)) as ReactElement)).replaceAll("&#x27;", "'");

describe("“I lost my order”", () => {
  it.each(both)("has the ways this server has, and says what is left without them (%s)", async (lang, t) => {
    const l = t.lostOrder;
    // The letters of today's numbers, and of those from before a change of the name (D-196).
    const nowhere = l.nowhereText.replace("{letters}", SHORTS.map((short) => l.letters.replace("{short}", short)).join(l.or));
    expect(nowhere).toContain(`${SHORTS[0]}-`);
    ways = { telegram_link: "https://t.me/demo_bot?start=kept", email: true };
    const all = await page(lang);
    for (const words of [l.telegramText, l.emailText, nowhere, l.account]) expect(all).toContain(words);
    expect(all).toContain('href="https://t.me/demo_bot?start=kept"');
    ways = { telegram_link: null, email: false };
    const none = await page(lang);
    for (const words of [l.telegramText, l.emailText]) expect(none).not.toContain(words);
    expect(none).toContain(nowhere);
    // Nor when MarkX does not answer.
    ways = undefined;
    expect(await page(lang)).toContain(nowhere);
  });

  it.each(both)("stands in Help and beside the way for guests (%s)", (lang, t) => {
    const rules = { guests_may_order: true, guests_may_collect: false, guest_order_at_most_santim: 100, guest_open_orders: 1 };
    const answers = helpAnswers(t, lang, rules as never);
    expect(answers.find(({ id }) => id === "lost-order")?.lines).toEqual([t.help.lostOrderText]);
    expect(read("../app/[lang]/(shop)/sign-in/page.tsx")).toMatch(/checkout\/guest`\}[^\n]*\n[^\n]*lost-order`\}/);
  });
});

describe("“Keep your order”", () => {
  it("is loaded only once the order is placed", () => {
    // What a guest reads then comes with the last step, no sooner (D-187).
    expect(read("./GuestCheckout.tsx")).toMatch(/^import type \{ [^}]*PlacedOrder[^}]* \} from "\.\/PlacedOrder";$/m);
    expect(read("./GuestCheckout.tsx")).not.toMatch(/^import (?!type).*PlacedOrder|KeepOrder"/m);
    const source = read("./PlacedOrder.tsx");
    expect(source).toContain('import("./KeepOrder").then');
    expect(source).not.toMatch(/^import .*KeepOrder/m);
    // Where that does not come, the link and "Copy the link" stand there all the same.
    expect(source).toContain('data-guest-link=""');
    expect(source).toContain("{g.copyLink}");
  });

  it("takes the order's own link apart as the API reads it", () => {
    const id = "0193a7c2-0000-7000-8000-000000000001";
    const href = `/am/track/${id}?expires=1803477795&signature=${"A".repeat(43)}`;
    expect(orderLink(href, "MX-7K3F9Q")).toEqual({ id, expires: 1803477795, signature: "A".repeat(43), href, code: "MX-7K3F9Q" });
  });

  it("has words for each refusal it can get", () => {
    const code = read("../../../api/markx/kept/service.py");
    const own = [...code.matchAll(/"((?:kept|email)_[a-z_]+)",?\s/g)].map(([, one]) => one!).filter((one) => one in en.apiErrors && one !== "kept_link_invalid");
    expect(own).toEqual(expect.arrayContaining(["kept_email_corrected", "kept_order_over", "email_sending_off", "email_requests_paused"]));
    for (const one of own) expect(KEEP_ERRORS).toContain(one);
    for (const [, t] of both) expect(Object.values(keepErrors(t)).every(Boolean)).toBe(true);
  });

  it(`says no more that ${BRAND} cannot send the link again`, () => {
    expect(JSON.stringify(en)).not.toMatch(/cannot send it (?:to you )?again/);
    expect(JSON.stringify(am.guest) + am.orders.guestNote).not.toContain("እንደገና ሊልክ");
  });
});
