import { readdirSync, readFileSync } from "node:fs";

import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import am from "../../messages/am.json";
import en from "../../messages/en.json";
import { DRAFT_KEY, forgetDrafts } from "./api/browser";
import { listingRequest, startLike } from "./listing";
import { draftOf, dropArrived, dropDraft, dropOldDrafts, keepDraft, KEPT_FIELDS, KEPT_HOURS } from "./listing-draft";
import { corrected, given, langOf, writtenIn } from "./words-lang";
import { BRAND } from "@/lib/brand";

// A shop puts up its products in one sitting (D-147).

const NAME = "በእጅ የተሸመነ ጋቢ";

describe("the language of a shop's words", () => {
  it("is that of most of their letters, as the API decides it", () => {
    for (const [words, language] of [[NAME, "am"], ["Cotton gabi", "en"], ["ስልክ Samsung A15", "en"], ["አዲስ ሳምሰንግ ስልክ Galaxy A15", "am"], ["Habesha kemis (ሐበሻ ቀሚስ)", "en"], ["38", null], ["", null]] as const) {
      expect(writtenIn(words), words).toBe(language);
    }
  });
  it("is told only where it is not the page's", () => {
    expect([langOf(NAME, "am"), langOf(NAME, "en"), langOf("Gabi", "am"), langOf("Gabi", "en"), langOf("38", "am")]).toEqual([undefined, "am", "en", undefined, undefined]);
  });
  it("puts one text into the page's own field, whatever its letters, so that nothing old is left in the other", () => {
    for (const words of [NAME, "Samsung Galaxy A15"]) {
      expect(given(words, words, "am")).toEqual({ en: "", am: words });
      expect(given(words, words, "en")).toEqual({ en: words, am: "" });
    }
    for (const page of ["am", "en"] as const) expect(given("Gabi", NAME, page)).toEqual({ en: "Gabi", am: NAME });
  });
});

describe("correcting a product", () => {
  const one = (words: string) => ({ en: words, am: words });
  it(`sends the page's own field alone while there is one text for both languages: ${BRAND} sees whether it is a translation`, () => {
    expect(corrected(one(NAME), { en: "White gabi", am: "" }, "en")).toEqual({ en: "White gabi" });
    expect(corrected(one("Samsung A15"), { en: "", am: "Samsung A25" }, "am")).toEqual({ am: "Samsung A25" });
  });
  it("sends both when both have words, or had words of their own: an empty one is taken away", () => {
    expect(corrected(one(NAME), { en: "White gabi", am: "ነጭ ጋቢ" }, "en")).toEqual({ en: "White gabi", am: "ነጭ ጋቢ" });
    expect(corrected({ en: "Gabi", am: NAME }, { en: "", am: NAME }, "am")).toEqual({ en: "", am: NAME });
  });
});

