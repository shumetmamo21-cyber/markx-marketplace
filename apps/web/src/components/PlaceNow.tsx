"use client";

import { useCallback, useEffect, useRef, useState } from "react";

import type { Messages } from "@/lib/i18n";
import { askThePhone, type Place } from "@/lib/place";
import { BUTTON_DANGER, BUTTON_QUIET } from "@/lib/ui";

/** "Use the place where I am now", beside an address that is being typed (D-164). The phone is asked
 * only after the press. Nobody types or reads the numbers, and the point can be taken away again.
 * `onAsking`: while the phone looks, the page does not go on. `off`: while the address is being
 * saved. A page that draws it anew (`key`) says itself that nothing is looked for any more. `pressed`: its
 * button was pressed already, before this had come (`PlaceLate`). */
export function PlaceNow({ words, place, off = false, pressed = false, onPlace, onAsking }: { words: Messages["place"]; off?: boolean; pressed?: boolean; place: Place | null; onPlace: (place: Place | null) => void; onAsking: (asking: boolean) => void }) {
  const [state, setState] = useState<"asking" | "failed" | "inexact" | null>(pressed ? "asking" : null);
  // There was a point, and it is gone: taken away here, or with another area.
  const [had, setHad] = useState(false);
  const box = useRef<HTMLDivElement>(null);
  const stop = useRef<AbortController>(null);
  useEffect(
    () => () => {
      stop.current?.abort();
      stop.current = null;
    },
    [],
  );
  // The button that was pressed is gone: the keyboard's place is here then. Whoever types on while
  // the phone looks is left alone.
  const toHere = () => box.current?.focus();
  const look = useCallback(async () => {
    const mine = new AbortController();
    stop.current = mine;
    onAsking(true);
    const answer = await askThePhone(mine.signal);
    if (mine.signal.aborted) return;
    setState(typeof answer === "string" && answer !== "stopped" ? answer : null);
    onAsking(false);
    if (typeof answer !== "string") {
      setHad(true);
      onPlace(answer);
    }
  }, [onAsking, onPlace]);
  const ask = () => {
    setState("asking");
    toHere();
    void look();
  };
  useEffect(() => {
    if (!pressed || stop.current) return;
    if (document.activeElement === document.body) toHere();
    void look();
  }, [pressed, look]);
  const asking = state === "asking";
  return (
    <div ref={box} tabIndex={-1} role="group" aria-label={words.now} className="space-y-2" data-place={place ? "taken" : (state ?? (had ? "away" : "none"))}>
      <p role="status" className={place ? "font-semibold text-highland" : "text-sm empty:hidden"}>{place ? words.taken : asking ? words.asking : had && !state ? words.gone : null}</p>
      {/* A form that holds only this is not an empty one (`isTyped`). */}
      {place || asking ? <input type="hidden" name="place" value="here" /> : null}
      {place ? (
        <button type="button" onClick={() => { onPlace(null); toHere(); }} className={BUTTON_DANGER}>{words.away}</button>
      ) : asking ? (
        <button type="button" onClick={() => { stop.current?.abort(); setState(null); onAsking(false); toHere(); }} className={BUTTON_QUIET}>{words.without}</button>
      ) : (
        <>
          <button type="button" disabled={off} onClick={ask} className={BUTTON_QUIET}>{words.now}</button>
          <p className="text-sm text-slate">{words.hint}</p>
          {state ? <p role="alert" className="text-sm font-semibold text-clay">{words[state]}</p> : null}
        </>
      )}
    </div>
  );
}
