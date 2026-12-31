// What the site lets a browser do on its pages (next.config.ts).
import { describe, expect, it } from "vitest";

import config from "../../next.config";
import { BRAND } from "@/lib/brand";

describe("the site's own rules for the browser", () => {
  it(`let ${BRAND}'s pages ask for the phone's place, for a shop's map point, and nobody else's (D-124)`, async () => {
    const [everywhere] = await config.headers!();
    const rule = everywhere!.headers.find(({ key }) => key === "Permissions-Policy")!.value.split(", ");
    expect(rule).toContain("geolocation=(self)");
    // The rest stays shut.
    expect(rule.filter((one) => !one.endsWith("=()"))).toEqual(["geolocation=(self)"]);
  });
});
