"use client";

import { useId, useState } from "react";

import { useActing } from "@/lib/acting";
import { browserApi, errorCode } from "@/lib/api/browser";
import { apiErrorText, type ErrorTexts } from "@/lib/i18n";
import { AREA, BUTTON, BUTTON_QUIET } from "@/lib/ui";

import { DoneLine } from "./DoneLine";
import { ProblemNotice } from "./Resilience";

/** Whose words they are: the buyer's, on their own order, or its shop's. */
type From = { orderId: string; sellerOrderId: string } | { sellerId: string; sellerOrderId: string };

function send(from: From, body: string) {
  return "sellerId" in from
    ? browserApi.POST("/api/v1/seller/{seller_id}/orders/{seller_order_id}/problem/reply", {
        params: { path: { seller_id: from.sellerId, seller_order_id: from.sellerOrderId } },
        body: { body },
      })
    : browserApi.POST("/api/v1/me/orders/{order_id}/seller-orders/{seller_order_id}/problem/messages", {
        params: { path: { order_id: from.orderId, seller_order_id: from.sellerOrderId } },
        body: { body },
      });
}

// The buyer adds to their own open problem (C-16), and the shop answers it
// under the buyer's words; each reads the other, and MarkX both. `asked`: an
// answer is what this page waits for.
export function ProblemMessageForm({ from, asked = false, words, t }: { from: From; asked?: boolean; words: { label: string; send: string; sent: string }; t: ErrorTexts }) {
  const { busy, act } = useActing();
  const id = useId();
  const [message, setMessage] = useState<{ ok: boolean; text: string; code: string } | null>(null);
  return (
    <form
      className="space-y-2"
      onSubmit={(event) => {
        event.preventDefault();
        const form = event.currentTarget;
        const body = String(new FormData(form).get("body") ?? "").trim();
        void act(async () => {
          setMessage(null);
          const { error } = await send(from, body);
          setMessage(error ? { ok: false, text: apiErrorText(t, errorCode(error)), code: errorCode(error) } : { ok: true, text: words.sent, code: "" });
          if (!error) form.reset();
          return !error;
        });
      }}
    >
      <label htmlFor={`${id}-body`} className="block font-semibold">{words.label}</label>
      <textarea id={`${id}-body`} name="body" required minLength={3} maxLength={2000} rows={asked ? 3 : 2} className={AREA} />
      <button type="submit" disabled={busy} className={asked ? BUTTON : BUTTON_QUIET}>{words.send}</button>
      {message?.ok ? <DoneLine words={message.text} /> : null}
      {message && !message.ok ? <ProblemNotice code={message.code} text={message.text} retry="submit" busy={busy} /> : null}
    </form>
  );
}
