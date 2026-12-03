"use client";

import Link from "next/link";
import { useId, useState } from "react";

import { browserApi, errorCode } from "@/lib/api/browser";
import { cleanNote, NOTE_MAX_CHARS } from "@/lib/listing";

import { ProblemNotice } from "./Resilience";

type Labels = { add: string; adding: string; added: string; failed: string; cart: string };
/** An item made to order (D-114): the buyer says what to make. */
type Note = { label: string; hint: string };

// The cart lives on the server (D-036); a visitor gets one through a cookie.
// An item made to order goes in with the buyer's note (size, colour, text),
// which the shop reads before it confirms.
export function AddToCart({ offerId, cartHref, labels, quantity = 1, note }: { offerId: string; cartHref: string; labels: Labels; quantity?: number; note?: Note }) {
  const [state, setState] = useState<"idle" | "adding" | "added" | "failed">("idle");
  const [code, setCode] = useState("unknown");
  const [words, setWords] = useState("");
  const noteId = useId();
  const add = async () => {
    setState("adding");
    const { error } = await browserApi.PUT("/api/v1/cart/items/{offer_id}", {
      params: { path: { offer_id: offerId } },
      body: note ? { quantity, note: cleanNote(words) } : { quantity },
    });
    setCode(errorCode(error));
    setState(error ? "failed" : "added");
  };
  if (state === "added") {
    return (
      <p role="status" className="text-sm font-semibold text-highland">
        {labels.added} · <Link href={cartHref} className="underline">{labels.cart}</Link>
      </p>
    );
  }
  return (
    <form
      className="space-y-2"
      onSubmit={(event) => {
        event.preventDefault();
        void add();
      }}
    >
      {note ? (
        <div className="space-y-1">
          <label htmlFor={noteId} className="block text-sm font-semibold">{note.label}</label>
          <textarea id={noteId} value={words} onChange={(event) => setWords(event.target.value)} required maxLength={NOTE_MAX_CHARS} rows={3} aria-describedby={`${noteId}-hint`} className="w-full rounded-card border border-line bg-white p-3" />
          <p id={`${noteId}-hint`} className="text-sm text-slate">{note.hint}</p>
        </div>
      ) : null}
      <button
        type="submit"
        disabled={state === "adding"}
        className="min-h-12 w-full rounded-card bg-highland text-white px-4 font-bold disabled:opacity-60"
      >
        {state === "adding" ? labels.adding : labels.add}
      </button>
      {state === "failed" ? <ProblemNotice code={code} text={labels.failed} retry={add} className="text-sm text-clay" /> : null}
    </form>
  );
}
