"use client";

import { type ReactNode, useEffect, useRef, useState } from "react";

import { useActing } from "@/lib/acting";
import { browserApi, errorCode } from "@/lib/api/browser";
import { apiErrorText, type ErrorTexts } from "@/lib/i18n";
import { BUTTON, HEADING } from "@/lib/ui";

import { Note } from "../Note";
import { ProblemNotice } from "../Resilience";

/** Products that are hidden, or soon will be, because nobody confirmed their prices
 * (D-139): the message's own words, and one press. After it the page is read anew and
 * there is nothing left to confirm: `words` is empty then. What the press did stays, said
 * where it was, and whoever hears the page read is taken there. */
export function PricesBox({ sellerId, words, hidden, title, label, doneText, children, t }: { sellerId: string; words: string | null; hidden: boolean; title: string; label: string; doneText: string; children: ReactNode; t: ErrorTexts }) {
  const { busy, act } = useActing();
  const [done, setDone] = useState<number | null>(null);
  const [failed, setFailed] = useState("");
  const said = useRef<HTMLParagraphElement>(null);
  const confirm = () => act(async () => {
    setFailed("");
    const { data, error } = await browserApi.POST("/api/v1/seller/{seller_id}/offers/check-in", { params: { path: { seller_id: sellerId } }, body: {} });
    if (data) setDone(data.confirmed);
    else setFailed(errorCode(error));
    return Boolean(data);
  });
  useEffect(() => {
    if (done !== null) said.current?.focus();
  }, [done]);
  // The same place and the same line before and after, so that it is read out.
  const line = <p ref={said} role="status" tabIndex={-1} className={done === null ? "sr-only" : "rounded-card border border-highland bg-mint p-4 font-semibold text-highland"}>{done === null ? "" : doneText.replace("{count}", String(done))}</p>;
  return (
    <div data-prices="">
      {words && done === null ? (
        <Note tone={hidden ? "problem" : "ask"} strong as="section" aria-labelledby="prices" className="space-y-3">
          <h2 id="prices" className={HEADING}>{title}</h2>
          <p>{words}</p>
          <div className="flex flex-wrap items-center gap-x-4 gap-y-1">
            <button type="button" disabled={busy} onClick={confirm} className={`${BUTTON} w-full sm:w-auto`}>{label}</button>
            {children}
          </div>
          {failed ? <ProblemNotice code={failed} text={apiErrorText(t, failed)} retry={() => void confirm()} busy={busy} className="text-sm font-semibold text-clay" /> : null}
        </Note>
      ) : null}
      {line}
    </div>
  );
}
