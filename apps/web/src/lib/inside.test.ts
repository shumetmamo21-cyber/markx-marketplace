// The links that open MarkX inside Telegram, and where one leads (D-202).
import { readFileSync } from "node:fs";

import { afterEach, describe, expect, it, vi } from "vitest";

import { firstName, goesOnTo, insideLink, insidePage, readLaunch, whereItLeads } from "./inside";
import { shareLinks } from "./share";
import { knows, onAPhone, openOutside, post } from "./telegram-bridge";

const VARIANT = "0195f1c2-7a3b-7c4d-8e5f-0123456789ab";
const start = (link: string | null) => new URL(link!).searchParams.get("startapp");

describe("a link that opens MarkX inside Telegram", () => {
  it("leads to the page that it names, in its language", () => {
    expect(insideLink("the_bot", "am", "product", "tecno-spark-20")).toBe("https://t.me/the_bot?startapp=am_p_tecno-spark-20");
    expect(whereItLeads(start(insideLink("the_bot", "am", "product", "tecno-spark-20")))).toBe("/am/p/tecno-spark-20");
    expect(whereItLeads(start(insideLink("the_bot", "en", "store", "bole")))).toBe("/en/s/bole");
    // With the version, as the API writes it in a price list.
    expect(whereItLeads(`en_p_tecno-spark-20_${VARIANT.replaceAll("-", "")}`)).toBe(`/en/p/tecno-spark-20?variant=${VARIANT}`);
    for (const path of ["/en/account?show=security", "/am/orders/0195f1c2-7a3b-7c4d-8e5f-0123456789ab", "/am", "/am/search?q=ስልክ"]) expect(decodeURI(whereItLeads(start(insidePage("the_bot", path)))!)).toBe(path);
  });

  it("is none where Telegram would not take it, or the bot is not prepared", () => {
    expect(insideLink(null, "am", "product", "tecno")).toBeNull();
    expect(insideLink("the_bot", "am", "product", "a".repeat(520))).toBeNull();
    expect(insidePage("the_bot", "/somewhere")).toBeNull();
  });

  it("never leads off the site, nor round in a circle", () => {
    const packed = (text: string) => `en_x_${Buffer.from(text).toString("base64url")}`;
    for (const bad of ["", null, "en", "xx_p_a", "en_p_", "en_p_A", "en_p_a_b", "en_s_a/../b", "en_x_%", "https://evil.example", packed("/evil.example"), packed("\\evil.example"), packed("../../..//evil.example"), packed("tg?to=/en"), packed("tg"), "x".repeat(600)]) {
      expect(whereItLeads(bad), String(bad)).toBeNull();
    }
    for (const to of ["//evil.example", "https://evil.example", "/en/tg", "/en/tg?to=/en", "/en/../..//evil.example", "/api/v1/me", "javascript:alert(1)"]) expect(goesOnTo({ start: null, to }), to).toBe("/am");
  });

  it("goes on to what the link names, else to what a button asked for, else home in the visitor's language", () => {
    expect(goesOnTo({ start: "en_s_bole", to: "/am/orders" })).toBe("/en/s/bole");
    // Somebody's start-up data goes nowhere with it, neither in a link of the bot nor in one of a button.
    expect(goesOnTo({ start: null, to: "/en/help#tgWebAppData=query%3D1" })).toBe("/en/help");
    expect(goesOnTo({ start: `en_x_${Buffer.from("help#tgWebAppData=query%3D1").toString("base64url")}`, to: null })).toBe("/en/help");
    expect(goesOnTo({ start: "nonsense!", to: "/am/orders?a=1#b" })).toBe("/am/orders?a=1#b");
    expect(goesOnTo({ start: null, to: null, chosen: "en" })).toBe("/en");
    expect(goesOnTo({ start: null, to: null, chosen: "fr", language: "en" })).toBe("/en");
  });

  it("is the one that Telegram's share gets, and the usual link stands everywhere else", () => {
    const usual = shareLinks("https://site.example", "am", "store", "bole", "Bole");
    const inside = shareLinks("https://site.example", "am", "store", "bole", "Bole", "the_bot");
    expect([inside.page, inside.qr]).toEqual([usual.page, usual.qr]);
    expect(new URL(usual.telegram).searchParams.get("url")).toBe("https://site.example/am/s/bole");
    expect(new URL(inside.telegram).searchParams.get("url")).toBe("https://t.me/the_bot?startapp=am_s_bole");
  });

  it("is written in the API in the same way", () => {
    const api = readFileSync("../api/markx/inside/links.py", "utf8");
    expect(api).toContain('f"{language}_p_{slug}" + (f"_{variant.hex}" if variant else "")');
    expect(api).toContain('f"{language}_s_{slug}"');
    expect(api).toContain('f"{language}_x_{packed}"');
    expect(api).toContain("MOST = 512");
  });
});

