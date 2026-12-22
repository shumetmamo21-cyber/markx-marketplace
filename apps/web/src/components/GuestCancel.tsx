"use client";

import { useState } from "react";

import { useActing } from "@/lib/acting";
import { browserApi, errorCode } from "@/lib/api/browser";
import { cancelRefusalText, type CancelWords } from "@/lib/guest-cancel";
import type { Locale } from "@/lib/i18n";
import { BUTTON_DANGER } from "@/lib/ui";

import { AskFirst } from "./AskFirst";
import { useSay } from "./Notices";
import { ProblemNotice } from "./Resilience";

type Props = {
  orderId: string;
  partId: string;
  expires: number;
  signature: string;
  lang: Locale;
  words: CancelWords;
  /** Said where the button stood: that it is cancelled, or that the order had
   * moved on before. */
  done: string;
  moved: string;
};

// A guest's cancel button on one shop's part of the tracking page (F-28,
// D-109). It appears only when the API says the part may be cancelled (a
// guest's order the shop has not answered), asks once more, and the API
// checks again: a shop that answered in the meantime wins. The page is then
// read again and says how the order stands; so it does after a first try
// whose answer was lost.
export function GuestCancel({ orderId, partId, expires, signature, lang, words, done, moved }: Props) {
  const { busy, act } = useActing();
  const say = useSay();
  // Null until it is asked for the first time.
  const [asking, setAsking] = useState<boolean | null>(null);
  const [failed, setFailed] = useState<string | null>(null);

  const cancel = () => act(async () => {
    setFailed(null);
    const { error } = await browserApi.POST("/api/v1/track/{order_id}/seller-orders/{seller_order_id}/cancel", {
      params: { path: { order_id: orderId, seller_order_id: partId }, query: { expires, signature, lang } },
    });
    const code = error ? errorCode(error) : "";
    if (code && code !== "order_cannot_be_cancelled") {
      setAsking(false);
      setFailed(code);
      return false;
    }
    say?.(code ? moved : done);
    return true;
  });

  return (
    <div className="space-y-2" data-guest-cancel="">
      <p className="text-sm text-slate">{words.hint}</p>
      {asking ? (
        <AskFirst ask={words.ask} yes={busy ? words.cancelling : words.yes} no={words.no} busy={busy} onYes={() => void cancel()} onNo={() => setAsking(false)} />
      ) : (
        <button
          type="button"
          autoFocus={asking === false}
          disabled={busy}
          onClick={() => {
            setFailed(null);
            setAsking(true);
          }}
          className={BUTTON_DANGER}
        >
          {words.cancel}
        </button>
      )}
      {failed ? <ProblemNotice code={failed} text={cancelRefusalText(words, failed)} retry={() => void cancel()} busy={busy} className="text-clay" /> : null}
    </div>
  );
}
