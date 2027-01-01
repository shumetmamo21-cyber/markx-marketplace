import { readFileSync } from "node:fs";
import { join } from "node:path";

import { describe, expect, it } from "vitest";

import am from "../../messages/am.json";
import en from "../../messages/en.json";
import { afterPress, choicesOf, COLOURS, inOrder, keyOf, LETTERS, NO_SIZES, NUMBERS, type Sizes, sizesKept, sizesOf, sizesRequest, withWord, wordsToChoose, WORD_MAX, CHOICES_MAX } from "./sizes";

const python = readFileSync(join(__dirname, "../../../api/markx/catalog/choices.py"), "utf8");
const shoes: Sizes = { ...NO_SIZES, on: true, words: { size: ["41", "42"], colour: ["black", "red"], own: [] }, kinds: ["size", "colour"] };

describe("the sizes and colours of a product (D-209)", () => {
  it("has the API's own colours, sizes and limits, each colour called the same on both sides", () => {
    const colours = [...python.matchAll(/^ {4}"([a-z]+)": \{"en": "([^"]+)", "am": "([^"]+)"\},$/gm)].map(([, code, english, amharic]) => [code, english, amharic]);
    expect(colours.map(([code]) => code)).toEqual([...COLOURS]);
    for (const [code, english, amharic] of colours) {
      expect([en.sizes[`colour_${code}` as "colour_red"], am.sizes[`colour_${code}` as "colour_red"]]).toEqual([english, amharic]);
    }
    expect(python).toContain(`LETTERS = (${LETTERS.map((one) => `"${one}"`).join(", ")})`);
    expect(python).toContain(`range(${NUMBERS[0]}, ${Number(NUMBERS.at(-1)) + 1})`);
    expect(python).toContain(`CHOICES_MAX = ${CHOICES_MAX}\n`);
    expect(python).toContain(`WORD_MAX = ${WORD_MAX}\n`);
  });

  it("makes each size in each colour, and sends only those that have a number", () => {
    expect(choicesOf(shoes)).toEqual([["41", "black"], ["41", "red"], ["42", "black"], ["42", "red"]]);
    const sizes = { ...shoes, counts: { [keyOf(["41", "black"])]: "2", [keyOf(["42", "red"])]: "0", [keyOf(["42", "black"])]: " " }, prices: { [keyOf(["42", "red"])]: "1,500" } };
    expect(sizesRequest(sizes, false)).toEqual({
      differs_in: [{ kind: "size" }, { kind: "colour" }],
      choices: [{ words: ["41", "black"], quantity: 2, price_santim: null }, { words: ["42", "red"], quantity: 0, price_santim: 150_000 }],
    });
    // Made to order nobody counts them, and each can be had.
    expect(sizesRequest(sizes, true).choices.map((one) => one.quantity)).toEqual([null, null, null, null]);
    expect(sizesRequest({ ...sizes, on: false }, false)).toEqual({ differs_in: [], choices: [] });
    expect(choicesOf({ ...shoes, words: { ...shoes.words, colour: [] } })).toEqual([]);
  });

  it("takes a word once, and keeps the usual ones in their order", () => {
    expect(withWord(["XL"], " xl ")).toEqual(["XL"]);
    expect(withWord(["XL"], "  Dark   green ")).toEqual(["XL", "Dark green"]);
    expect(withWord([], "   ")).toEqual([]);
    expect(inOrder(["48", "XL", "36", "S"], [...LETTERS, ...NUMBERS])).toEqual(["S", "XL", "36", "48"]);
  });

  it("comes back from the phone and from a product that is there", () => {
    expect(sizesKept(JSON.stringify(shoes))).toEqual(shoes);
    for (const broken of [undefined, "", "{}", "null", "[1]", '{"on":true}']) expect(sizesKept(broken)).toBeNull();
    const choice = { offer_id: "a", label: "", on_hand: 3, reserved: 0, available: 3, on_the_way: 0 };
    const listing = {
      differs_in: [{ kind: "colour" as const, name: "ቀለም" }, { kind: "own" as const, name: "Litres" }],
      choices: [{ ...choice, words: ["ጥቁር", "5"], kept: ["black", "5"], own_price: true, price_santim: 99_950 }],
    };
    expect(sizesOf(listing)).toEqual({ on: true, kinds: ["colour", "own"], name: "Litres", words: { size: [], colour: ["black"], own: ["5"] }, counts: { [keyOf(["black", "5"])]: "3" }, prices: { [keyOf(["black", "5"])]: "999.5" } });
    expect(sizesOf(listing, false).counts).toEqual({});
  });

  it("shows what is gone, and lets the other choice go where nothing is left of the two", () => {
    const picks = [{ words: ["S", "Black"], there: true }, { words: ["S", "Red"], there: false }, { words: ["XL", "Red"], there: true }, { words: ["XXL", "Red"], there: false }];
    expect(wordsToChoose(picks, 0, [null, null])).toEqual([{ word: "S", there: true, gone: false }, { word: "XL", there: true, gone: false }, { word: "XXL", there: false, gone: true }]);
    expect(wordsToChoose(picks, 1, ["S", null])).toEqual([{ word: "Black", there: true, gone: false }, { word: "Red", there: false, gone: false }]);
    expect(afterPress(picks, ["S", null], 1, "Black")).toEqual(["S", "Black"]);
    expect(afterPress(picks, ["S", "Black"], 1, "Red")).toEqual([null, "Red"]);
  });
});
