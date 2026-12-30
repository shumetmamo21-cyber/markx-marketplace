"use client";

import { useState } from "react";

import { useActing } from "@/lib/acting";
import { browserApi, errorCode } from "@/lib/api/browser";
import type { components } from "@/lib/api/schema";
import { apiErrorText, type ErrorTexts, fill, type Locale } from "@/lib/i18n";
import type { SendTooWords } from "@/lib/place-words";
import { BUTTON, BUTTON_QUIET, HEADING } from "@/lib/ui";

import { DoneLine } from "../DoneLine";
import { Note } from "../Note";
import { ProductThumb } from "../ProductThumb";
import { ProblemNotice } from "../Resilience";
import { ShopWords } from "../ShopWords";

type Product = components["schemas"]["PickUpOnlyOut"];
type Answer = components["schemas"]["SendTooIn"];

/** "12 of your products are for pick-up only. Send them too?" (D-182): asked once, when the shop has said
 * where it sends. One press sends all of them; the shop can choose some, or leave them as they are. Nothing
 * changes without its answer. `count`: how many it is asked about; 0 when there is nothing to ask. */
export function SendThemToo({ sellerId, count, lang, t }: { sellerId: string; count: number; lang: Locale; t: ErrorTexts & { sending: SendTooWords } }) {
  const w = t.sending;
  const { busy, act } = useActing();
  const [list, setList] = useState<Product[] | null>(null);
  const [failed, setFailed] = useState<{ code: string; again: () => void } | null>(null);
  const [done, setDone] = useState<string | null>(null);
  const path = { path: { seller_id: sellerId } };
  if (done !== null) return <DoneLine words={done} />;
  if (!count) return null;
  const answer = (body: Answer) => act(async () => {
    setFailed(null);
    const { data, error } = await browserApi.POST("/api/v1/seller/{seller_id}/delivery/pick-up-only", { params: path, body });
    if (data) setDone(data.sent === 0 ? w.askedNone : data.sent === 1 ? w.askedOne : fill(w.askedSent, { count: data.sent }));
    else setFailed({ code: errorCode(error), again: () => void answer(body) });
    return !error;
  });
  const choose = async () => {
    setFailed(null);
    const { data, error } = await browserApi.GET("/api/v1/seller/{seller_id}/delivery/pick-up-only", { params: { ...path, query: { lang } } });
    if (data) setList(data);
    else setFailed({ code: errorCode(error), again: () => void choose() });
  };
  return (
    <Note tone="ask" as="section" id="send-too" aria-labelledby="send-too-title" className="space-y-3">
      <h2 id="send-too-title" className={HEADING}>{count === 1 ? w.askTitleOne : fill(w.askTitle, { count })}</h2>
      <p className="text-sm">{w.askLead}</p>
      {list ? (
        <form
          className="space-y-3"
          onSubmit={(event) => {
            event.preventDefault();
            void answer({ which: "chosen", offer_ids: new FormData(event.currentTarget).getAll("offer").map(String) });
          }}
        >
          <fieldset>
            <legend className="sr-only">{w.askChoose}</legend>
            <ul className="divide-y divide-line">
              {list.map((one, at) => (
                <li key={one.offer_id}>
                  <label className="flex min-h-12 items-center gap-3 py-1">
                    <input type="checkbox" name="offer" value={one.offer_id} autoFocus={at === 0} className="h-5 w-5 shrink-0" />
                    <ProductThumb url={one.thumb_url} size={48} />
                    <span className="min-w-0 flex-1 text-sm wrap-anywhere"><ShopWords page={lang}>{one.name}</ShopWords>{one.variant_label ? ` · ${one.variant_label}` : ""}</span>
                  </label>
                </li>
              ))}
            </ul>
          </fieldset>
          <button type="submit" disabled={busy} className={BUTTON}>{w.askThese}</button>
        </form>
      ) : null}
      <div className="flex flex-wrap gap-2">
        {list ? null : <button type="button" disabled={busy} onClick={() => void answer({ which: "all", offer_ids: [] })} className={BUTTON}>{count === 1 ? w.askOne : w.askAll}</button>}
        {list || count === 1 ? null : <button type="button" disabled={busy} onClick={() => void choose()} className={BUTTON_QUIET}>{w.askChoose}</button>}
        <button type="button" disabled={busy} onClick={() => void answer({ which: "none", offer_ids: [] })} className={BUTTON_QUIET}>{w.askNone}</button>
      </div>
      {failed ? <ProblemNotice code={failed.code} text={apiErrorText(t, failed.code)} retry={failed.again} busy={busy} /> : null}
    </Note>
  );
}
