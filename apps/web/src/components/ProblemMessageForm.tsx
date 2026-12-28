"use client";

import { useId, useState } from "react";

import { useActing } from "@/lib/acting";
import { browserApi, errorCode } from "@/lib/api/browser";
import { apiErrorText, type ErrorTexts } from "@/lib/i18n";
import { DECIDED } from "@/lib/problems";
import { sendOnce } from "@/lib/send-once";
import { AREA, BUTTON, BUTTON_QUIET } from "@/lib/ui";

import { DoneLine } from "./DoneLine";
import { useSay } from "./Notices";
import type { Whose } from "./ReceivedForms";
import { ProblemNotice } from "./Resilience";

/** `from`, whose words they are: the buyer's, on their own order or by a guest's link, or its shop's. */
function send(from: Whose, body: string, idempotency_key: string) {
  if ("sellerId" in from) {
    return browserApi.POST("/api/v1/seller/{seller_id}/orders/{seller_order_id}/problem/reply", {
      params: { path: { seller_id: from.sellerId, seller_order_id: from.partId } },
      body: { body, idempotency_key },
    });
  }
  const path = { order_id: from.orderId, seller_order_id: from.partId };
  return "signature" in from
    ? browserApi.POST("/api/v1/track/{order_id}/seller-orders/{seller_order_id}/problem/messages", {
        params: { path, query: { expires: from.expires, signature: from.signature } },
        body: { body, idempotency_key },
      })
    : browserApi.POST("/api/v1/me/orders/{order_id}/seller-orders/{seller_order_id}/problem/messages", { params: { path }, body: { body, idempotency_key } });
}

// The buyer adds to their own open problem (C-16), and the shop answers it
// under the buyer's words; each reads the other, and MarkX both. `asked`: an
// answer is what this page waits for. Sent again after a lost connection, the
// same words arrive once (D-128). When MarkX has decided in the meantime, the
// page is read again and shows it: this form is gone then, so `words.decided`
// stands above (`Notices`).
export function ProblemMessageForm({ from, asked = false, words, t }: { from: Whose; asked?: boolean; words: { label: string; send: string; sent: string; decided: string }; t: ErrorTexts }) {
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
          const { error } = await send(from, body, once.keyFor(body));
          const code = error ? errorCode(error) : "";
          if (code === DECIDED && say) {
            say(words.decided, true);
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
      <textarea id={`${id}-body`} name="body" required minLength={3} maxLength={2000} rows={asked ? 3 : 2} className={AREA} />
      <button type="submit" disabled={busy} className={asked ? BUTTON : BUTTON_QUIET}>{words.send}</button>
      {message?.ok ? <DoneLine words={message.text} /> : null}
      {message && !message.ok ? <ProblemNotice code={message.code} text={message.text} retry="submit" busy={busy} /> : null}
    </form>
  );
}
