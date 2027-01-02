"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";

import { useActing } from "@/lib/acting";
import { browserApi, errorCode } from "@/lib/api/browser";
import type { Reorder } from "@/lib/api/types";
import { recountCart } from "@/lib/cart-count";
import { formatPrice } from "@/lib/format";
import { fill, type Locale, type Messages } from "@/lib/i18n";
import { BUTTON, BUTTON_QUIET, CARD } from "@/lib/ui";
import { priced, type UnitWords } from "@/lib/units";

import { PageLink } from "./PageLink";
import { ProblemNotice } from "./Resilience";

type Text = Pick<Messages["orders"], "reorder" | "reordering" | "reorderLead" | "reorderDone" | "reorderPriceChanged" | "reorderUnavailable" | "reorderChoice" | "reorderChoose" | "reorderNotNow" | "reorderCartFull" | "reorderOtherShops" | "reorderGoToCart" | "reorderFailed">;

/** The product's name in its place, in its own language (D-150). The API says which: this
 * page has no room to find it out. */
export const named = (words: string, line: { title: string; title_lang: string | null }) => {
  const [before, after] = words.split("{title}");
  return <>{before}<span lang={line.title_lang ?? undefined}>{line.title}</span>{after}</>;
};

/** At what was paid, and for the same: three pieces of then are no three kilos (D-215). */
export const sameAsPaid = (line: Reorder["added"][number]) => line.unit_price_santim === line.paid_unit_price_santim && line.unit === line.paid_unit;

// Order again in one tap (blueprint C-19; D-106). The API puts the order's
// items back in the cart at today's prices and says what it could not; the
// cart re-checks everything as always. When every item went in, the buyer
// lands on the cart at once; otherwise this says what changed first.
export function ReorderButton({ orderId, lang, t, units }: { orderId: string; lang: Locale; t: Text; /** All of them: a shop may sell it by another one now. */ units: UnitWords }) {
  const router = useRouter();
  const { busy, act } = useActing({ reads: false });
  // Also until the cart has come: another tap would put everything in again.
  const [adding, setAdding] = useState(false);
  const [failed, setFailed] = useState<string | null>(null);
  const [result, setResult] = useState<Reorder | null>(null);
  const cart = `/${lang}/cart`;
  const reorder = () => act(async () => {
    setAdding(true);
    setFailed(null);
    const { data, error } = await browserApi.POST("/api/v1/me/orders/{order_id}/reorder", {
      params: { path: { order_id: orderId }, query: { lang } },
    });
    if (error || !data) {
      setAdding(false);
      setFailed(errorCode(error));
      return false;
    }
    void recountCart();
    if (data.missing.length === 0 && data.added.every(sameAsPaid)) router.push(cart);
    else setResult(data);
    return true;
  });
  if (result) {
    const changed = result.added.filter((line) => !sameAsPaid(line));
    return (
      <div role="status" className={`${CARD} space-y-2 p-4 text-sm`}>
        {result.added.length ? <p className="font-semibold">{fill(t.reorderDone, { count: result.added.length })}</p> : null}
        {changed.length ? (
          <ul className="list-disc space-y-1 pl-5">
            {changed.map((line) => (
              <li key={line.offer_id}>
                {named(fill(t.reorderPriceChanged, { now: priced(formatPrice(line.unit_price_santim, lang), line.unit, units), paid: priced(formatPrice(line.paid_unit_price_santim, lang), line.paid_unit, units) }), line)}
              </li>
            ))}
          </ul>
        ) : null}
        {result.missing.length ? (
          <ul className="space-y-1">
            {result.missing.map((line) => (
              <li key={line.offer_id} className="text-clay">
                {named({ cart_full: t.reorderCartFull, shop_takes_no_orders: t.reorderNotNow, offer_unavailable: t.reorderUnavailable, choice_needed: t.reorderChoice }[line.reason], line)}
                {line.product_slug ? (
                  <> · <PageLink href={`/${lang}/p/${line.product_slug}`} className="font-semibold underline">{line.reason === "choice_needed" ? t.reorderChoose : t.reorderOtherShops}</PageLink></>
                ) : null}
              </li>
            ))}
          </ul>
        ) : null}
        {result.added.length ? (
          <PageLink href={cart} className={BUTTON}>{t.reorderGoToCart}</PageLink>
        ) : null}
      </div>
    );
  }
  return (
    <div className="space-y-2">
      <button type="button" onClick={() => void reorder()} disabled={busy || adding} className={`${BUTTON_QUIET} w-full sm:w-auto`}>
        {adding ? t.reordering : t.reorder}
      </button>
      <p className="text-sm text-slate">{t.reorderLead}</p>
      {failed ? <ProblemNotice code={failed} text={t.reorderFailed} retry={() => void reorder()} busy={busy} className="text-sm text-clay" /> : null}
    </div>
  );
}
