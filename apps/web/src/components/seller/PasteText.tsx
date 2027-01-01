"use client";

import { useRef, useState } from "react";

import { browserApi, errorCode } from "@/lib/api/browser";
import { apiErrorText, fill } from "@/lib/i18n";
import type { ListingErrors } from "@/lib/listing-errors";
import type { ListingValues } from "@/lib/listing-draft";
import { fromPasted, type PasteWords } from "@/lib/posts";
import { AREA, BUTTON_QUIET, CARD } from "@/lib/ui";

import { FoldTitle } from "../Fold";
import { ProblemNotice } from "../Resilience";

const ASKS = { price: "m_price", prices: "m_prices", price_unclear: "m_prices", category: "m_category", title: "m_title", no_goods: "m_title", several: "m_several", sold: "m_sold", colours: "m_colours" } as const;

// "Paste the text of your post" (D-210): for a shop that sells on TikTok or Facebook, or has not brought its
// posts by the bot. MarkX fills in what it can read; the shop looks at it and publishes as always.
export function PasteText({ sellerId, typed, onRead, t }: { sellerId: string; typed: () => ListingValues; onRead: (values: ListingValues) => void; t: { posts: PasteWords; apiErrors: ListingErrors } }) {
  const p = t.posts;
  const field = useRef<HTMLTextAreaElement>(null);
  const [busy, setBusy] = useState(false);
  const [refused, setRefused] = useState("");
  const [said, setSaid] = useState<{ asks: string[]; left: string[] } | null>(null);
  const read = async () => {
    const text = field.current?.value.trim() ?? "";
    if (!text) return field.current?.focus();
    setBusy(true);
    setRefused("");
    const { data, error } = await browserApi.POST("/api/v1/seller/{seller_id}/posts/read", { params: { path: { seller_id: sellerId } }, body: { text } });
    setBusy(false);
    if (!data) return setRefused(errorCode(error));
    setSaid({ asks: [...new Set(data.asks.flatMap((ask) => (ask in ASKS ? [p[ASKS[ask as keyof typeof ASKS]]] : [])))], left: data.left_out });
    onRead(fromPasted(data, typed()));
  };
  return (
    <details className={`${CARD} space-y-3 p-4`} data-paste="">
      <FoldTitle>{p.pasteTitle}</FoldTitle>
      <p className="text-sm text-slate">{p.pasteLead}</p>
      <textarea ref={field} aria-label={p.pasteTitle} rows={5} maxLength={4096} className={AREA} />
      <button type="button" disabled={busy} onClick={() => void read()} className={BUTTON_QUIET}>{p.pasteRead}</button>
      {refused ? <ProblemNotice code={refused} text={apiErrorText(t, refused)} retry={() => void read()} busy={busy} /> : null}
      <div role="status">
        {said ? (
          <>
            <p className="font-semibold">{p.pasteDone}</p>
            {said.asks.length ? <p>{fill(p.pasteAsks, { what: said.asks.join("; ") })}</p> : null}
            {said.left.length ? <p className="text-sm wrap-anywhere">{fill(p.pasteLeft, { what: said.left.join(" · ") })}</p> : null}
          </>
        ) : null}
      </div>
    </details>
  );
}
