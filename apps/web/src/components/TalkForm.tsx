"use client";

import { useId, useState } from "react";

import { useActing } from "@/lib/acting";
import { browserApi, errorCode } from "@/lib/api/browser";
import { apiErrorText, type ErrorTexts } from "@/lib/i18n";
import { sendOnce } from "@/lib/send-once";
import { AREA, BUTTON } from "@/lib/ui";

import { DoneLine } from "./DoneLine";
import { useSay } from "./Notices";
import type { Whose } from "./ReceivedForms";
import { ProblemNotice } from "./Resilience";

const of = (whose: Exclude<Whose, { sellerId: string }>) => ({ order_id: whose.orderId, seller_order_id: whose.partId });

function write(whose: Whose, body: { body: string; idempotency_key: string }) {
  if ("sellerId" in whose) {
    return browserApi.POST("/api/v1/seller/{seller_id}/orders/{seller_order_id}/conversation", {
      params: { path: { seller_id: whose.sellerId, seller_order_id: whose.partId } },
      body,
    });
  }
  return "signature" in whose
    ? browserApi.POST("/api/v1/track/{order_id}/seller-orders/{seller_order_id}/conversation", {
        params: { path: of(whose), query: { expires: whose.expires, signature: whose.signature } },
        body,
      })
    : browserApi.POST("/api/v1/me/orders/{order_id}/seller-orders/{seller_order_id}/conversation", { params: { path: of(whose) }, body });
}

// An answer to MarkX staff. Sent again after a lost connection it arrives once
// (D-128); when staff have finished in the meantime, the page is read again and
// says so above.
export function TalkForm({ whose, words, t }: { whose: Whose; words: { label: string; send: string; sent: string; closed: string }; t: ErrorTexts }) {
  const { busy, act } = useActing();
  const id = useId();
  const say = useSay();
  const [once] = useState(() => sendOnce());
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
          say?.("");
          const { error } = await write(whose, { body, idempotency_key: once.keyFor(body) });
          const code = error ? errorCode(error) : "";
          if (code === "order_talk_closed" && say) {
            say(words.closed, true);
            return true;
          }
          setMessage(error ? { ok: false, text: apiErrorText(t, code), code } : { ok: true, text: words.sent, code });
          if (!error) {
            once.arrived();
            form.reset();
          }
          return !error;
        });
      }}
    >
      <label htmlFor={`${id}-body`} className="block font-semibold">{words.label}</label>
      <textarea id={`${id}-body`} name="body" required maxLength={2000} rows={3} className={AREA} />
      <button type="submit" disabled={busy} className={BUTTON}>{words.send}</button>
      {message?.ok ? <DoneLine words={message.text} /> : null}
      {message && !message.ok ? <ProblemNotice code={message.code} text={message.text} retry="submit" busy={busy} /> : null}
    </form>
  );
}
