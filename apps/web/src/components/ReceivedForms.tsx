"use client";

import { useId, useState } from "react";

import { useActing } from "@/lib/acting";
import { browserApi, errorCode } from "@/lib/api/browser";
import { apiErrorText, type ErrorTexts } from "@/lib/i18n";
import { sendOnce } from "@/lib/send-once";
import { AREA, BUTTON, BUTTON_QUIET } from "@/lib/ui";

import { DoneLine } from "./DoneLine";
import { useSay } from "./Notices";
import { ProblemNotice } from "./Resilience";

/** Who speaks: the signed-in buyer, a guest on their order's own link, or the shop. */
export type Whose =
  | { orderId: string; partId: string }
  | { orderId: string; partId: string; expires: number; signature: string }
  | { sellerId: string; partId: string };

const of = (whose: Exclude<Whose, { sellerId: string }>) => ({ order_id: whose.orderId, seller_order_id: whose.partId });

function sayReceived(whose: Whose, got_it: boolean) {
  if ("sellerId" in whose) throw new Error("only the buyer answers");
  return "signature" in whose
    ? browserApi.POST("/api/v1/track/{order_id}/seller-orders/{seller_order_id}/received", {
        params: { path: of(whose), query: { expires: whose.expires, signature: whose.signature } },
        body: { got_it },
      })
    : browserApi.POST("/api/v1/me/orders/{order_id}/seller-orders/{seller_order_id}/received", { params: { path: of(whose) }, body: { got_it } });
}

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

// "Did you get this order?" (D-134): two buttons, and afterwards the other one
// to correct a mistake, while there is time. The page is read again after an
// answer, so what it led to is said above (`Notices`).
export function ReceivedAnswer({ whose, answer, words, t }: { whose: Whose; answer: "yes" | "no" | null; words: { yes: string; no: string; change: string; thanks: string; closed: string; until: string }; t: ErrorTexts }) {
  const { busy, act } = useActing();
  const say = useSay();
  const [failed, setFailed] = useState<{ code: string; got: boolean } | null>(null);
  const send = (got: boolean) => act(async () => {
    setFailed(null);
    say?.("");
    const { error } = await sayReceived(whose, got);
    const code = error ? errorCode(error) : "";
    if (code && code !== "received_question_closed") {
      setFailed({ code, got });
      return false;
    }
    say?.(code ? words.closed : words.thanks, Boolean(code));
    return true;
  });
  return (
    <div className="space-y-2">
      {answer ? <p>{words.change}</p> : null}
      <div className="flex flex-wrap gap-2">
        {answer === "yes" ? null : <button type="button" disabled={busy} onClick={() => void send(true)} className={answer ? BUTTON_QUIET : BUTTON}>{words.yes}</button>}
        {answer === "no" ? null : <button type="button" disabled={busy} onClick={() => void send(false)} className={BUTTON_QUIET}>{words.no}</button>}
      </div>
      <p className="text-slate">{words.until}</p>
      {failed ? <ProblemNotice code={failed.code} text={apiErrorText(t, failed.code)} retry={() => void send(failed.got)} busy={busy} /> : null}
    </div>
  );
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
