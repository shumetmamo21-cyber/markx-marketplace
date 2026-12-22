"use client";

import { useId, useState } from "react";

import { useActing } from "@/lib/acting";
import { browserApi, errorCode } from "@/lib/api/browser";
import { apiErrorText, type Messages } from "@/lib/i18n";
import { AREA, BUTTON, BUTTON_QUIET } from "@/lib/ui";

import { DoneLine } from "./DoneLine";
import { ProblemNotice } from "./Resilience";

// The shop's one reply to a review, which it may reword (blueprint S-16).
// The API checks the member's role and that the review is published.
export function SellerReplyForm({ sellerId, reviewId, current, t }: { sellerId: string; reviewId: string; current: string | null; t: Pick<Messages, "seller" | "apiErrors"> }) {
  const { busy, act } = useActing();
  const id = useId();
  const [changed, setChanged] = useState(false);
  const [message, setMessage] = useState<{ ok: boolean; text: string; code: string } | null>(null);
  const s = t.seller;
  return (
    <form
      className="space-y-2"
      onSubmit={(event) => {
        event.preventDefault();
        const body = String(new FormData(event.currentTarget).get("body") ?? "").trim();
        void act(async () => {
          setMessage(null);
          const { error } = await browserApi.POST("/api/v1/seller/{seller_id}/reviews/{review_id}/reply", {
            params: { path: { seller_id: sellerId, review_id: reviewId } },
            body: { body },
          });
          setMessage(error ? { ok: false, text: apiErrorText(t, errorCode(error)), code: errorCode(error) } : { ok: true, text: s.saved, code: "" });
          if (!error) setChanged(false);
          return !error;
        });
      }}
    >
      <label htmlFor={`${id}-reply`} className="block text-sm font-semibold">{s.replyLabel}</label>
      <textarea id={`${id}-reply`} name="body" required minLength={1} maxLength={1000} rows={3} defaultValue={current ?? ""} onChange={(event) => setChanged(event.target.value.trim() !== (current ?? ""))} className={AREA} />
      {/* One of many on the page: loud only where an answer waits to be sent. */}
      <button type="submit" disabled={busy} className={changed ? BUTTON : BUTTON_QUIET}>{current ? s.replyChange : s.replySend}</button>
      {message?.ok ? <DoneLine words={message.text} /> : null}
      {message && !message.ok ? <ProblemNotice code={message.code} text={message.text} retry="submit" busy={busy} /> : null}
    </form>
  );
}
