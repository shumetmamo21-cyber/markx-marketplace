"use client";

import { type RefObject, useEffect, useRef, useState } from "react";

import { browserApi, errorCode } from "@/lib/api/browser";
import { type AskWords, keepStep, type Proof } from "@/lib/ask-again";
import { BUTTON, FIELD } from "@/lib/ui";

import { SignOutButton } from "./SignOutButton";

// An important step asks once more who does it (D-190), where it is done: for the password, or,
// from somebody whose account has none, for a new sign-in, which leads back to the same place. The
// API says when (nothing within ten minutes of the last answer), so a page asks only once the step
// was pressed, and nothing that was typed for it is lost.

const ASKS: Record<string, Proof> = { account_password_required: "password", staff_password_required: "password", recent_sign_in_required: "sign_in" };

type Answer = { error?: unknown };
type Prove = (password: string) => Promise<Answer>;
type Step = {
  /** Which step of the component asks. */
  at?: string;
  /** Does the whole step once more, from the button of the question itself. */
  again?: () => void;
};

export type Ask = {
  needs: Proof;
  at: string;
  again: () => void;
  field: RefObject<HTMLInputElement | null>;
  /** The page asked for it by itself: whoever pressed the step is led to it. */
  leads: boolean;
  /** Gives the password, where it is asked for, and does the step. null: it was not done, and the
   * question stands on the page now. */
  run: <R extends Answer>(step: () => Promise<R>, how?: Step) => Promise<R | { error: unknown; data?: undefined } | null>;
};

/** The password of somebody's own account; the staff password is `admin/prove-staff.ts`. */
const proveMe: Prove = (password) => browserApi.POST("/api/v1/me/prove", { body: { password } });

/** `prove`: where the password goes. `first`: what the page knew when it was made. */
export function useAskAgain({ prove = proveMe, first = "none" }: { prove?: Prove; first?: Proof } = {}): Ask {
  const [asked, setAsked] = useState<{ needs: Proof; at: string; leads: boolean }>({ needs: first, at: "", leads: false });
  const field = useRef<HTMLInputElement>(null);
  const waits = useRef<() => void>(undefined);
  const wants = (error: unknown, { at = "", again }: Step): boolean => {
    const needs = ASKS[errorCode(error)];
    if (!needs) return false;
    waits.current = again;
    setAsked({ needs, at, leads: true });
    return true;
  };
  return {
    ...asked,
    field,
    again: () => waits.current?.(),
    run: async (step, how = {}) => {
      const password = field.current?.value;
      if (password) {
        const { error } = await prove(password);
        if (error) return wants(error, how) ? null : { error };
        setAsked({ needs: "none", at: "", leads: false });
      }
      const answer = await step();
      return wants(answer.error, how) ? null : answer;
    },
  };
}

/** The question itself. Inside a form it has the field alone, and the form's own button goes on;
 * `own`: it stands by itself and has a button. `back`: the address to which a new sign-in leads,
 * `keep`: whose words and what they typed, taken along. `name`: how the page knows it. */
export function AskAgain({ ask, at = "", words, own = false, back, keep, busy = false, name = "ask-again" }: {
  ask: Ask;
  at?: string;
  words: AskWords;
  own?: boolean;
  back?: string;
  keep?: { who: string; step: string; values: () => Record<string, string> };
  busy?: boolean;
  name?: string;
}) {
  const here = ask.needs !== "none" && ask.at === at;
  const lead = useRef<HTMLParagraphElement>(null);
  const { leads, needs, field } = ask;
  useEffect(() => {
    if (here && leads) (needs === "password" ? field.current : lead.current)?.focus();
  }, [here, leads, needs, field]);
  if (!here) return null;
  const mark = { [`data-${name}`]: needs };
  const id = at ? `${name}-${at}` : name;
  if (needs === "sign_in") {
    return (
      <div className="space-y-2" {...mark}>
        <p ref={lead} tabIndex={-1} className="text-sm">{words.signInLead}</p>
        <SignOutButton label={words.signInAgain} home={back ?? "/"} onOut={keep ? () => keepStep(keep.who, keep.step, keep.values()) : undefined} />
      </div>
    );
  }
  const question = (
    <>
      <p id={id} className="text-sm">{words.lead}</p>
      <label className="block space-y-1">
        <span className="block text-sm font-semibold">{words.password}</span>
        <input ref={field} name="password" type="password" autoComplete="current-password" required maxLength={256} aria-describedby={id} className={FIELD} />
      </label>
      <p className="text-sm text-slate">{words.forgot}</p>
    </>
  );
  if (!own) return <div className="space-y-2" {...mark}>{question}</div>;
  return (
    <form method="post" className="space-y-2" {...mark} onSubmit={(event) => { event.preventDefault(); ask.again(); }}>
      {question}
      <button type="submit" disabled={busy} className={BUTTON}>{words.go}</button>
    </form>
  );
}
