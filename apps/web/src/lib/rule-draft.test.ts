import { beforeEach, describe, expect, it, vi } from "vitest";

import { forgetDrafts, RULE_DRAFT_KEY } from "./api/browser";
import { dropUnsaved, keepUnsaved, unsavedOf } from "./rule-draft";

const SAVED = { en: "# One", am: "# አንድ" };

describe("what was written for a rule and not saved", () => {
  const store = new Map<string, string>();
  beforeEach(() => {
    store.clear();
    vi.stubGlobal("localStorage", {
      getItem: (key: string) => store.get(key) ?? null,
      setItem: (key: string, value: string) => void store.set(key, value),
      removeItem: (key: string) => void store.delete(key),
    });
  });

  it("comes back, each text by itself, with the saved text it was written upon", () => {
    keepUnsaved("buyers", { en: "# Two", am: SAVED.am, revision: 3 });
    keepUnsaved("privacy", { en: "# Three", am: "", revision: 0 });
    expect(unsavedOf("buyers", SAVED)).toEqual({ en: "# Two", am: SAVED.am, revision: 3 });
    expect(unsavedOf("shops", SAVED)).toBeNull();
    dropUnsaved("buyers");
    expect(unsavedOf("buyers", SAVED)).toBeNull();
    expect(unsavedOf("privacy", SAVED)?.en).toBe("# Three");
  });

  it("is nothing once the same text is saved, though the answer was lost", () => {
    keepUnsaved("buyers", { ...SAVED, revision: 0 });
    expect(unsavedOf("buyers", SAVED)).toBeNull();
  });

  it("goes when somebody signs out", () => {
    keepUnsaved("buyers", { en: "x", am: "y", revision: 1 });
    forgetDrafts();
    expect(store.size).toBe(0);
  });

  it("does no harm where the phone keeps nothing, or something else stands there", () => {
    for (const odd of ["[1,{", "[]", "null", '{"buyers":{"en":4}}', '{"buyers":null}']) {
      store.set(RULE_DRAFT_KEY, odd);
      expect(unsavedOf("buyers", SAVED), odd).toBeNull();
    }
    vi.stubGlobal("localStorage", { getItem: () => { throw new Error("no"); }, setItem: () => { throw new Error("no"); }, removeItem: () => { throw new Error("no"); } });
    keepUnsaved("buyers", { en: "x", am: "y", revision: 1 });
    dropUnsaved("buyers");
    expect(unsavedOf("buyers", SAVED)).toBeNull();
  });
});
