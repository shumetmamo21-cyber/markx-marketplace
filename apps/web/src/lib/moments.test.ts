// A moment ("2026-12-22T06:00:54Z") and a calendar day ("2026-12-22") are
// both plain text to the type checker. `formatDate` writes a day, and shows
// anything else as it came; the day of a moment is `formatDay`'s (D-124).
import { readdirSync, readFileSync } from "node:fs";

import { describe, expect, it } from "vitest";

import { formatDay } from "./format";

const SRC = new URL("../", import.meta.url);
const files = (readdirSync(SRC, { recursive: true }) as string[]).filter((name) => /(?<!\.test)\.tsx?$/.test(name) && !name.endsWith("schema.d.ts"));

describe("the day of a moment", () => {
  it("is the day it was in Addis Ababa, in the reader's language, and never asked of the function that writes calendar days", () => {
    expect(formatDay("2026-12-21T20:59:59Z", "en")).toBe("21 Dec 2026");
    expect(formatDay("2026-12-21T21:00:00Z", "en")).toBe("22 Dec 2026");
    expect(formatDay("2026-12-22T06:00:54.681691Z", "am")).toBe("13 ታኅሣሥ 2019 (22 ዲሴም 2026)");

    const wrong = files.flatMap((name) => (readFileSync(new URL(name.split("/").map(encodeURIComponent).join("/"), SRC), "utf8").match(/\bformatDate\(\s*[\w.?!]*(?:_at|_until|_since|_by)\b/g) ?? [])
      // The day a shop promised is a calendar day.
      .filter((call) => !call.endsWith("ready_by")).map((call) => `${name}: ${call}`));
    expect(files.length).toBeGreaterThan(200);
    expect(wrong).toEqual([]);
  });
});
