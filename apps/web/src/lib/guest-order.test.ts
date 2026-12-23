import { readdirSync, readFileSync } from "node:fs";

import { afterEach, describe, expect, it, vi } from "vitest";

import am from "../../messages/am.json";
import en from "../../messages/en.json";
import { forgetKey, keepKey, KEPT_MINUTES, keptKey } from "./guest-order";
import { fill } from "./i18n";

// D-128: a guest who loads the page again after ordering finds the order.

const source = (path: string) => readFileSync(new URL(path, import.meta.url), "utf8");
const tab = () => {
  const kept = new Map<string, string>();
  return { kept, window: { sessionStorage: { getItem: (key: string) => kept.get(key) ?? null, setItem: (key: string, value: string) => void kept.set(key, value), removeItem: (key: string) => void kept.delete(key) } } };
};

afterEach(() => vi.unstubAllGlobals());

describe("the key of a guest's last order", () => {
  it("stays in the tab until it is taken away, and nothing else is kept", () => {
    const one = tab();
    vi.stubGlobal("window", one.window);
    expect(keptKey()).toBeNull();
    keepKey("a-made-up-key-of-an-order");
    expect(keptKey()).toBe("a-made-up-key-of-an-order");
    expect([...one.kept.values()]).toEqual(["a-made-up-key-of-an-order"]);
    // Another tab of the same browser has a storage of its own.
    const other = tab();
    vi.stubGlobal("window", other.window);
    expect(keptKey()).toBeNull();
    vi.stubGlobal("window", one.window);
    forgetKey();
    expect(keptKey()).toBeNull();
    expect(one.kept.size).toBe(0);
  });

  it("is missed by nobody where a browser keeps nothing: the order is placed all the same", () => {
    vi.stubGlobal("window", { get sessionStorage(): never { throw new Error("refused"); } });
    expect(() => keepKey("a-made-up-key-of-an-order")).not.toThrow();
    expect(keptKey()).toBeNull();
    expect(() => forgetKey()).not.toThrow();
  });

  it("is kept in the tab alone, before the order is sent, and holds no link and nothing of the guest's", () => {
    expect(source("./guest-order.ts")).not.toContain("localStorage");
    const checkout = source("../components/GuestCheckout.tsx");
    expect(checkout.indexOf("keepKey(made.idempotency_key);")).toBeGreaterThan(0);
    expect(checkout.indexOf("keepKey(made.idempotency_key);")).toBeLessThan(checkout.indexOf('browserApi.POST("/api/v1/checkout/guest",'));
    expect(checkout.match(/keepKey\(/g)).toHaveLength(1);
  });

  it("is over when somebody signs out in this tab: a guest may have ordered here before them", () => {
    const components = new URL("../components/", import.meta.url);
    const signOut = readdirSync(components, { recursive: true, encoding: "utf8" })
      .filter((file) => file.endsWith(".tsx"))
      .map((file) => ({ file, code: readFileSync(new URL(file, components), "utf8") }))
      .filter(({ code }) => code.includes('"/api/v1/auth/sign-out'));
    expect(signOut.map(({ file }) => file).sort()).toEqual(["AccountForms.tsx", "SideMenu.tsx", "SignOutButton.tsx"]);
    // After the answer, not before it: a sign-out that did not arrive changes nothing.
    for (const { file, code } of signOut) expect(code.slice(code.indexOf('"/api/v1/auth/sign-out')), file).toMatch(/^[^}]*\{\}\);[\s\S]{0,260}?\n\s+forgetKey\(\);\n/);
  });

  it("is taken from this page, and the words do not promise more: a page that was opened stays in the browser's history", () => {
    expect(en.guest.removeLink).toBe("Remove it from this page");
    expect(en.guest.removed).toMatch(/^This page does not show the link any more\..*the browser's history still has it: delete it there too\.$/);
    expect(am.guest.removed).toContain("በአሳሹ ታሪክ (history)");
    for (const t of [en, am]) expect(t.guest.removed).not.toMatch(/phone|ስልክ/);
  });

  it("gives the link again for as long as the API says, and the page says how long (P-128-3)", () => {
    expect(source("../../../api/markx/orders/service.py")).toContain(`GUEST_LINK_AGAIN = timedelta(minutes=${KEPT_MINUTES})`);
    for (const t of [en, am]) expect(fill(t.guest.keptHere, { minutes: KEPT_MINUTES })).toContain(String(KEPT_MINUTES));
  });
});

