"use client";

import { type ReactNode, useEffect, useId, useRef, useState } from "react";

import type { AddToCartLabels } from "@/lib/add-to-cart";
import { browserApi, errorCode } from "@/lib/api/browser";
import { tellCartCount } from "@/lib/cart-count";
import { itemsIn } from "@/lib/cart-items";
import { CHECK } from "@/lib/icons";
import { cleanNote, NOTE_MAX_CHARS } from "@/lib/note";
import { BUTTON, BUTTON_QUIET } from "@/lib/ui";

import { Icon } from "./Icon";
import { PageLink } from "./PageLink";
import { ProblemNotice } from "./Resilience";

/** An item made to order (D-114): the buyer says what to make. */
type Note = { label: string; hint: string };

// The cart lives on the server (D-036); a visitor gets one through a cookie.
// Pressed again, it never lowers what the cart already holds.
// An item made to order goes in with the buyer's note (size, colour, text),
// which the shop reads before it confirms. With `price`, the button stands
// with it in the bar that stays at the bottom of a phone's screen (`.buy-bar`,
// D-123), and so does what came of pressing it.
export function AddToCart({ offerId, onMissing, cartHref, labels, quantity = 1, note, price, above }: { /** Null: the size is still to be chosen (D-209), and the button says so. */ offerId: string | null; onMissing?: () => void; cartHref: string; labels: AddToCartLabels; quantity?: number; note?: Note; price?: string; /** What stands above the button and belongs to it: how many (`BuyMany`, D-215). */ above?: ReactNode }) {
  const [state, setState] = useState<"idle" | "adding" | "added" | "failed">("idle");
  const [code, setCode] = useState("unknown");
  const [words, setWords] = useState("");
  // It never lowers what is there (see above); then it says how many that are.
  const [held, setHeld] = useState(0);
  const noteId = useId();
  // Another size is chosen (D-209): what was said of the one before is not said of it. The note stays.
  const [said, setSaid] = useState(offerId);
  if (said !== offerId) {
    setSaid(offerId);
    setState("idle");
  }
  const now = useRef(offerId);
  useEffect(() => {
    now.current = offerId;
  }, [offerId]);
  const add = async () => {
    if (!offerId) return onMissing?.();
    setState("adding");
    const { data, error } = await browserApi.PUT("/api/v1/cart/items/{offer_id}", {
      params: { path: { offer_id: offerId } },
      body: { quantity, keep_larger: true, ...(note ? { note: cleanNote(words) } : {}) },
    });
    if (data) tellCartCount(itemsIn(data));
    setHeld(data?.groups.flatMap((group) => group.items).find((item) => item.offer_id === offerId)?.quantity ?? 0);
    // Meanwhile another size was chosen: the answer is not about that one.
    if (now.current !== offerId) return;
    setCode(errorCode(error));
    setState(error ? "failed" : "added");
  };
  const bar = price === undefined ? "" : "buy-bar";
  if (state === "added") {
    return (
      <div className={bar}>
        <p role="status" className="flex items-center justify-between gap-3 font-semibold text-highland">
          <span className="flex items-center gap-2"><Icon d={CHECK} /><span>{held > quantity ? `${labels.added} ${labels.inCart.replace("{count}", String(held))}` : labels.added}</span></span>
          <PageLink href={cartHref} className={BUTTON_QUIET}>{labels.cart}</PageLink>
        </p>
      </div>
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
          <textarea id={noteId} value={words} onChange={(event) => setWords(event.target.value)} required maxLength={NOTE_MAX_CHARS} rows={3} aria-describedby={`${noteId}-hint`} className="w-full scroll-mt-16 rounded-card border border-line bg-white p-3" />
          <p id={`${noteId}-hint`} className="text-sm text-slate">{note.hint}</p>
        </div>
      ) : null}
      {above}
      {/* What went wrong stands above; "Try again", if that may help, takes the
          place of the price, so that the bar stays low. */}
      <div className={`flex flex-wrap items-center gap-x-4 gap-y-2 ${bar}`}>
        {state === "failed" ? (
          <ProblemNotice code={code} text={labels.refused[code] ?? labels.failed} retry={add} itself className="basis-full text-sm font-semibold text-clay" />
        ) : price === undefined ? null : (
          <span aria-hidden="true" className="price text-lg lg:hidden">{price}</span>
        )}
        <button type="submit" disabled={state === "adding"} className={`${BUTTON} flex-1`}>{state === "adding" ? labels.adding : labels.add}</button>
      </div>
    </form>
  );
}
