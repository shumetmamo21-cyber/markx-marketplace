"use client";

import { useState } from "react";

import { useActing } from "@/lib/acting";
import { browserApi, errorCode } from "@/lib/api/browser";
import { apiErrorText, type ErrorTexts, type Messages } from "@/lib/i18n";
import { AREA, BUTTON, BUTTON_QUIET } from "@/lib/ui";

import { useSay } from "./Notices";
import type { Whose } from "./ReceivedForms";
import { ProblemNotice } from "./Resilience";

type Buyer = Exclude<Whose, { sellerId: string }>;
type Words = Pick<Messages["settle"], "yes" | "no" | "noWords" | "noSend" | "back" | "itIsThere" | "notYet" | "thereAlready" | "saidYes" | "saidNo" | "ended" | "saidNotYet" | "moved">;
/** The page is not what it was: it is read again and says how the problem stands. */
const MOVED = ["problem_offer_changed", "problem_already_resolved", "problem_nothing_to_confirm"];

const of = (whose: Buyer) => ({ order_id: whose.orderId, seller_order_id: whose.partId });

function answer(whose: Buyer, body: { yes: boolean; offer_number: number; words: string | null }) {
  return "signature" in whose
    ? browserApi.POST("/api/v1/track/{order_id}/seller-orders/{seller_order_id}/problem/answer", { params: { path: of(whose), query: { expires: whose.expires, signature: whose.signature } }, body })
    : browserApi.POST("/api/v1/me/orders/{order_id}/seller-orders/{seller_order_id}/problem/answer", { params: { path: of(whose) }, body });
}

function done(whose: Buyer, yes: boolean) {
  return "signature" in whose
    ? browserApi.POST("/api/v1/track/{order_id}/seller-orders/{seller_order_id}/problem/done", { params: { path: of(whose), query: { expires: whose.expires, signature: whose.signature } }, body: { yes } })
    : browserApi.POST("/api/v1/me/orders/{order_id}/seller-orders/{seller_order_id}/problem/done", { params: { path: of(whose) }, body: { yes } });
}

// What the buyer says to a problem that is being settled (D-176): yes or no to the shop's offer, and later
// whether it is there. The page is read again afterwards, so what it led to is said above (`Notices`).
// `offer`: the number of the one on this page; a newer one is not agreed to unread.
export function ProblemSteps({ whose, kind, offer, words: w, t }: { whose: Buyer; kind: "offer" | "doing" | "check" | "late"; offer: number; words: Words; t: ErrorTexts }) {
  const { busy, act } = useActing();
  const say = useSay();
  const [saysNo, setSaysNo] = useState(false);
  const [failed, setFailed] = useState<{ code: string; retry: () => void } | null>(null);
  const send = (run: () => Promise<{ error?: unknown }>, said: string) => act(async () => {
    setFailed(null);
    say?.("");
    const { error } = await run();
    const code = error ? errorCode(error) : "";
    if (code && !MOVED.includes(code)) {
      setFailed({ code, retry: () => void send(run, said) });
      return false;
    }
    setSaysNo(false);
    say?.(code ? w.moved : said, Boolean(code));
    return true;
  });
  const problem = failed ? <ProblemNotice code={failed.code} text={apiErrorText(t, failed.code)} retry={failed.retry} busy={busy} /> : null;
  if (kind !== "offer") {
    return (
      <div className="space-y-2" data-is-it-there="">
        <div className="flex flex-wrap gap-2">
          <button type="button" disabled={busy} onClick={() => void send(() => done(whose, true), w.ended)} className={kind === "check" ? BUTTON : BUTTON_QUIET}>{kind === "check" ? w.itIsThere : w.thereAlready}</button>
          {kind === "check" ? <button type="button" disabled={busy} onClick={() => void send(() => done(whose, false), w.saidNotYet)} className={BUTTON_QUIET}>{w.notYet}</button> : null}
        </div>
        {problem}
      </div>
    );
  }
  return (
    <div className="space-y-3" data-offer={offer}>
      {saysNo ? (
        <form
          className="space-y-2"
          onSubmit={(event) => {
            event.preventDefault();
            const words = String(new FormData(event.currentTarget).get("words") ?? "").trim() || null;
            void send(() => answer(whose, { yes: false, offer_number: offer, words }), w.saidNo);
          }}
        >
          <label className="block space-y-1">
            <span className="font-semibold">{w.noWords}</span>
            <textarea name="words" autoFocus minLength={3} maxLength={2000} rows={2} className={AREA} />
          </label>
          <div className="flex flex-wrap gap-2">
            <button type="submit" disabled={busy} className={BUTTON}>{w.noSend}</button>
            <button type="button" disabled={busy} onClick={() => setSaysNo(false)} className={BUTTON_QUIET}>{w.back}</button>
          </div>
        </form>
      ) : (
        <div className="flex flex-wrap gap-2">
          <button type="button" disabled={busy} onClick={() => void send(() => answer(whose, { yes: true, offer_number: offer, words: null }), w.saidYes)} className={BUTTON}>{w.yes}</button>
          <button type="button" disabled={busy} onClick={() => setSaysNo(true)} className={BUTTON_QUIET}>{w.no}</button>
        </div>
      )}
      {problem}
    </div>
  );
}
