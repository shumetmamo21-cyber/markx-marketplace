"use client";

import { useState } from "react";

import { useActing } from "@/lib/acting";
import { browserApi, errorCode } from "@/lib/api/browser";
import type { components } from "@/lib/api/schema";
import { amountToSantim, santimAsTyped } from "@/lib/amounts";
import { apiErrorText, type ErrorTexts, fill } from "@/lib/i18n";
import type { Item, ShopProblemWords } from "@/lib/settling";
import { AREA, BUTTON, BUTTON_QUIET, FIELD } from "@/lib/ui";
import { times, type UnitWords } from "@/lib/units";
import { type SizedGoods, sizesChosen } from "@/lib/which-size";
import { wrongAt } from "@/lib/wrong-at";

import { useSay } from "../Notices";
import { WhichSize } from "../WhichSize";
import { ProblemNotice } from "../Resilience";

type Answer = components["schemas"]["ShopAnswerIn"];
type Way = Answer["way"];
type Of = { sellerId: string; partId: string };
type Props = { of: Of; words: ShopProblemWords; t: ErrorTexts };
/** The page is older than the problem: it is read again and says how it stands. */
const MOVED = ["problem_answer_over", "problem_nothing_to_do", "problem_already_resolved", "goods_not_back"];

function useSend(w: ShopProblemWords) {
  const { busy, act } = useActing();
  const say = useSay();
  const [failed, setFailed] = useState<string | null>(null);
  const send = (run: () => Promise<{ error?: unknown }>, said: string) => act(async () => {
    setFailed(null);
    say?.("");
    const { error } = await run();
    const code = error ? errorCode(error) : "";
    if (code && !MOVED.includes(code)) {
      setFailed(code);
      return false;
    }
    say?.(code ? w.moved : said, Boolean(code));
    return true;
  });
  return { busy, failed, send };
}

// The shop's answer to a problem (S-16, D-176): four ways, and what belongs to the one that is chosen. It
// can be changed until the buyer has answered: then the form is behind a button (`before`).
export function ShopAnswer({ of, goods = [], before, pieceLeft, digital, all, below, words: w, t }: Props & { goods?: SizedGoods[]; before: { way: Way; amount_santim?: number | null; goods_back: boolean; reason?: string | null } | null; pieceLeft: boolean; digital: boolean; all: string; below: number }) {
  const { busy, failed, send } = useSend(w);
  const [open, setOpen] = useState(!before);
  const [way, setWay] = useState<Way | null>(before?.way ?? null);
  if (!open) return <button type="button" disabled={busy} onClick={() => setOpen(true)} className={BUTTON_QUIET}>{w.shopChange}</button>;
  const ways: [Way, string, string | null][] = [
    ["another_piece", digital ? w.offerDigital : w.offerPiece, pieceLeft ? null : w.noPiece],
    ["part_back", w.offerPart, w.offerPartHint],
    ["all_back", all, w.offerAllHint],
    ["none", w.offerNone, w.offerNoneHint],
  ];
  return (
    <form
      className="space-y-3"
      data-shop-answer=""
      onSubmit={(event) => {
        event.preventDefault();
        if (!way) return;
        const form = new FormData(event.currentTarget);
        const amount = way === "part_back" ? amountToSantim(String(form.get("amount") ?? "")) : null;
        if (way === "part_back" && (!amount || amount >= below)) return wrongAt(event.currentTarget, "amount", w.badPart);
        void send(async () => {
          const answer = await browserApi.POST("/api/v1/seller/{seller_id}/orders/{seller_order_id}/problem/answer", {
            params: { path: { seller_id: of.sellerId, seller_order_id: of.partId } },
            body: { way, amount_santim: amount, goods_back: form.get("goods_back") === "on", reason: String(form.get("reason") ?? "").trim() || null, sizes: way === "another_piece" && goods.length ? sizesChosen(goods, form) : null },
          });
          if (!answer.error) setOpen(false);
          return answer;
        }, w.offerSent);
      }}
    >
      <fieldset className="space-y-1">
        <legend className="sr-only">{w.shopTitle}</legend>
        {ways.map(([one, text, hint]) => (
          <div key={one}>
            <label className="flex min-h-12 items-center gap-3">
              <input type="radio" name="way" value={one} required checked={way === one} disabled={one === "another_piece" && !pieceLeft} onChange={() => setWay(one)} className="h-5 w-5 shrink-0" />
              <span className="font-semibold">{text}</span>
            </label>
            {hint && (way === one || (one === "another_piece" && !pieceLeft)) ? <p className="pb-1 pl-8 text-slate">{hint}</p> : null}
            {way === one && one === "another_piece" ? <div className="space-y-2 pl-8"><WhichSize goods={goods} ask={w.sendWhich} left={w.sizeFree} /></div> : null}
            {way === one && one === "part_back" ? (
              <label className="block space-y-1 pl-8">
                <span className="font-semibold">{w.offerPartHow}</span>
                <input name="amount" required inputMode="decimal" autoComplete="off" defaultValue={before?.way === "part_back" && before.amount_santim ? santimAsTyped(before.amount_santim) : ""} className={FIELD} />
              </label>
            ) : null}
            {way === one && one === "all_back" && !digital ? (
              <label className="flex min-h-12 items-center gap-3 pl-8"><input type="checkbox" name="goods_back" defaultChecked={before?.goods_back} className="h-5 w-5 shrink-0" />{w.offerGoodsBack}</label>
            ) : null}
          </div>
        ))}
      </fieldset>
      {way ? (
        <label className="block space-y-1">
          <span className="font-semibold">{way === "none" ? w.offerWordsNone : w.offerWords}</span>
          <textarea key={way === "none" ? "none" : "some"} name="reason" required={way === "none"} minLength={3} maxLength={500} rows={2} defaultValue={before?.reason ?? ""} className={AREA} />
        </label>
      ) : null}
      {failed ? <ProblemNotice code={failed} text={failed === "problem_amount" ? w.badPart : apiErrorText(t, failed)} retry="submit" busy={busy} /> : null}
      <div className="flex flex-wrap gap-2">
        <button type="submit" disabled={busy} className={BUTTON}>{w.offerSend}</button>
        {before ? <button type="button" disabled={busy} onClick={() => setOpen(false)} className={BUTTON_QUIET}>{w.back}</button> : null}
      </div>
    </form>
  );
}

