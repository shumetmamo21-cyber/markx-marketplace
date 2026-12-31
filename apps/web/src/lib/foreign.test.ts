import { describe, expect, it } from "vitest";

import { FORGET_START_UP, ledByAnotherSite } from "./foreign";

const at = (hash: string, framed = false) => {
  const said: string[] = [];
  const w = { location: { pathname: "/en/tg", search: "?to=x", hash }, history: { replaceState: (_: unknown, __: string, to: string) => said.push(to) } } as Record<string, unknown>;
  w.parent = framed ? {} : w;
  new Function("window", FORGET_START_UP)(w);
  return said;
};

describe("a page to which another site led", () => {
  it("is told from one that Telegram or a person opened", () => {
    expect(["cross-site", "same-site"].map(ledByAnotherSite)).toEqual([true, true]);
    expect(["none", "same-origin", null].map(ledByAnotherSite)).toEqual([false, false, false]);
  });
  it("throws the start-up data away, and nothing else", () => {
    expect(at("#tgWebAppData=query&tgWebAppVersion=8.0")).toEqual(["/en/tg?to=x"]);
    expect(at("#questions")).toEqual([]);
    // Telegram's own site shows the entry inside its page. There the data is used for nothing.
    expect(at("#tgWebAppData=query", true)).toEqual([]);
  });
});
