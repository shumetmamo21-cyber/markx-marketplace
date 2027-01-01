// D-211: what the API says of a field has its words at that field. The API names the field and what is wrong
// with it (`apps/api/markx/core/at_the_field.py`); the website has the words for both.
import { readFileSync } from "node:fs";
import { expect, it } from "vitest";

import am from "../../messages/am.json";
import en from "../../messages/en.json";
import { fieldWords, SAID } from "./at-the-field-words";
import type { Messages } from "./i18n";

const API = readFileSync(new URL("../../../api/markx/core/at_the_field.py", import.meta.url), "utf8");

it("knows each refusal that the API gives a field to, and no other", () => {
  const table = /_BY_FIELD: Final = """\n([^"]*)"""/.exec(API)![1]!;
  const codes = table.trim().split("\n").flatMap((line) => line.split(": ")[1]!.split(" "));
  expect(codes.length).toBeGreaterThan(40);
  expect([...SAID].sort()).toEqual(codes.sort());
});

it("has words in both languages for each, and for each kind of mistake that the API tells apart", () => {
  const kinds = new Set([...API.matchAll(/^ {4}"[a-z_]+": \("([a-z_]+)"/gm)].map(([, kind]) => kind!));
  expect(kinds.size).toBeGreaterThan(5);
  for (const t of [am, en] as unknown as Messages[]) {
    const words = fieldWords(t);
    for (const kind of [...kinds, "other", "phone", "email", "tick"]) expect(words.kinds[kind as keyof typeof words.kinds], kind).toBeTruthy();
    for (const code of SAID) expect(words.said[code], code).toBeTruthy();
  }
});

it("leaves alone what only asks who it is: that is a question, and no mistake in a field", () => {
  const asks = readFileSync(new URL("../components/AskAgain.tsx", import.meta.url), "utf8");
  const codes = [.../const ASKS[^{]*\{([^}]*)\}/.exec(asks)![1]!.matchAll(/(\w+):/g)].map(([, code]) => code!);
  expect(codes).toContain("account_password_required");
  for (const code of codes) expect(SAID as readonly string[], code).not.toContain(code);
});
