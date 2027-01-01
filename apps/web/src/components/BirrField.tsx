"use client";

import { type ComponentProps, useId, useState } from "react";

import { typedSantim } from "@/lib/amounts";
import type { Messages } from "@/lib/i18n";

/** The words of a field for a price: that it could not be read, and that it is too little. */
export type BirrWords = Pick<Messages["apiErrors"], "amount_unclear" | "amount_least">;

/** What is wrong with a price as it is typed: nothing, or a sentence that says how to write it. `free`:
 * it may be nothing, as the price of a delivery may. A price is one birr at least. */
export function birrProblem(typed: string, words: BirrWords, free: boolean): string {
  if (!typed.trim()) return ""; // `required` says that it is missing
  const santim = typedSantim(typed, { price: true });
  if (santim === null) return words.amount_unclear;
  return !free && santim < 100 ? words.amount_least : "";
}

// A field for a price in birr (D-189). It takes "1,500", "1500.5" and "1500 ብር", as people type them; a
// browser's own field for numbers refuses all three. What could mean two things ("1.500", "12,50") is not
// guessed: the form is not sent, and our sentence stands below the field until it can be read, once
// somebody has left the field or pressed the button.
export function BirrField({ words, free = false, onInput, onBlur, onInvalid, ...field }: Omit<ComponentProps<"input">, "type" | "ref"> & { words: BirrWords; free?: boolean }) {
  const id = useId();
  const [problem, setProblem] = useState("");
  const look = (element: HTMLInputElement) => {
    const now = birrProblem(element.value, words, free);
    element.setCustomValidity(now);
    return now;
  };
  return (
    <>
      <input
        inputMode="decimal"
        autoComplete="off"
        {...field}
        type="text"
        aria-invalid={problem ? true : field["aria-invalid"]}
        aria-describedby={[field["aria-describedby"], problem ? id : ""].filter(Boolean).join(" ") || undefined}
        // Also what stands there from the start, as a draft that the phone has kept.
        ref={(element) => { if (element) look(element); }}
        onInput={(event) => {
          const now = look(event.currentTarget);
          if (problem) setProblem(now); // not while the first digits are typed
          onInput?.(event);
        }}
        onBlur={(event) => {
          setProblem(look(event.currentTarget));
          onBlur?.(event);
        }}
        onInvalid={(event) => {
          setProblem(look(event.currentTarget));
          onInvalid?.(event);
        }}
      />
      {problem ? <span id={id} data-birr-problem="" className="block max-w-xs text-sm font-semibold text-clay">{problem}</span> : null}
    </>
  );
}