describe("what was typed for a new product", () => {
  const NOW = Date.parse("2026-12-24T09:00:00Z");
  const HOUR = 3_600_000;
  let store: Map<string, string>;
  beforeEach(() => {
    store = new Map();
    vi.stubGlobal("localStorage", {
      getItem: (key: string) => store.get(key) ?? null,
      setItem: (key: string, value: string) => void store.set(key, value),
      removeItem: (key: string) => void store.delete(key),
    });
  });
  afterEach(() => vi.unstubAllGlobals());
  const draft = (title: string, like: string | null = null) => ({ like, key: "form-0123456789abcdef", sent: false, values: { title_am: title, price: "450" } });

  it("stands there again for that shop, for a day and no longer", () => {
    keepDraft("a", draft("ጋቢ"), NOW);
    keepDraft("b", draft("ነጠላ"), NOW + HOUR);
    expect(draftOf("a", null, NOW + 23 * HOUR)?.values).toEqual({ title_am: "ጋቢ", price: "450" });
    expect(draftOf("b", null, NOW + 23 * HOUR)?.values.title_am).toBe("ነጠላ");
    expect(draftOf("c", null, NOW + HOUR)).toBeNull();
    expect(KEPT_HOURS).toBe(24);
    expect(draftOf("a", null, NOW + 24 * HOUR)).toBeNull();
    // Not only unseen: off the phone.
    dropOldDrafts(NOW + 24 * HOUR);
    expect(store.get(DRAFT_KEY)).not.toContain("ጋቢ");
    dropOldDrafts(NOW + 25 * HOUR);
    expect(store.size).toBe(0);
  });

  it("goes when the product is published, for that shop alone, and all of it when somebody signs out", () => {
    keepDraft("a", draft("ጋቢ"), NOW);
    keepDraft("b", draft("ነጠላ"), NOW);
    dropDraft("a", NOW);
    expect([draftOf("a", null, NOW), draftOf("b", null, NOW)?.values.title_am]).toEqual([null, "ነጠላ"]);
    forgetDrafts();
    expect(store.size).toBe(0);
    const components = new URL("../components/", import.meta.url);
    const signOut = readdirSync(components, { recursive: true, encoding: "utf8" })
      .filter((file) => file.endsWith(".tsx"))
      .map((file) => readFileSync(new URL(file, components), "utf8"))
      .filter((code) => code.includes('"/api/v1/auth/sign-out'));
    expect(signOut).toHaveLength(3);
    for (const code of signOut) expect(code).toMatch(/\n\s+forgetKey\(\);\n\s+forgetDrafts\(\);\n/);
  });

  it("keeps the number of the form with it, so that what was sent is known again", () => {
    keepDraft("a", { ...draft("ጋቢ"), sent: true }, NOW);
    expect(draftOf("a", null, NOW)).toMatchObject({ key: "form-0123456789abcdef", sent: true });
    const form = readFileSync(new URL("../components/seller/ListingForm.tsx", import.meta.url), "utf8");
    // Written down before the product goes, and sent with it.
    expect(form).toMatch(/upload\.set\("idempotency_key", key\.current\);[\s\S]*?sent\.current = true;\n\s+keep\(element\);\n\s+const answer = await sendForm\(/);
  });

  it("lets go of what arrived, and of nothing else, when the shop opens it", () => {
    const [FIRST, NEXT, FRESH] = ["form-0123456789abcdef", "form-1111111111111111", "form-2222222222222222"];
    const was = { key: FIRST, values: { title_am: "ጋቢ", price: "450" } };
    keepDraft("a", { ...draft("ጋቢ"), sent: true }, NOW);
    dropArrived("a", was, FRESH, NOW);
    expect(draftOf("a", null, NOW)).toBeNull();
    // The next product stands in the form by now: it stays, with a number of its own.
    keepDraft("a", { ...draft("ነጠላ"), sent: true }, NOW);
    dropArrived("a", was, FRESH, NOW);
    expect(draftOf("a", null, NOW)).toMatchObject({ key: FRESH, sent: false, values: { title_am: "ነጠላ" } });
    // It has been sent already, and its answer was lost as well: its number must not change.
    keepDraft("a", { ...draft("ነጠላ"), key: NEXT, sent: true }, NOW);
    dropArrived("a", was, FRESH, NOW);
    expect(draftOf("a", null, NOW)).toMatchObject({ key: NEXT, sent: true });
  });

  it("does not take the place of a copy that is asked for", () => {
    keepDraft("a", draft("ጋቢ", "one"), NOW);
    expect(draftOf("a", "two", NOW)).toBeNull();
    expect(draftOf("a", "one", NOW)?.like).toBe("one");
    expect(draftOf("a", null, NOW)?.like).toBe("one");
  });

  it("is never the private link, a file, a photo or the yes to the list of things never sold", () => {
    const form = readFileSync(new URL("../components/seller/ListingForm.tsx", import.meta.url), "utf8") + readFileSync(new URL("../components/seller/PhotoPicker.tsx", import.meta.url), "utf8") + readFileSync(new URL("../components/seller/OfferDelivery.tsx", import.meta.url), "utf8") + readFileSync(new URL("../components/seller/SoldBy.tsx", import.meta.url), "utf8");
    const named = new Set([...form.matchAll(/ name="([a-z_]+)"/g)].map(([, name]) => name!));
    const left = [...named].filter((name) => !(KEPT_FIELDS as readonly string[]).includes(name));
    expect(left.sort()).toEqual(["banned", "digital_file", "digital_link", "photos"]);
  });

  it("does no harm on a phone that keeps nothing, or something that is not ours", () => {
    store.set(DRAFT_KEY, "[1,{");
    expect(draftOf("a", null, NOW)).toBeNull();
    store.set(DRAFT_KEY, JSON.stringify({ a: { at: NOW }, b: null, c: 4 }));
    expect(draftOf("a", null, NOW)).toBeNull();
    vi.stubGlobal("localStorage", { getItem: () => { throw new Error("no"); }, setItem: () => { throw new Error("full"); }, removeItem: () => { throw new Error("no"); } });
    expect(() => { keepDraft("a", draft("x"), NOW); dropDraft("a", NOW); forgetDrafts(); }).not.toThrow();
  });
});

describe("another product like this one", () => {
  const LISTING = {
    title_en: NAME, title_am: NAME, description_en: "Warm.", description_am: "ሞቅ ያለ።", category_id: "c-1", condition: "used", handmade: true, price_santim: 45050, unit: "piece",
    made_to_order_days: null, digital_delivery: null, digital_link: "https://private.example/x", on_hand: 7, available: 7,
    delivers_by_seller_rider: true, delivers_by_partner_courier: false, offers_shop_collection: false, own_town_only: false, warranty_months: 6,
  } as const;
  it("begins with its category, condition, words, price, delivery and warranty, and not with its pieces", () => {
    expect(startLike(LISTING, "am")).toEqual({
      selling: "carried", title_en: "", title_am: NAME, description_en: "Warm.", description_am: "ሞቅ ያለ።", category_id: "c-1", condition: "used",
      handmade: "on", price: "450.5", unit: "piece", sold: "stock", collection: "", rider: "on", courier: "", own_town_only: "", warranty_months: "6",
    });
  });
  it("keeps the days of one made to order, and never takes the private link of a digital one", () => {
    expect(startLike({ ...LISTING, made_to_order_days: 5 }, "am")).toMatchObject({ sold: "made_to_order", days: "5" });
    const digital = startLike({ ...LISTING, digital_delivery: "link" }, "am");
    expect(digital).toMatchObject({ selling: "digital", digital_kind: "link" });
    expect(JSON.stringify(digital)).not.toContain("private");
  });
  it("is sent in the one language it has", () => {
    const values: Record<string, string> = { ...startLike(LISTING, "am"), description_en: "", quantity: "2", banned: "on" };
    expect(listingRequest({ get: (name) => values[name] ?? null })).toMatchObject({ title_en: null, title_am: NAME, description_en: null, description_am: "ሞቅ ያለ።", quantity: 2 });
  });
});

describe("the words of the form", () => {
  it("name no language as the one that is needed", () => {
    for (const t of [en, am]) {
      expect(t.listings.titleHere).not.toMatch(/English|Amharic|እንግሊዝኛ|አማርኛ/);
      expect(Object.keys(t.firstSteps)).toEqual(Object.keys(en.firstSteps));
    }
    expect([en.listings.titleOther, am.listings.titleOther]).toEqual(["Title in Amharic", "ርዕስ በእንግሊዝኛ"]);
  });
});
