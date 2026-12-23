// D-126: the browser journeys' own measures. A journey that measures wrongly
// passes whatever the page does, and one that looks at a bad moment fails
// whatever the page does; neither tells the truth. These tests read the
// journeys (e2e/*.mjs) and run their shared accessibility check against a
// page that is played here.
import { readdirSync, readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";

import { describe, expect, it, vi } from "vitest";

const folder = new URL("../../e2e/", import.meta.url);
const journeys = readdirSync(fileURLToPath(folder))
  .filter((name) => name.endsWith(".mjs"))
  .map((name) => ({ name, source: readFileSync(fileURLToPath(new URL(name, folder)), "utf8") }));
const journey = (name: string) => journeys.find((one) => one.name === name)?.source ?? "";

describe("how a journey measures whether a page fits the phone", () => {
  // On an emulated phone a page that is too wide is shown smaller until all of
  // it fits, and `window.innerWidth` grows with it: `scrollWidth - innerWidth`
  // is 0 there whatever the page does. The width the page has to stand in is
  // `document.documentElement.clientWidth`.
  it("is never against the window's width, which grows with a page that is too wide", () => {
    const wrong = journeys.filter(({ source }) => /scrollWidth\s*-\s*window\.innerWidth/.test(source)).map(({ name }) => name);
    expect(wrong).toEqual([]);
  });

  it("is against the width the page has to stand in, in every journey that measures", () => {
    const measuring = journeys.filter(({ source }) => /scrollWidth\s*-/.test(source));
    // The seventeen journeys that measured when this was written; more may come.
    expect(measuring.length).toBeGreaterThanOrEqual(17);
    for (const { name, source } of measuring) {
      const measures = source.match(/scrollWidth\s*-\s*[\w.]+/g) ?? [];
      expect(measures, name).not.toEqual([]);
      for (const measure of measures) {
        expect(measure, name).toBe("scrollWidth - document.documentElement.clientWidth");
      }
    }
  });
});

describe("the key admin-queues sends with its order", () => {
  it("is one the API takes, whatever the clock says", () => {
    // The journey's run number is the clock's last six digits; written as a
    // plain number it had fewer than five digits once in a hundred runs, and
    // the key was then shorter than the API's sixteen characters.
    const made = /const orderKey = (`[^`]+`);/.exec(journey("admin-queues.mjs"))?.[1];
    expect(made, "admin-queues.mjs makes `orderKey`").toBeDefined();
    expect(journey("admin-queues.mjs")).toContain("idempotency_key: orderKey,");
    const key = new Function("run", `return ${made}`) as (run: number) => string;
    const schemas = readFileSync(fileURLToPath(new URL("../../../api/markx/orders/schemas.py", import.meta.url)), "utf8");
    const rule = /idempotency_key: Annotated\[str, StringConstraints\(pattern=r"(.+)"\)\]/.exec(schemas)?.[1];
    expect(rule, "the API's rule for an order's key").toBeDefined();
    for (const run of [0, 7, 99, 9_999, 10_000, 99_999, 100_000, 999_999]) {
      expect(key(run), `run ${run}`).toMatch(new RegExp(rule ?? "^$"));
    }
    expect(new Set([0, 1, 10, 999_999].map(key)).size).toBe(4);
  });
});

/** A page played here: `titledAfter` waits for the title are needed before it
 * has one (Infinity: it never has). Axe is played too: it finds what a page
 * without a title has wrong, "document-title", and nothing else. `gone` takes
 * the title away for axe's first look, after the wait saw it; `also` is
 * something else axe finds then; `takes` is how long each wait lasts, on a
 * clock that is played too. */
function played(titledAfter: number, { gone = false, also = "", takes = 0 } = {}) {
  const asked: string[] = [];
  let waits = 0;
  let looks = 0;
  const page = {
    asked,
    async waitForFunction(ready: () => boolean, _arg: unknown, options: { timeout: number }) {
      asked.push(`wait for ${String(ready).replace(/\s+/g, " ")} (${options.timeout} ms)`);
      waits += 1;
      if (takes) vi.setSystemTime(Date.now() + takes);
      if (waits < titledAfter) throw new Error("Timeout exceeded");
    },
    async addScriptTag() {
      asked.push("add axe");
    },
    async evaluate(inPage: unknown) {
      if (!String(inPage).includes("axe.run")) return true; // axe is on the page already
      asked.push("axe looks");
      looks += 1;
      const first = looks === 1;
      const missing = { id: "document-title", impact: "serious", help: "Documents must have <title> element to aid in navigation", nodes: [{ target: ["html"] }] };
      const other = { id: also, impact: "critical", help: "Images must have alternate text", nodes: [{ target: ["img"] }] };
      return {
        violations: [
          ...(waits < titledAfter || (gone && first) ? [missing] : []),
          ...(also && first ? [other] : []),
        ],
      };
    },
  };
  return page;
}

describe("the accessibility check of the journeys", () => {
  const load = async () => {
    const path = new URL("a11y.mjs", folder).href;
    const loaded = (await import(/* @vite-ignore */ path)) as { checkAccessibility: (page: unknown, label: string) => Promise<void> };
    return loaded.checkAccessibility;
  };

  it("waits for the page's title before it looks", async () => {
    // Next.js makes the title anew each time a page is read again; for a
    // moment there is none, and a check that looked just then failed.
    const check = await load();
    const page = played(1);
    await check(page, "a page read again");
    expect(page.asked[0]).toMatch(/^wait for .*document\.title !== ''.* \(10000 ms\)$/);
    expect(page.asked.at(-1)).toBe("axe looks");
  });

  it("looks once more when the title goes between the wait and the look", async () => {
    // The wait saw the title; a tenth of a second later the page was read
    // again and had none, and the check failed by chance all the same.
    const check = await load();
    const page = played(1, { gone: true });
    await check(page, "a page read again just then");
    expect(page.asked.filter((one) => one === "axe looks")).toHaveLength(2);
  });

  it("waits ten seconds at most in all, also when it looks once more", async () => {
    const check = await load();
    const waited = (page: { asked: string[] }) => page.asked.flatMap((one) => /\((\d+) ms\)$/.exec(one)?.[1] ?? []).map(Number);
    vi.useFakeTimers({ now: 0 });
    try {
      // The first wait took nine seconds: one is left for the second.
      const late = played(1, { gone: true, takes: 9_000 });
      await check(late, "a title that comes late and goes again");
      expect(waited(late)).toEqual([10_000, 1_000]);
      // All ten are gone: the second look follows at once, never "for ever" (0).
      const never = played(Infinity, { takes: 10_000 });
      await expect(check(never, "a page without a title")).rejects.toThrow(/document-title/);
      expect(waited(never)).toEqual([10_000, 1]);
    } finally {
      vi.useRealTimers();
    }
  });

  it("forgives nothing but the title when it looks once more", async () => {
    // What else the first look found stays, though the second does not see it.
    const check = await load();
    const page = played(1, { gone: true, also: "image-alt" });
    await expect(check(page, "a picture without words")).rejects.toThrow(/^accessibility, a picture without words:\n {2}image-alt \[critical\] x1: Images must have alternate text \(img\)$/);
    // And what it found is never thrown away for a title that is fine.
    const sound = played(1, { also: "image-alt" });
    await expect(check(sound, "a picture without words")).rejects.toThrow(/image-alt/);
    expect(sound.asked.filter((one) => one === "axe looks")).toHaveLength(1);
  });

  it("still fails a page whose title is missing for good, in axe's own words", async () => {
    const check = await load();
    const page = played(Infinity);
    await expect(check(page, "a page without a title")).rejects.toThrow(/accessibility, a page without a title:\n {2}document-title \[serious\]/);
    expect(page.asked.at(-1)).toBe("axe looks");
  });
});
