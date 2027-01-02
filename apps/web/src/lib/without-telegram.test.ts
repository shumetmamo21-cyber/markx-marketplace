// Where Telegram is switched off, no page and no message sends people there (D-200): the messages have a
// second wording for that, under the same names.
import { describe, expect, it } from "vitest";

import am from "../../messages/am.json";
import en from "../../messages/en.json";
import { helpAnswers } from "./guide";
import type { Messages } from "./i18n";
import { withoutTelegram } from "./without-telegram";

type Texts = { [key: string]: string | Texts };
const flat = (of: unknown, at = ""): Record<string, string> =>
  typeof of === "string" ? { [at]: of } : Object.assign({}, ...Object.entries(of as Texts).map(([key, value]) => flat(value, at ? `${at}.${key}` : key)));
const TELEGRAM = /telegram|ቴሌግራም|t\.me|\/(?:stock|offers|away)\b/i;

// What is only drawn where Telegram is there, or about a Telegram account that somebody has.
const ONLY_WITH_TELEGRAM = [
  /^withoutTelegram\./, /^telegram/, /^auth\./, /^account\.telegram/, /^account\.recoveryWarning/, /^keep\./, /^reach\./, /^staffKeys\./, /^invitation\./, /^invited\./,
  // Staff see who is reached how, and whose bot it is.
  /^admin\.(?!toCall(?:Lead|Away))/, /^forShops\.opensTelegram$/,
  /^notifications\.auth_/, /^apiErrors\.(?:telegram|staff_|recovery_through|kept_(?!email))/, /^email\.(?:continue|way|with|change|telegram|register|staffNeed)/, /^help\.(?:telegram|lost)/, /^launch\./, /^reading\./,
  /^lostOrder\.telegram/, /^firstSteps\.telegram$/, /^applying\.nextConnect$/, /^riderLink\.byTelegram$/, /^orders\.anyPhone$/, /^seller\.(?:telegram|priceListBot)/,
  // Said to whoever hears of the news in Telegram (D-203).
  /^phone\.telegram(?:First|Shop)$/,
  // One's own channel, and sharing with one's own app: MarkX's bot is no part of it.
  /^share\./, /^seller\.(?:storeTelegram|priceList)/,
];

describe.each([["en", en], ["am", am]] as const)("Telegram switched off (%s)", (lang, messages) => {
  const usual = messages as unknown as Messages;
  const off = withoutTelegram(usual);

  it("has a second wording for every text that would send somebody there, and none of these names it", () => {
    const left = Object.entries(flat(off)).filter(([key, text]) => TELEGRAM.test(text) && !ONLY_WITH_TELEGRAM.some((one) => one.test(key)));
    expect(left).toEqual([]);
    for (const [key, text] of Object.entries(flat(messages.withoutTelegram))) expect(text, key).not.toMatch(TELEGRAM);
  });

  it("changes only texts that name it, or that count the ways beside it, and invents no name", () => {
    const before = flat(usual);
    for (const [key, text] of Object.entries(flat(messages.withoutTelegram))) {
      expect(before[key], key).toBeTruthy();
      expect(before[key], key).not.toBe(text);
      // The same numbers and names are filled in.
      if (text) expect([...text.matchAll(/\{\w+\}/g)].map(String).sort(), key).toEqual([...before[key]!.matchAll(/\{\w+\}/g)].map(String).sort());
    }
  });

  it("leaves everything else as it is", () => {
    const [before, now, changed] = [flat(usual), flat(off), flat(messages.withoutTelegram)];
    expect(Object.keys(now)).toEqual(Object.keys(before));
    for (const key of Object.keys(before)) if (!(key in changed)) expect(now[key]).toBe(before[key]);
  });

  it("says nothing in Help of signing in with it, or of one that was lost", () => {
    const rules = { guests_may_order: true, guest_open_orders: 1, price_warning_days: [], response_window_minutes: 60, after_opening_minutes: 60, telegram_removal_days: 7 } as never;
    const ids = (t: Messages) => helpAnswers(t, lang, rules).map((answer) => answer.id);
    expect(ids(usual)).toContain("telegram");
    expect(ids(off)).not.toContain("telegram");
    expect(ids(off)).not.toContain("lost-telegram");
    expect(JSON.stringify(helpAnswers(off, lang, rules))).not.toMatch(TELEGRAM);
  });
});
