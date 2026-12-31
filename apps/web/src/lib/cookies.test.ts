// Each cookie is bound to exactly this one address (F-33, D-197).
import { readFileSync } from "node:fs";

import { afterEach, describe, expect, it, vi } from "vitest";

import { cookieLine, cookieName, isSecure, readCookie, rememberLanguage } from "./cookies";

afterEach(() => vi.unstubAllGlobals());

describe("the cookies of the website", () => {
  it("have a name over HTTPS that a browser takes from this address alone", () => {
    // `__Host-` is taken only with Secure and Path=/, and never with a Domain.
    const line = cookieLine("lang", "am", 60, true);
    expect(line).toBe("__Host-lang=am; Path=/; Max-Age=60; SameSite=Lax; Secure");
    expect(line).not.toMatch(/domain/i);
    expect(cookieLine("lang", "am", 60, false)).toBe("markx_lang=am; Path=/; Max-Age=60; SameSite=Lax");
    expect(isSecure({ MARKX_PUBLIC_ORIGIN: "https://abuvo.example" })).toBe(true);
    for (const env of [{}, { MARKX_PUBLIC_ORIGIN: "http://localhost:3000" }]) expect(isSecure(env)).toBe(false);
  });

  it("are read by that name only: one that another site has put there counts for nothing", () => {
    vi.stubGlobal("location", { protocol: "https:" });
    vi.stubGlobal("document", { cookie: "markx_csrf=planted; __Host-csrf=ours; other=1" });
    expect(readCookie("csrf")).toBe("ours");
    vi.stubGlobal("document", { cookie: "markx_csrf=planted" });
    expect(readCookie("csrf")).toBeUndefined();
    const page = { cookie: "" };
    vi.stubGlobal("document", page);
    rememberLanguage("en");
    expect(page.cookie).toBe("__Host-lang=en; Path=/; Max-Age=31536000; SameSite=Lax; Secure");
  });

  it("have the same names in the API", () => {
    const api = readFileSync("../api/markx/core/cookies.py", "utf8");
    expect(api).toContain('f"__Host-{cookie}" if get_config().cookie_secure else f"markx_{cookie}"');
    const base = /^Base = Literal\[([^\]]*)\]/m.exec(api)![1]!;
    for (const shared of ["session", "csrf", "cart"] as const) {
      expect(base).toContain(`"${shared}"`);
      expect(cookieName(shared, true)).toBe(`__Host-${shared}`);
    }
  });
});
