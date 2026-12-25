import { expect, test } from "vitest";

import am from "../../messages/am.json";
import en from "../../messages/en.json";
import { chapterIn, readerToken, readingWords, safeReaderLink, wrongWith } from "./reading";

test("what stands in curly brackets must still be there, and nothing new", () => {
  expect(wrongWith("{count} ዕቃዎች", "{count} እቃዎች")).toBeNull();
  expect(wrongWith("{count} ዕቃዎች", "እቃዎች፦ {count}")).toBeNull();
  expect(wrongWith("{count} ዕቃዎች", "እቃዎች")).toEqual({ kind: "missing", names: ["{count}"] });
  expect(wrongWith("{count} ዕቃዎች", "{ቁጥር} እቃዎች")).toEqual({ kind: "missing", names: ["{count}"] });
  expect(wrongWith("{a} እና {b}", "{a}፣ {a}")).toEqual({ kind: "missing", names: ["{b}"] });
  expect(wrongWith("ዕቃዎች", "{count} እቃዎች")).toEqual({ kind: "new", names: ["{count}"] });
  expect(wrongWith("{count} ዕቃዎች", "{count} } እቃዎች")).toEqual({ kind: "new", names: ["}"] });
  expect(wrongWith("{count} ዕቃዎች", "{count} እቃዎች {ቁጥር")).toEqual({ kind: "new", names: ["{ቁጥር"] });
});

test("a better text is another one, in Amharic letters", () => {
  expect(wrongWith("ጋሪ", " ጋሪ ")).toEqual({ kind: "same" });
  expect(wrongWith("ጋሪ", "ጋሪ\u200e")).toEqual({ kind: "same" });
  expect(wrongWith("ጋሪ", "cart")).toEqual({ kind: "notAmharic" });
  expect(wrongWith("ጋሪ", "")).toEqual({ kind: "notAmharic" });
  expect(wrongWith("ጋሪ", "ጋሪዎ")).toBeNull();
});

test("only a reader's link of this site is shown or read", () => {
  const token = "a1".repeat(32);
  expect(readerToken(`#${token}`)).toBe(token);
  expect(readerToken("#main")).toBeNull();
  expect(safeReaderLink(`https://markx.et/am/reading#${token}`, "https://markx.et")).toContain(token);
  expect(safeReaderLink(`https://else.where/am/reading#${token}`, "https://markx.et")).toBeNull();
  expect(safeReaderLink(`https://markx.et/am/admin#${token}`, "https://markx.et")).toBeNull();
  expect([chapterIn("7"), chapterIn("0"), chapterIn("x"), chapterIn(undefined), chapterIn(["1"])]).toEqual([7, null, null, null, null]);
});

test("every refusal of these pages has its own words", () => {
  for (const t of [am, en]) {
    const words = readingWords(t).apiErrors as Record<string, string | undefined>;
    for (const code of ["reading_link_ended", "reading_text_changed", "reading_same", "reading_not_amharic", "reading_correction_gone", "rate_limited", "unknown"]) expect(words[code]).toBeTruthy();
  }
});