describe("what Telegram puts behind the #", () => {
  it("is read once: the data, the app and what the link named", () => {
    const data = new URLSearchParams({ user: JSON.stringify({ id: 1, language_code: "en-GB" }), start_param: "en_s_bole", hash: "ab" }).toString();
    const launch = readLaunch(`#${new URLSearchParams({ tgWebAppData: data, tgWebAppVersion: "8.0", tgWebAppPlatform: "ios" })}`, "?tgWebAppStartParam=am_s_other");
    expect(launch).toEqual({ data, version: "8.0", platform: "ios", start: "en_s_bole", language: "en" });
    expect(readLaunch("", "?tgWebAppStartParam=am_s_x")).toBeNull();
    expect(readLaunch("#reviews", "")).toBeNull();
    expect(readLaunch("#tgWebAppData=user%3Dnonsense", "?tgWebAppStartParam=am_s_x")).toMatchObject({ start: "am_s_x", language: "am", version: "6.0" });
  });
});

describe("talking with Telegram's app", () => {
  afterEach(() => vi.unstubAllGlobals());
  const page = (cookie: string, more: object = {}) => {
    vi.stubGlobal("location", { protocol: "https:", href: "https://site.example/am" });
    vi.stubGlobal("document", { cookie });
    vi.stubGlobal("window", more);
  };

  it("knows from the version what the app can do", () => {
    page("__Host-in_tg=7.10-android");
    expect(["6.9", "7.7", "7.10"].map(knows)).toEqual([true, true, true]);
    expect(["7.11", "8.0"].map(knows)).toEqual([false, false]);
    expect(onAPhone()).toBe(true);
    page("__Host-in_tg=8.0-tdesktop");
    expect([knows("8.0"), onAPhone()]).toEqual([true, false]);
  });

  it("opens chats in Telegram, everything else in the browser, and nothing that is no page", () => {
    const told: [string, unknown][] = [];
    page("", { TelegramWebviewProxy: { postEvent: (event: string, data: string) => told.push([event, JSON.parse(data)]) } });
    openOutside("https://t.me/the_bot?startapp=am_s_bole");
    openOutside("/en/help");
    openOutside("javascript:alert(1)");
    expect(told).toEqual([["web_app_open_tg_link", { path_full: "/the_bot?startapp=am_s_bole" }], ["web_app_open_link", { url: "https://site.example/en/help" }]]);
  });

  it("tells nobody but Telegram's own site where it stands in a frame", () => {
    const parent = { postMessage: vi.fn() };
    page("", { parent });
    post("web_app_ready");
    expect(parent.postMessage).toHaveBeenCalledWith(JSON.stringify({ eventType: "web_app_ready", eventData: "" }), "https://web.telegram.org");
  });
});

describe("the pages that another site may show in a frame", () => {
  it("are one: the entry, and only in Telegram's own site", async () => {
    const { default: config } = await import("../../next.config");
    const rules = await config.headers!();
    const of = (path: string) => rules.filter(({ source }) => (source.startsWith("/((") ? new RegExp(`^${source}$`).test(path) : /^\/(am|en)\/tg$/.test(path)));
    for (const path of ["/am", "/en/account", "/am/checkout", "/en/tgx", "/en/tg/x", "/tg"]) {
      const [rule, ...more] = of(path);
      expect(more, path).toEqual([]);
      expect(rule!.headers.find(({ key }) => key === "X-Frame-Options")?.value, path).toBe("DENY");
      expect(rule!.headers.find(({ key }) => key === "Content-Security-Policy")!.value, path).toContain("frame-ancestors 'none'");
    }
    const [entry, ...more] = of("/en/tg");
    expect(more).toEqual([]);
    expect(entry!.headers.find(({ key }) => key === "X-Frame-Options")).toBeUndefined();
    expect(entry!.headers.find(({ key }) => key === "Content-Security-Policy")!.value).toMatch(/frame-ancestors https:\/\/web\.telegram\.org$/);
    // Everything else is as strict there as anywhere.
    const others = (rule: { headers: { key: string; value: string }[] }) => rule.headers.filter(({ key }) => key !== "X-Frame-Options" && key !== "Content-Security-Policy");
    expect(others(entry!)).toEqual(others(of("/am")[0]!));
  });
});

describe("the first name in the start-up data", () => {
  it("is only what is said, short, and nothing where there is none", () => {
    const data = (user: unknown) => new URLSearchParams({ user: typeof user === "string" ? user : JSON.stringify(user) }).toString();
    expect(firstName(data({ id: 1, first_name: " ሃና " }))).toBe("ሃና");
    expect(firstName(data({ id: 1, first_name: "x".repeat(500) }))).toHaveLength(40);
    for (const other of [data({ id: 1 }), data({ first_name: 7 }), data("{"), ""]) expect(firstName(other)).toBe("");
  });
});
