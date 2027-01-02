"use client";

import type { ReactNode } from "react";

import type { components } from "@/lib/api/schema";
import { howLong } from "@/lib/how-long";
import { fill, type Locale } from "@/lib/i18n";
import { deliveryLabel } from "@/lib/labels";
import { noticeReady } from "@/lib/order-notice";
import { formatPrice } from "@/lib/price";

import { AmountLine } from "./AmountLine";
import { times } from "@/lib/units";

import { type CheckoutText, GoOn, isMade, MadeNote, NextHeading } from "./CheckoutParts";
import { Note } from "./Note";
import { OpeningLine } from "./OpeningLine";
import { OrderNotice } from "./OrderNotice";
import { ShopWords } from "./ShopWords";

type Quote = components["schemas"]["QuoteOut"];

/** The last step, in the place of the total so far: where the order goes and
 * how it is paid, what comes from each shop, how, and what it comes to, all of
 * it as the server priced it; then (`children`) what to read before ordering,
 * and the button with the sum on it. */
export function ReviewStep({ id, title, review: { quote, changed }, to, payment, next, busy, place, lang, t, children }: {
  id: string;
  title: string;
  review: { quote: Quote; changed: boolean };
  to: string | null;
  payment: string;
  next: string;
  busy: boolean;
  place: () => void;
  lang: Locale;
  t: CheckoutText;
  children?: ReactNode;
}) {
  const c = t.checkout;
  // Nothing goes to an address (D-187): it says who comes for it.
  const collected = quote.groups.every((group) => group.delivery_method === "shop_collection");
  return (
    <Note tone="ask" as="section" className="space-y-3" aria-labelledby={id}>
      <NextHeading id={id}>{title}</NextHeading>
      {changed ? <p role="alert" className="font-semibold text-clay">{c.newTotal}</p> : null}
      <div className="space-y-1 text-sm">
        {to ? <p className="wrap-anywhere"><span className="text-slate">{collected ? c.pickUpBy : t.steps.address}: </span>{to}</p> : null}
        <p><span className="text-slate">{t.steps.payment}: </span>{payment}</p>
        {quote.cash_possible || quote.is_digital ? null : <p>{c.transportPay}</p>}
      </div>
      {quote.groups.map((group) => (
        <div key={group.store_slug} className="space-y-1 border-t border-line pt-3">
          <p className="font-semibold">{group.store_name}</p>
          <OpeningLine opening={group.opening} lang={lang} t={t.opening} />
          <ul className="text-sm">
            {group.items.map((item) => (
              <li key={item.offer_id} className="wrap-anywhere">
                {times(item.quantity, item.unit, t.units)} <ShopWords page={lang}>{item.product_name}</ShopWords>{item.variant_label ? ` · ${item.variant_label}` : ""}
                <MadeNote item={item} t={t} />
              </li>
            ))}
          </ul>
          <AmountLine label={t.cart.itemsTotal} amount={formatPrice(group.items_total_santim, lang)} />
          {quote.is_digital ? null : <AmountLine label={`${group.delivery_method === "shop_collection" ? "" : `${c.delivery} · `}${deliveryLabel(t, group.delivery_method)}`} amount={formatPrice(group.delivery_fee_santim, lang)} />}
          {group.promised_hours && !isMade(group) ? <p className="text-sm">{group.to_other_town ? `${fill(c.fromTown, { town: lang === "am" ? group.town_name_am : group.town_name_en })} ` : ""}{fill(c.hours, { time: howLong(group.promised_hours, t) })}</p> : null}
          {quote.groups.length > 1 ? <AmountLine label={c.total} amount={formatPrice(group.total_santim, lang)} sum="part" /> : null}
          <p className="text-sm text-slate">{fill(c.seller, { legal: group.seller_legal_name, address: group.shop_address })}</p>
          {group.return_policy ? <p className="text-sm text-slate">{fill(c.returns, { policy: group.return_policy })}</p> : null}
        </div>
      ))}
      <AmountLine label={c.grandTotal} amount={formatPrice(quote.grand_total_santim, lang)} sum="whole" />
      <p className="text-sm text-slate">{next}</p>
      <OrderNotice notice={quote.notice} id={`${id}-notice`} />
      {children}
      <GoOn busy={busy || !noticeReady(quote.notice)} onClick={place} className="w-full text-lg">
        {busy ? c.placing : `${c.place} · ${formatPrice(quote.grand_total_santim, lang)}`}
      </GoOn>
    </Note>
  );
}
