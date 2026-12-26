"use client";

import { useEffect, useRef, useState } from "react";

import type { Messages } from "@/lib/i18n";
import { askThePhone, type Place } from "@/lib/place";
import { BUTTON_DANGER, BUTTON_QUIET } from "@/lib/ui";

/** "Use the place where I am now", beside an address that is being typed (D-164). The phone is asked
 * only after the press. Nobody types or reads the numbers, and the point can be taken away again. */
export function PlaceNow({ words, place, onPlace }: { words: Messages["place"]; place: Place | null; onPlace: (place: Place | null) => void }) {
  const [state, setState] = useState<"asking" | "failed" | "inexact" | "away" | null>(null);
  const box = useRef<HTMLDivElement>(null);
  // Whoever has gone on, to another address or to the next step, gets no point any more.
  const here = useRef(true);
  useEffect(() => {
    here.current = true;
    return () => { here.current = false; };
  }, []);
  // The button that was pressed is gone or off: the keyboard's place is here then. Whoever types on
  // while the phone looks is left alone.
  const press = (next: "asking" | "away") => {
    setState(next);
    box.current?.focus();
  };
  const ask = async () => {
    press("asking");
    const answer = await askThePhone();
    if (!here.current) return;
    if (typeof answer === "string") return setState(answer);
    setState(null);
    onPlace(answer);
  };
  return (
    <div ref={box} tabIndex={-1} role="group" aria-label={words.now} className="space-y-2" data-place={place ? "taken" : (state ?? "none")}>
      <p role="status" className={place ? "font-semibold text-highland" : "text-sm empty:hidden"}>{place ? words.taken : state === "asking" ? words.asking : state === "away" ? words.gone : null}</p>
      {place ? (
        <button type="button" onClick={() => { press("away"); onPlace(null); }} className={BUTTON_DANGER}>{words.away}</button>
      ) : (
        <>
          <button type="button" disabled={state === "asking"} onClick={() => void ask()} className={BUTTON_QUIET}>{words.now}</button>
          <p className="text-sm text-slate">{words.hint}</p>
          {state === "failed" || state === "inexact" ? <p role="alert" className="text-sm font-semibold text-clay">{words[state]}</p> : null}
        </>
      )}
    </div>
  );
}
