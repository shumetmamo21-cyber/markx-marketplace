"use client";

import { createContext, type ReactNode, useContext, useEffect, useId, useRef, useState } from "react";

import type { AddToCartLabels } from "@/lib/add-to-cart";
import { fill } from "@/lib/i18n";
import { SHOW_PHOTO } from "@/lib/photo-of";
import { afterPress, wordsToChoose } from "@/lib/sizes";

import { BuyMany } from "./BuyMany";
import type { Count } from "./HowMany";

/** One size or colour as the page has it: its price in words, whether it can be ordered now, and the
 * photo that shows its colour. */
export type Pick = { offerId: string; variantId: string; words: string[]; price: string; santim: number; there: boolean; photo?: string };
type Words = { choose: string; chooseFirst: string; soldOut: string; notTogether: string };

/** What was chosen, for what stands on the page further down. */
const Chosen = createContext<string | null>(null);

/** Words that are another for each size, such as what one costs at the door; `all` before one is chosen. */
export function OfTheChosen({ each, all }: { each: Record<string, string>; all: string }) {
  const chosen = useContext(Chosen);
  return (chosen && each[chosen]) || all;
}

const TAP = "inline-flex min-h-12 min-w-12 cursor-pointer items-center justify-center rounded-full border border-line bg-white px-4 py-1.5 text-sm font-semibold hover:border-highland has-checked:border-highland has-checked:bg-highland has-checked:text-white has-focus-visible:outline-3";

// A product in several sizes or colours (D-209): the buyer chooses, sees what is gone, and cannot order
// before the choice is made. Pressed too early, the button leads to what is still to choose.
export function ChooseAndBuy({ ways, picks, named, priceOfAll, orders, cartHref, labels, note, count, t, children, after }: {
  /** "Size", "Colour": what there is to choose. */
  ways: string[];
  picks: Pick[];
  /** The one that the address names, as from the cart or a price list. */
  named: string | null;
  /** Before one is chosen: "from ETB 1,200". */
  priceOfAll: string;
  /** False while the shop takes no orders: everything can be looked at. */
  orders: boolean;
  cartHref: string;
  labels: AddToCartLabels;
  note?: { label: string; hint: string };
  /** How many may be ordered (D-215). */
  count: Count;
  t: Words;
  children: ReactNode;
  /** What comes below the button, and may name the price of the chosen one. */
  after?: ReactNode;
}) {
  const id = useId();
  const [chosen, setChosen] = useState<(string | null)[]>(() => {
    const from = picks.find((one) => one.variantId === named && one.there)?.words;
    // Where there is only one word, there is nothing to choose.
    return ways.map((_, at) => from?.[at] ?? (new Set(picks.map((one) => one.words[at])).size === 1 ? (picks[0]?.words[at] ?? null) : null));
  });
  const [asked, setAsked] = useState(false);
  const groups = useRef<(HTMLFieldSetElement | null)[]>([]);
  const one = chosen.every((word) => word !== null) ? picks.find((each) => each.words.every((word, at) => word === chosen[at])) : undefined;
  const missing = chosen.indexOf(null);
  const photo = one?.photo;
  useEffect(() => {
    if (photo) window.dispatchEvent(new CustomEvent(SHOW_PHOTO, { detail: photo }));
  }, [photo]);
  const price = one?.price ?? priceOfAll;
  return (
    <Chosen value={one?.offerId ?? null}>
    <div className="space-y-4">
      <p aria-live="polite" className="price text-3xl">{price}</p>
      {ways.map((way, at) => (
        <fieldset
          key={way}
          ref={(element) => {
            groups.current[at] = element;
          }}
          className="scroll-mt-16 space-y-2"
        >
          <legend className={`text-sm font-bold ${asked && missing === at ? "text-clay" : ""}`}>{fill(asked && missing === at ? t.chooseFirst : t.choose, { what: way })}</legend>
          <div className="flex flex-wrap gap-2">
            {wordsToChoose(picks, at, chosen).map(({ word, there, gone }) => (
              <label key={word} className={`${TAP} ${there ? "" : "border-dashed"} ${gone ? "cursor-not-allowed text-slate" : ""}`}>
                <input
                  type="radio"
                  name={`${id}-${at}`}
                  checked={chosen[at] === word}
                  disabled={gone}
                  onChange={() => {
                    setAsked(false);
                    setChosen(afterPress(picks, chosen, at, word));
                  }}
                  className="sr-only"
                />
                <span className={there ? "" : "line-through"}>{word}</span>
                {gone ? <span className="pl-1 font-normal">{t.soldOut}</span> : there ? null : <span className="sr-only"> {t.notTogether}</span>}
              </label>
            ))}
          </div>
        </fieldset>
      ))}
      {children}
      {orders && picks.some((each) => each.there) ? (
        <BuyMany
          offerId={one?.there ? one.offerId : null}
          onMissing={() => {
            setAsked(true);
            const group = groups.current[missing < 0 ? 0 : missing];
            group?.scrollIntoView({ block: "center" });
            group?.querySelector<HTMLInputElement>("input:not(:disabled)")?.focus({ preventScroll: true });
          }}
          cartHref={cartHref}
          labels={labels}
          note={note}
          price={price}
          count={count}
          santim={one?.santim ?? 0}
        />
      ) : null}
    </div>
    {after}
    </Chosen>
  );
}