/** "I have paid it back", or "the other piece is there": with the new key of each line that had one. */
export function ShopDone({ of, piece, keys, words: w, t }: Props & { piece: boolean; keys: Item[] }) {
  const { busy, failed, send } = useSend(w);
  return (
    <form
      className="space-y-3"
      data-shop-done=""
      onSubmit={(event) => {
        event.preventDefault();
        const form = new FormData(event.currentTarget);
        void send(() => browserApi.POST("/api/v1/seller/{seller_id}/orders/{seller_order_id}/problem/done", {
          params: { path: { seller_id: of.sellerId, seller_order_id: of.partId } },
          body: { digital_keys: Object.fromEntries(keys.map((item) => [item.id, String(form.get(item.id) ?? "").trim()])) },
        }), w.saidDone);
      }}
    >
      {keys.map((item) => (
        <label key={item.id} className="block space-y-1">
          <span className="font-semibold wrap-anywhere">{fill(w.keyFor, { title: item.title })}</span>
          <input name={item.id} required maxLength={500} autoComplete="off" autoCapitalize="none" spellCheck={false} className={FIELD} />
        </label>
      ))}
      {failed ? <ProblemNotice code={failed} text={apiErrorText(t, failed)} retry="submit" busy={busy} /> : null}
      <button type="submit" disabled={busy} className={BUTTON}>{piece ? w.pieceThere : w.paidBack}</button>
    </form>
  );
}

/** Which of the goods that came back are good to sell again: only those are on sale again. */
export function GoodsBack({ of, items, units, words: w, t }: Props & { items: Item[]; units: UnitWords }) {
  const { busy, failed, send } = useSend(w);
  const [marked, setMarked] = useState<string[]>([]);
  const say = (good: string[]) => void send(() => browserApi.POST("/api/v1/seller/{seller_id}/orders/{seller_order_id}/problem/goods-good", {
    params: { path: { seller_id: of.sellerId, seller_order_id: of.partId } }, body: { order_item_ids: good },
  }), w.goodsSaid);
  return (
    <div className="space-y-2" data-goods-back="">
      {items.map((item) => (
        <label key={item.id} className="flex min-h-12 items-center gap-3">
          <input type="checkbox" checked={marked.includes(item.id)} onChange={(event) => setMarked(event.target.checked ? [...marked, item.id] : marked.filter((one) => one !== item.id))} className="h-5 w-5 shrink-0" />
          <span className="min-w-0 wrap-anywhere">{times(item.quantity, item.unit, units)} {item.title}{item.variant_label ? ` (${item.variant_label})` : ""}</span>
        </label>
      ))}
      {failed ? <ProblemNotice code={failed} text={apiErrorText(t, failed)} retry={() => say(marked)} busy={busy} /> : null}
      <div className="flex flex-wrap gap-2">
        <button type="button" disabled={busy || !marked.length} onClick={() => say(marked)} className={BUTTON}>{w.goodsGood}</button>
        <button type="button" disabled={busy} onClick={() => say([])} className={BUTTON_QUIET}>{w.goodsNone}</button>
      </div>
    </div>
  );
}
