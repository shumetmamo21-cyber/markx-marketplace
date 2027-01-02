"use client";

import { useState } from "react";

/** As many as one line of an order takes (`MAX_QUANTITY_PER_LINE`). */
export const MOST = 999;

const STEP = "min-h-12 w-12 shrink-0 text-xl font-bold text-highland disabled:text-slate";

/** How many (D-215): typed, or one more and one less with a button. What is typed counts once the field is
 * left or "Enter" is pressed; anything that is no whole number from 1 to 999 goes back to what stood there. */
export function QuantityField({ value, onPick, busy = false, describedBy, unit, t }: { value: number; onPick: (quantity: number) => void; busy?: boolean; describedBy?: string; /** "kilos": what is counted; "" of pieces. */ unit: string; t: { quantity: string; fewer: string; more: string } }) {
  const [typed, setTyped] = useState<string | null>(null);
  // Another number came from outside: what was typed before it is not said any more.
  const [stood, setStood] = useState(value);
  if (stood !== value) {
    setStood(value);
    setTyped(null);
  }
  const now = Number(typed ?? value);
  const good = Number.isInteger(now) && now >= 1 && now <= MOST;
  // "More" and "less" say nothing of themselves: whoever goes by ear hears how many it is now.
  const [pressed, setPressed] = useState(false);
  const take = (quantity: number) => {
    setTyped(null);
    if (quantity !== value) onPick(quantity);
  };
  const leave = () => (good ? take(now) : setTyped(null));
  return (
    <span className="flex flex-wrap items-center gap-2 text-sm" data-quantity="">
      <span className="inline-flex items-center rounded-card border border-line bg-white">
        <button type="button" aria-label={t.fewer} aria-describedby={describedBy} disabled={busy || !good || now <= 1} onClick={() => { setPressed(true); take(now - 1); }} className={STEP}>−</button>
        <input
          type="text" inputMode="numeric" autoComplete="off" aria-label={unit ? `${t.quantity} (${unit})` : t.quantity} aria-describedby={describedBy} readOnly={busy} value={typed ?? value}
          onChange={(event) => setTyped(event.target.value.replace(/\D/g, "").slice(0, 3))}
          onFocus={(event) => event.target.select()}
          onBlur={leave}
          onKeyDown={(event) => {
            if (event.key !== "Enter") return;
            event.preventDefault();
            leave();
          }}
          className="min-h-12 w-12 text-center text-base font-bold"
        />
        <button type="button" aria-label={t.more} aria-describedby={describedBy} disabled={busy || !good || now >= MOST} onClick={() => { setPressed(true); take(now + 1); }} className={STEP}>+</button>
      </span>
      {unit ? <span>{unit}</span> : null}
      <span role="status" className="sr-only">{pressed ? `${value} ${unit}`.trim() : ""}</span>
    </span>
  );
}
