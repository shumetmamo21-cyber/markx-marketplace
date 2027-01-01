import { readFileSync } from "node:fs";

import { describe, expect, it } from "vitest";

import am from "../../messages/am.json";
import en from "../../messages/en.json";
import type { Messages } from "./i18n";
import { factWords, nextStep, PAGE_OF, sayWords } from "./launch";
import { STAFF_PAGES } from "./staff-next";

// The page "Before real customers" (D-162) has a word for everything the API can say there.
const api = readFileSync(new URL("../../../api/markx/admin/launch.py", import.meta.url), "utf8");
const said = [...api.slice(api.indexOf("WORDS: dict"), api.indexOf("NOTE_LENGTH")).matchAll(/"([a-z_]+)": (\d+),/g)].map((found) => ({ key: found[1]!, mark: Number(found[2]) }));
const facts = [...new Set([...api.matchAll(/Fact\(\s*"([a-z_]+)"/g)].map((found) => found[1]!)), "shops", "products"];
const languages = { en: en as unknown as Messages, am: am as unknown as Messages };
const fact = (key: string, yes: boolean | null, more: object = {}) => ({ key, yes, have: 3, of: 4, day: "2026-12-25", missing: [], ...more });

describe("before real customers", () => {
  it("knows what the API can say", () => {
    expect(said.map((one) => one.key)).toEqual(["legal", "lawyer", "secrets", "key", "monitor", "devices", "test_data", "wanted"]);
    expect(facts.sort()).toEqual(["alarms", "audit", "corrections", "corrections_in", "domain", "genuine", "google_sign_in", "neighbourhoods", "orders", "own_email", "person_check", "products", "read", "restore", "rules", "search_engines", "second_admin", "shops"]);
  });
  for (const [lang, t] of Object.entries(languages) as ["en" | "am", Messages][]) {
    it(`has a title for each mark, and words for each fact and each next step (${lang})`, () => {
      const words = t.launch as Record<string, string>;
      for (let number = 1; number <= 12; number += 1) expect(words[`mark_${number}`]).toBeTruthy();
      for (const key of facts) {
        for (const yes of [true, false, ...(key === "alarms" || key === "genuine" ? [null] : [])]) {
          const text = factWords(t, lang, fact(key, yes));
          expect(text, key).not.toBe(key);
          expect(text, key).not.toMatch(/[{}]/);
        }
      }
      for (const key of [...facts, ...said.map((one) => one.key)]) {
        const step = nextStep(t, lang, { number: 1, state: "not_done", next: key, facts: [], said: [] });
        expect(step.words, key).toBeTruthy();
        // One sentence.
        expect(step.words.match(/[.።](\s|$)/g), key).toHaveLength(1);
      }
      for (const { key } of said) expect(words[`say_${key}`]).toBeTruthy();
    });
  }
  it("says yes and no with different words, and numbers and days as they are", () => {
    const t = languages.en;
    for (const key of ["domain", "own_email", "genuine", "search_engines", "google_sign_in", "restore", "alarms", "person_check", "second_admin", "corrections", "corrections_in"]) {
      expect(factWords(t, "en", fact(key, true))).not.toBe(factWords(t, "en", fact(key, false)));
    }
    expect(factWords(t, "en", fact("restore", true))).toContain("25 Dec 2026");
    expect(factWords(t, "en", fact("rules", false, { have: 2, missing: ["privacy", "returns"] }))).toBe("2 of 4 rules are published. Missing: Privacy notice, Returns.");
    expect(factWords(t, "en", fact("read", false, { have: 1200, of: 3400 }))).toContain("1,200 of 3,400");
  });
  it("tells an alarm that was never tried from one that did not arrive", () => {
    const step = (yes: boolean | null) => nextStep(languages.en, "en", { number: 6, state: "not_known", next: "alarms", facts: [fact("alarms", yes)], said: [] }).words;
    expect(step(null)).not.toBe(step(false));
  });
  it("names the line that is missing at the domain, as it has to be written there (D-197)", () => {
    const line = "DMARC: _dmarc.abuvo.com TXT v=DMARC1; p=none";
    for (const [lang, t] of Object.entries(languages) as ["en" | "am", Messages][]) {
      expect(factWords(t, lang, fact("genuine", false, { missing: [line, "SPF: abuvo.com"] }))).toContain(lang === "am" ? `${line}፣ SPF` : `${line}, SPF`);
      const step = (yes: boolean | null) => nextStep(t, lang, { number: 2, state: "not_done", next: "genuine", facts: [fact("genuine", yes)], said: [] }).words;
      expect(step(null)).not.toBe(step(false));
    }
  });
  it("leads only to pages of the staff area, in the reader's language", () => {
    for (const [key, [path, label]] of Object.entries(PAGE_OF)) {
      expect(STAFF_PAGES.has(path.split("/")[0]!), key).toBe(true);
      expect(label(languages.am)).toBeTruthy();
      expect(nextStep(languages.am, "am", { number: 1, state: "not_done", next: key, facts: [], said: [] }).page!.href).toBe(`/am/admin/${path}`);
    }
    expect(nextStep(languages.en, "en", { number: 1, state: "not_known", next: "legal", facts: [], said: [] }).page).toBeNull();
  });
  it("sends the buttons only their own words", () => {
    const sent = sayWords(languages.en).launch;
    expect(Object.keys(sent)).toHaveLength(9);
    expect(Object.values(sent).every(Boolean)).toBe(true);
  });
});
