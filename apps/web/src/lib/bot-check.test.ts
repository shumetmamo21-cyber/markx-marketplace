import { describe, expect, it } from "vitest";

import { turnstileSiteKey } from "./bot-check";

describe("turnstileSiteKey (D-085, D-111)", () => {
  it("gives the widget the site key while the check is on", () => {
    expect(turnstileSiteKey({ MARKX_TURNSTILE_SITE_KEY: "0x4AAAA-test-only" })).toBe("0x4AAAA-test-only");
    expect(
      turnstileSiteKey({ MARKX_BOT_CHECK_PROVIDER: "turnstile", MARKX_TURNSTILE_SITE_KEY: "0x4AAAA-test-only" }),
    ).toBe("0x4AAAA-test-only");
  });

  it("shows no widget when no key is set", () => {
    expect(turnstileSiteKey({})).toBeUndefined();
    expect(turnstileSiteKey({ MARKX_TURNSTILE_SITE_KEY: "" })).toBeUndefined();
  });

  it("shows no widget while the check is switched off, even with a key set", () => {
    expect(turnstileSiteKey({ MARKX_BOT_CHECK_PROVIDER: "off", MARKX_TURNSTILE_SITE_KEY: "0x4AAAA-test-only" })).toBeUndefined();
    expect(turnstileSiteKey({ MARKX_BOT_CHECK_PROVIDER: " off ", MARKX_TURNSTILE_SITE_KEY: "0x4AAAA-test-only" })).toBeUndefined();
  });
});
