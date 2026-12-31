// The rider's page and the way its link is passed on (S-15, D-161).
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";

import { createElement, type ReactElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it, vi } from "vitest";

import am from "../../messages/am.json";
import en from "../../messages/en.json";
import { emailLink, putAway } from "./email-link";
import { fill } from "./i18n";
import { reasonText } from "./order-reason";
import { passOn, payWords, RIDER_ERRORS, RIDER_REASONS, safeRiderLink } from "./rider-words";
import { BRAND, BRAND_AM } from "@/lib/brand";

vi.mock("server-only", () => ({}));
vi.mock("next/navigation", async (original) => ({ ...(await original<object>()), useRouter: () => ({}), usePathname: () => "/am/rider", useSearchParams: () => new URLSearchParams() }));
vi.mock("@/lib/messages", () => ({ getMessages: async (lang: string) => (lang === "am" ? am : en) }));

const read = (path: string) => readFileSync(fileURLToPath(new URL(`../../../api/markx/${path}`, import.meta.url)), "utf8");
const TOKEN = "a1".repeat(32);
const URL_ = `https://markx.example/am/rider#${TOKEN}`;

describe("the rider's page", () => {
  it("comes with every refusal its part of the API can give, and no others", () => {
    const service = read("orders/service.py");
    const code = service.slice(service.indexOf("def confirm_delivery("), service.indexOf("def seller_confirm_delivery("));
    const sources = [read("rider/service.py").split("# -- the shop, and staff")[0]!, code, read("core/ratelimit.py"), read("core/errors.py"), read("core/http.py").includes("validation_failed") ? '"validation_failed"' : "", '"photo_file_missing" "gate_photo_not_available"'].join("\n");
    // "Dispatch it first" and a browser's own headers never meet somebody who has the link.
    const never = ["order_not_dispatched", "permission_denied", "not_authenticated"];
    const given = Object.keys(en.apiErrors).filter((one) => sources.includes(`"${one}"`) && !never.includes(one));
    expect([...new Set([...given, "network_unavailable", "server_unavailable", "unknown"])].sort()).toEqual([...RIDER_ERRORS].sort());
  });

  it("offers the four reasons of the API, and the order's pages have words for each", () => {
    const schema = read("rider/schemas.py");
    for (const reason of RIDER_REASONS) {
      expect(schema).toContain(`"${reason}"`);
      for (const t of [en, am]) {
        expect(t.rider[reason]).toBeTruthy();
        expect(reasonText(t, reason)).toBe(t.orders[`reason_${reason}`]);
      }
    }
  });

  it("asks search engines to stay away and shows nothing before it knows the link", async () => {
    const page = await import("../app/[lang]/rider/page");
    expect(page.metadata.robots).toEqual({ index: false, follow: false });
    const Page = page.default as unknown as (props: object) => Promise<ReactElement>;
    const html = renderToStaticMarkup(createElement("div", null, await Page({ params: Promise.resolve({ lang: "am" }) })));
    expect(html).toContain(am.rider.title);
    expect(html).not.toContain("<input");
    expect(html).not.toContain("tel:");
  });

  it("keeps the link in the tab and takes it out of the address", () => {
    const kept = new Map<string, string>();
    const tab = {
      location: { hash: `#${TOKEN}`, pathname: "/am/rider", search: "" },
      history: { replaceState: (_: unknown, __: string, url: string) => { tab.location.hash = url.includes("#") ? tab.location.hash : ""; } },
      sessionStorage: { getItem: (key: string) => kept.get(key) ?? null, setItem: (key: string, value: string) => void kept.set(key, value), removeItem: (key: string) => void kept.delete(key) },
    };
    expect(emailLink(tab, "rider")).toBe(TOKEN);
    putAway(tab, "rider");
    expect(tab.location.hash).toBe("");
    expect(emailLink(tab, "rider")).toBe(TOKEN);
    expect(emailLink(tab, "invitation")).toBeNull();
  });

  it("says to whom the money goes", () => {
    for (const t of [en, am]) {
      const words = (method: string | null) => payWords(t.rider, "Alpha", "ETB 100", method, "telebirr", "REF-1");
      expect(words("cash")).toBe(fill(t.rider.payCash, { amount: "ETB 100", shop: "Alpha" }));
      expect(words("telebirr")).toContain("REF-1");
      for (const method of ["cash", "telebirr", "bank_transfer", "ethqr", null]) {
        expect(words(method)).toContain("Alpha");
        expect(words(method)).toContain("ETB 100");
        expect(words(method)).not.toMatch(/[{}]/);
      }
    }
  });
});

describe("passing the link on", () => {
  it("opens the apps themselves, so that the link goes through no website", () => {
    const ways = passOn(`${BRAND_AM}፦ አንድ\n${BRAND}: one`, URL_, "+251911000001");
    expect(ways.telegram).toBe(`tg://msg_url?url=${encodeURIComponent(URL_)}&text=${encodeURIComponent(`${BRAND_AM}፦ አንድ\n${BRAND}: one`)}`);
    expect(ways.whatsapp.startsWith("whatsapp://send?phone=251911000001&text=")).toBe(true);
    expect(ways.sms).toBe(`sms:+251911000001?&body=${encodeURIComponent(`${BRAND_AM}፦ አንድ\n${URL_}`)}`);
    expect(passOn("a\nb", URL_, null).sms.startsWith("sms:?&body=")).toBe(true);
    expect(passOn("a\nb", URL_, null).whatsapp).not.toContain("phone=");
    for (const way of Object.values(ways)) expect(way).not.toMatch(/^https?:/);
  });

  it(`passes on ${BRAND}'s own link for a rider and nothing else`, () => {
    expect(safeRiderLink(URL_)).toBe(URL_);
    for (const other of [URL_.slice(0, -1), URL_.replace("/am/rider", "/am/invitation"), `javascript:${URL_}`, `${URL_}&x`, null, undefined]) expect(safeRiderLink(other), String(other)).toBeNull();
  });
});
