"use client";

import { useId, useState } from "react";

import { fill, type Messages } from "@/lib/i18n";
import { choicesOf, COLOURS, inOrder, isColour, type Kind, keyOf, KINDS, LETTERS, NUMBERS, type Sizes, WAYS_MAX, withWord, WORD_MAX } from "@/lib/sizes";
import { BUTTON_QUIET, CHOICE, FIELD } from "@/lib/ui";

import { BirrField, type BirrWords } from "../BirrField";

export type SizesWords = Messages["sizes"];
const USUAL: Record<Kind, readonly string[]> = { size: [...LETTERS, ...NUMBERS], colour: COLOURS, own: [] };
const TAP = "inline-flex min-h-12 cursor-pointer items-center gap-2 rounded-full border border-line bg-white px-4 py-1.5 text-sm font-semibold has-checked:border-highland has-checked:bg-highland has-checked:text-white has-focus-visible:outline-3";

/** The word of a colour in the language of the page; any other word as the shop wrote it. */
export const wordSaid = (kind: Kind, word: string, t: SizesWords) => (kind === "colour" && isColour(word) ? t[`colour_${word}`] : word);
export const choiceSaid = (kinds: readonly Kind[], words: readonly string[], t: SizesWords) => words.map((word, at) => wordSaid(kinds[at] ?? "own", word, t)).join(" · ");

// One question of the form for a product: does it come in several sizes or colours (D-209)? After a yes
// the usual ones are pressed, others are written, and each choice has its number of pieces. An empty
// number is a choice that the shop never has, such as white in 46.
export function SizesField({ value, onChange, madeToOrder, t, price }: { value: Sizes; onChange: (next: Sizes) => void; madeToOrder: boolean; t: SizesWords; price: BirrWords }) {
  const id = useId();
  const [all, setAll] = useState("");
  const set = (change: Partial<Sizes>) => onChange({ ...value, ...change });
  const choices = choicesOf(value);
  // The place of a choice in what is sent: one without a number is not in it.
  const sent = choices.filter((words) => madeToOrder || (value.counts[keyOf(words)] ?? "").trim() !== "").map(keyOf);
  const put = (kind: Kind, words: string[]) => set({ words: { ...value.words, [kind]: inOrder(words, USUAL[kind]) } });
  return (
    <fieldset className="space-y-3" data-sizes="" data-around="choices">
      <legend className="text-sm font-semibold">{t.ask}</legend>
      <div className="grid grid-cols-2 gap-2">
        {([false, true] as const).map((yes) => (
          <label key={String(yes)} className={CHOICE}>
            <input type="radio" name={`${id}-on`} checked={value.on === yes} onChange={() => set({ on: yes })} className="h-5 w-5" />
            {yes ? t.yes : t.no}
          </label>
        ))}
      </div>
      {value.on ? (
        <>
          <fieldset className="space-y-1">
            <legend className="text-sm font-semibold">{t.differs}</legend>
            {KINDS.map((kind) => {
              const chosen = value.kinds.includes(kind);
              return (
                <label key={kind} className="flex min-h-12 items-center gap-3">
                  <input
                    type="checkbox"
                    checked={chosen}
                    disabled={chosen ? value.kinds.length === 1 : value.kinds.length >= WAYS_MAX}
                    onChange={() => set({ kinds: KINDS.filter((one) => (one === kind ? !chosen : value.kinds.includes(one))) })}
                    className="h-5 w-5"
                  />
                  {t[kind]}
                </label>
              );
            })}
          </fieldset>
          {value.kinds.map((kind, at) => (
            <Words key={kind} last={at === value.kinds.length - 1} kind={kind} words={value.words[kind]} onChange={(words) => put(kind, words)} t={t}>
              {kind === "own" ? (
                <label className="block space-y-1">
                  <span className="text-sm font-semibold">{t.ownName}</span>
                  <input data-field="differs_in" value={value.name} required maxLength={WORD_MAX} onChange={(event) => set({ name: event.target.value })} className={FIELD} />
                </label>
              ) : null}
            </Words>
          ))}
          {choices.length ? (
            <fieldset className="space-y-2" data-counts="">
              <legend className="text-sm font-semibold">{madeToOrder ? t.prices : t.counts}</legend>
              {madeToOrder ? null : (
                <>
                  <p className="text-sm text-slate">{t.countsHint}</p>
                  {choices.length > 2 ? (
                    <div className="flex flex-wrap items-end gap-2">
                      <label className="min-w-0 flex-1 basis-40 space-y-1">
                        <span className="block text-sm">{t.all}</span>
                        <input type="number" min={0} step={1} inputMode="numeric" value={all} onChange={(event) => setAll(event.target.value)} className={FIELD} />
                      </label>
                      <button type="button" disabled={!all} onClick={() => set({ counts: Object.fromEntries(choices.map((words) => [keyOf(words), all])) })} className={BUTTON_QUIET}>{t.put}</button>
                    </div>
                  ) : null}
                </>
              )}
              <ul className="divide-y divide-line rounded-card border border-line">
                {choices.map((words) => {
                  const key = keyOf(words);
                  const said = choiceSaid(value.kinds, words, t);
                  return (
                    <li key={key} className="space-y-1 px-3 py-2">
                      <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
                        <span className="min-w-0 flex-1 basis-24 font-semibold wrap-anywhere">{said}</span>
                        {madeToOrder ? null : (
                          <input type="number" min={0} max={1_000_000} step={1} inputMode="numeric" aria-label={fill(t.countOf, { which: said })} data-field={`choices.${sent.indexOf(key)}.quantity`} value={value.counts[key] ?? ""} onChange={(event) => set({ counts: { ...value.counts, [key]: event.target.value } })} className="min-h-12 w-24 rounded-card border border-line bg-white px-3" />
                        )}
                      </div>
                      <details ref={value.prices[key] ? opened : undefined}>
                        <summary className="inline-flex min-h-12 cursor-pointer items-center text-sm font-semibold text-highland underline">{t.ownPrice}<span className="sr-only"> ({said})</span></summary>
                        <BirrField words={price} aria-label={fill(t.priceOf, { which: said })} data-field={`choices.${sent.indexOf(key)}.price_santim`} value={value.prices[key] ?? ""} onChange={(event) => set({ prices: { ...value.prices, [key]: event.target.value } })} className={FIELD} />
                      </details>
                    </li>
                  );
                })}
              </ul>
            </fieldset>
          ) : null}
        </>
      ) : null}
    </fieldset>
  );
}

