"use client";

import type { ComponentProps } from "react";

import { typedSantim } from "@/lib/amounts";
import type { Messages } from "@/lib/i18n";

/** The words of a field for an amount: that it could not be read, and that it is too little. */
export type BirrWords = Pick<Messages["apiErrors"], "amount_unclear" | "amount_least">;

/** What is wrong with an amount as it is typed: nothing, or a sentence that says how to write it. `free`:
 * it may be nothing, as the price of a delivery may. A price is one birr at least. */
export function birrProblem(typed: string, words: BirrWords, free: boolean): string {
  if (!typed.trim()) return ""; // `required` says that it is missing
  const santim = typedSantim(typed);
  if (santim === null) return words.amount_unclear;
  return !free && santim < 100 ? words.amount_least : "";
}

// A field for an amount of birr (D-189). It takes "1,500", "1500.5" and "1500 ብር", as people type them; a
// browser's own field for numbers refuses all three. What could mean two things ("1.500") is not
// guessed: the form is not sent, and the browser says our sentence beside the field.
export function BirrField({ words, free = false, onInput, ...field }: Omit<ComponentProps<"input">, "type"> & { words: BirrWords; free?: boolean }) {
  return (
    <input
      inputMode="decimal"
      autoComplete="off"
      {...field}
      type="text"
      // Also what stands there from the start, as a draft that the phone has kept.
      ref={(element) => element?.setCustomValidity(birrProblem(element.value, words, free))}
      onInput={(event) => {
        event.currentTarget.setCustomValidity(birrProblem(event.currentTarget.value, words, free));
        onInput?.(event);
      }}
    />
  );
}
