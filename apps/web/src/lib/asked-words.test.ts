import { afterEach, describe, expect, it, vi } from "vitest";

import am from "../../messages/am.json";
import en from "../../messages/en.json";
import { forgetDrafts } from "./api/browser";
import { ASK_ERRORS, askedBefore, askTexts, forgetAsked, keepAsked } from "./asked-words";

// D-172: what somebody wrote for a shop is there again after signing in.

const NOW = 1_800_000_000_000;
const asked = { store: "alpha", question: "ሳጥኑ ተዘግቷል?", onlyForMe: true };

function tab() {
  const kept = new Map<string, string>();
  vi.stubGlobal("sessionStorage", { getItem: (key: string) => kept.get(key) ?? null, setItem: (key: string, value: string) => void kept.set(key, value), removeItem: (key: string) => void kept.delete(key) });
  return kept;
}

afterEach(() => vi.unstubAllGlobals());

describe("the words of a question", () => {
  it("are there again on the same product's page, and only there", () => {
    tab();
    keepAsked("galaxy-a16", asked, NOW);
    expect(askedBefore("galaxy-a16", NOW + 60_000)).toEqual(asked);
    expect(askedBefore("another", NOW + 60_000)).toBeNull();
    // Whoever uses the tab half an hour later finds nothing.
    expect(askedBefore("galaxy-a16", NOW + 31 * 60_000)).toBeNull();
    forgetAsked();
    expect(askedBefore("galaxy-a16", NOW + 60_000)).toBeNull();
  });
  it("are never needed: a tab that keeps nothing, or something else, shows an empty form", () => {
    const kept = tab();
    for (const broken of ["{", "null", "[]", '{"product":"galaxy-a16"}']) {
      kept.set("markx_asked", broken);
      expect(askedBefore("galaxy-a16", NOW), broken).toBeNull();
    }
    vi.stubGlobal("sessionStorage", undefined);
    expect(() => keepAsked("galaxy-a16", asked)).not.toThrow();
    expect(askedBefore("galaxy-a16")).toBeNull();
    expect(() => forgetAsked()).not.toThrow();
  });
  it("are gone once somebody signs out", () => {
    tab();
    vi.stubGlobal("localStorage", { removeItem: () => undefined });
    keepAsked("galaxy-a16", asked, NOW);
    forgetDrafts();
    expect(askedBefore("galaxy-a16", NOW)).toBeNull();
  });
  it("have every refusal in both languages", () => {
    for (const t of [en, am]) for (const code of ASK_ERRORS) expect(askTexts(t).apiErrors[code], code).toBeTruthy();
  });
});