/** A price that stands there is seen; the field does not close while one is writing it. */
const opened = (fold: HTMLDetailsElement | null) => {
  if (fold) fold.open = true;
};

/** The words of one way in which the product differs: the usual ones to press, and others to write. */
function Words({ kind, last, words, onChange, t, children }: { kind: Kind; /** What is wrong with the sizes and colours as a whole stands at the last of them. */ last: boolean; words: string[]; onChange: (words: string[]) => void; t: SizesWords; children: React.ReactNode }) {
  const [typed, setTyped] = useState("");
  const usual = USUAL[kind];
  const rows = kind === "size" ? [LETTERS, NUMBERS] : usual.length ? [usual] : [];
  const own = words.filter((word) => !usual.includes(word));
  const add = () => {
    // Several at once, as somebody writes them: "1, 5, 20".
    onChange(typed.split(/[,،፣;\n]/).reduce(withWord, words));
    setTyped("");
  };
  const press = (word: string) => (
    <label key={word} className={TAP}>
      <input type="checkbox" checked={words.includes(word)} onChange={() => onChange(words.includes(word) ? words.filter((one) => one !== word) : [...words, word])} className="sr-only" />
      {wordSaid(kind, word, t)}
    </label>
  );
  return (
    <fieldset className="space-y-2">
      <legend className="text-sm font-semibold">{t[`which_${kind}`]}</legend>
      {children}
      {rows.map((row, at) => <div key={at} className="flex flex-wrap gap-2">{row.map(press)}</div>)}
      {own.length ? <div className="flex flex-wrap gap-2">{own.map(press)}</div> : null}
      <div className="flex flex-wrap items-end gap-2">
        <label className="min-w-0 flex-1 basis-40 space-y-1">
          <span className="block text-sm">{t[`another_${kind}`]}</span>
          <input
            data-field={last ? "choices" : undefined}
            value={typed}
            onChange={(event) => setTyped(event.target.value)}
            onKeyDown={(event) => {
              // Enter adds the word, and does not send the form.
              if (event.key !== "Enter") return;
              event.preventDefault();
              if (typed.trim()) add();
            }}
            className={FIELD}
          />
        </label>
        <button type="button" disabled={!typed.trim()} onClick={add} className={BUTTON_QUIET}>{t.add}</button>
      </div>
    </fieldset>
  );
}
