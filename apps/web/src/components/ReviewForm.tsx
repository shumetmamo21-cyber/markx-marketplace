"use client";

import { useId, useState } from "react";

import { useActing } from "@/lib/acting";
import { browserApi, errorCode } from "@/lib/api/browser";
import { apiErrorText, type ErrorTexts, fill, type Messages } from "@/lib/i18n";
import { AREA, BUTTON } from "@/lib/ui";

import { DoneLine } from "./DoneLine";
import { useSay } from "./Notices";
import { ProblemNotice } from "./Resilience";

type Props = {
  /** A new review of one item of a completed order, or a change to one. */
  target:
    | { kind: "write"; orderId: string; itemId: string }
    | { kind: "edit"; reviewId: string; productRating: number; sellerRating: number; body: string };
  t: Pick<Messages, "reviews"> & ErrorTexts;
};

function StarChoice({ name, legend, initial, t }: { name: string; legend: string; initial?: number; t: Props["t"] }) {
  return (
    <fieldset className="space-y-1">
      <legend className="font-semibold">{legend}</legend>
      <div className="flex max-w-sm flex-wrap gap-2">
        {[1, 2, 3, 4, 5].map((stars) => (
          <label key={stars} className="flex min-h-12 min-w-10 flex-1 cursor-pointer items-center justify-center gap-1 rounded-card border border-line bg-white px-1 has-[:checked]:border-highland has-[:checked]:bg-highland has-[:checked]:text-white has-[:focus-visible]:ring-2 has-[:focus-visible]:ring-highland has-[:focus-visible]:ring-offset-2">
            <input type="radio" name={name} value={stars} required defaultChecked={initial === stars} className="sr-only" />
            <span aria-hidden="true">{stars} ★</span>
            <span className="sr-only">{stars === 1 ? t.reviews.starOne : fill(t.reviews.star, { stars })}</span>
          </label>
        ))}
      </div>
    </fieldset>
  );
}

// Rating a purchase (blueprint C-18): the product and the shop, one to five,
// and a few words if the buyer wants. Whether a review may be written or
// changed is the API's decision (completed order, open window, no reply yet).
// Around a list of items to rate, `Notices` says "Your review is saved".
export function ReviewForm({ target, t }: Props) {
  const { busy, act } = useActing();
  const say = useSay();
  const id = useId();
  const [message, setMessage] = useState<{ ok: boolean; text: string; code: string } | null>(null);
  const r = t.reviews;
  const editing = target.kind === "edit";
  return (
    <form
      className="space-y-3"
      onSubmit={(event) => {
        event.preventDefault();
        const form = new FormData(event.currentTarget);
        const body = {
          product_rating: Number(form.get("product_rating")),
          seller_rating: Number(form.get("seller_rating")),
          body: String(form.get("body") ?? "").trim(),
        };
        void act(async () => {
          setMessage(null);
          say?.("");
          const { error } =
            target.kind === "write"
              ? await browserApi.POST("/api/v1/me/orders/{order_id}/items/{item_id}/review", {
                  params: { path: { order_id: target.orderId, item_id: target.itemId } },
                  body,
                })
              : await browserApi.PUT("/api/v1/me/reviews/{review_id}", { params: { path: { review_id: target.reviewId } }, body });
          // Inside a holder the message outlives this form; on its own (a
          // review being changed, which stays on the page) the form shows it.
          if (error) setMessage({ ok: false, text: apiErrorText(t, errorCode(error)), code: errorCode(error) });
          else if (say) say(r.saved);
          else setMessage({ ok: true, text: r.saved, code: "" });
          return !error;
        });
      }}
    >
      <StarChoice name="product_rating" legend={r.rateProduct} initial={editing ? target.productRating : undefined} t={t} />
      <StarChoice name="seller_rating" legend={r.rateSeller} initial={editing ? target.sellerRating : undefined} t={t} />
      <label htmlFor={`${id}-body`} className="block font-semibold">{r.body}</label>
      <textarea id={`${id}-body`} name="body" maxLength={2000} rows={3} defaultValue={editing ? target.body : ""} className={AREA} />
      <button type="submit" disabled={busy} className={BUTTON}>{editing ? r.save : r.send}</button>
      {message?.ok ? <DoneLine words={message.text} /> : null}
      {message && !message.ok ? <ProblemNotice code={message.code} text={message.text} retry="submit" busy={busy} /> : null}
    </form>
  );
}
