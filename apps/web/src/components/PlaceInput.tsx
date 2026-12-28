"use client";

import { useId } from "react";

import { FIELD } from "@/lib/ui";

/** The field in which a place is typed (D-180). It is the same field from the first letter to the last:
 * what is found appears below it, so that nothing that is being typed gets lost. Enter takes the first
 * place of the list. `must`: what the form around it says when nothing was chosen from the list. */
export function PlaceInput({ name, label, hint, typed, onType, onTurn, must = "", required = false, focus = false }: { name?: string; label: string; hint: string; typed: string; onType: (typed: string) => void; /** Somebody turns to it. */ onTurn?: () => void; must?: string; required?: boolean; /** It comes with a press that asks for it. */ focus?: boolean }) {
  const id = useId();
  return (
    <>
      <label htmlFor={id} className="mb-1 block text-sm font-semibold">{label}</label>
      <input
        ref={(field) => field?.setCustomValidity(must)}
        id={id}
        name={name}
        type="search"
        autoComplete="off"
        required={required}
        autoFocus={focus}
        value={typed}
        onFocus={onTurn}
        onChange={(event) => onType(event.target.value)}
        onKeyDown={(event) => {
          // While a letter is still being composed, Enter belongs to the keyboard.
          if (event.key !== "Enter" || event.nativeEvent.isComposing) return;
          event.preventDefault();
          event.currentTarget.closest("[data-place-finder]")?.querySelector<HTMLElement>("li button")?.click();
        }}
        aria-describedby={`${id}-hint`}
        className={FIELD}
      />
      <p id={`${id}-hint`} className="mt-2 text-sm text-slate">{hint}</p>
    </>
  );
}
