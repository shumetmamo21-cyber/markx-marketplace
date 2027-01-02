import type { ReactNode } from "react";

import type { components } from "@/lib/api/schema";
import { formatDate, formatDateTime, formatPrice } from "@/lib/format";
import { howLong } from "@/lib/how-long";
import { fill, type Locale, type Messages } from "@/lib/i18n";
import { SHOP } from "@/lib/icons";
import { paymentLabel, statusLabel } from "@/lib/labels";
import { placeName } from "@/lib/my-place";
import { isLost, orderSteps } from "@/lib/order-progress";
import { reasonText } from "@/lib/order-reason";
import { orderTotals } from "@/lib/order-total";
import { CARD, HEADING, LINK } from "@/lib/ui";
import { times } from "@/lib/units";

import { AmountLine, WithAmount } from "./AmountLine";
import { PayNumber } from "./DigitalPay";
import { FoldTitle } from "./Fold";
import { Icon } from "./Icon";
import { MadeToOrderLine } from "./MadeToOrder";
import { Note } from "./Note";
import { OpeningLine } from "./OpeningLine";
import { ProductThumb } from "./ProductThumb";
import { StatusBadge } from "./StatusBadge";
import { Steps } from "./Steps";
import { WeekTable } from "./WeekTable";
import { ShopWords } from "./ShopWords";

// One shop's part of an order, as its buyer sees it on their own order page
// and a guest on the page behind their link (D-124): who sells, where the
// goods are, what was bought and what it comes to, drawn once for both.

type Part = components["schemas"]["BuyerSellerOrderOut"];
type Order = Pick<components["schemas"]["OrderOut"], "items_total_santim" | "delivery_total_santim" | "grand_total_santim" | "seller_orders">;

/** The card of one part: the shop's name, the status in words, and the steps
 * from the order to the goods in the buyer's hands, with the time of each.
 * `first`: what the buyer needs now, before the steps: at the door the code
 * and its warning are on the first screen. `reasons`: say why it ended, or
 * why a delivery failed. Only to the person who ordered: a link to follow an
 * order may be with anybody (D-048). */
export function OrderPart({ part, reasons, lang, t, first, children }: { part: Part; reasons: boolean; lang: Locale; t: Messages; first?: ReactNode; children: ReactNode }) {
  const steps = orderSteps(part);
  const failed = part.status === "delivery_failed";
  const reason = !reasons ? null : failed ? reasonText(t, part.shipment.failure_reason) : steps ? null : reasonText(t, part.closed_reason);
  return (
    <section aria-label={part.store_name} className={`${CARD} space-y-4 p-4`}>
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h2 className={`${HEADING} flex min-w-0 items-center gap-2`}>
          <Icon d={SHOP} className="h-5 w-5 text-highland" />
          <span className="min-w-0 break-words">{part.store_name}</span>
        </h2>
        <StatusBadge status={part.status} delivery={part.delivery_method} t={t} />
      </div>
      {part.status === "placed" ? <OpeningLine opening={part.opening} lang={lang} t={t.opening} /> : null}
      {reason ? <p className="whitespace-pre-line break-words text-sm">{reason}</p> : null}
      {failed ? <p className="text-sm font-semibold">{t.orders.failedNext}</p> : null}
      {first}
      {steps ? (
        <Steps
          of="order"
          label={t.steps.order}
          done={t.steps.done}
          steps={steps.map((step) => ({ id: step.id, name: t.steps[step.id], state: step.state, note: step.at ? formatDateTime(step.at, lang) : null }))}
        />
      ) : null}
      {children}
    </section>
  );
}

/** The one-time code the buyer gives for the goods (C-15), large. */
export function HandoverCode({ code, t }: { code: string; t: Messages["orders"] }) {
  return (
    <Note tone="good" strong className="@container space-y-2" data-handover-code="">
      <p className="font-bold">{t.handoverTitle}</p>
      {/* With very large letters it still stands on one line. */}
      <p className="price text-center text-4xl tracking-[0.3em] @max-[12.5rem]:text-xl @max-[12.5rem]:tracking-normal" aria-label={code.split("").join(" ")}>{code}</p>
      <p className="text-sm">{t.handoverWarning}</p>
    </Note>
  );
}

/** Goods that come from another town, or by bus (D-180): with whom, the number to call and the day;
 * and, where nobody comes to the door, what to do when they are there, in this order: look, pay,
 * and only then the code. */
export function FarWay({ part, lang, t }: { part: Part; lang: Locale; t: Messages }) {
  const { shipment, pay_to: to } = part;
  const o = t.orders;
  if (part.status !== "out_for_delivery" || !shipment.arrives_on) return null;
  const name = shipment.courier_name ?? shipment.rider_name;
  const phone = shipment.courier_phone ?? shipment.rider_phone;
  const byTransport = shipment.method === "transport";
  const amount = formatPrice(part.total_santim, lang);
  return (
    <Note tone="ask" className="space-y-3" data-far-way="">
      <h3 className="font-bold">{o.farTitle}</h3>
      <div className="text-sm">
        {name ? <p className="wrap-anywhere">{fill(o.farWith, { name })}</p> : null}
        {phone ? <p><a href={`tel:${phone.replace(/[^+0-9]/g, "")}`} className={LINK}>{fill(o.farCall, { phone })}</a></p> : null}
        <p className="font-semibold">{fill(o.farDay, { date: formatDate(shipment.arrives_on, lang) })}</p>
      </div>
      {byTransport ? (
        <ol className="list-decimal space-y-2 pl-5 text-sm">
          <li>{o.far1}</li>
          <li className="font-semibold">{o.far2}</li>
          {part.paid_at ? null : (
            <li>
              {fill(to ? o.far3 : o.far3ask, { amount })}
              {to?.account_number ? (
                <span className="block space-y-1 pt-1">
                  <span className="block">{to.kind === "bank" ? to.bank_name : t.checkout.pay_telebirr} · {fill(t.digitalPay.nameOnIt, { name: to.account_name })}</span>
                  <PayNumber to={to} t={{ copyNumber: t.digitalPay.copyNumber, copied: t.digitalPay.copied }} />
                </span>
              ) : null}
            </li>
          )}
          <li>{o.far4}</li>
        </ol>
      ) : null}
      {byTransport ? <p className="text-sm">{o.farWrong}</p> : null}
    </Note>
  );
}

/** Goods that the buyer picks up (D-182): where the shop is, and when it is open. The code stands above
 * once the shop has packed them. */
export function PickUpHere({ part, codeHere = true, lang, t }: { part: Part; /** Whether this page shows the code once the goods are packed. */ codeHere?: boolean; lang: Locale; t: Messages }) {
  const here = part.pick_up;
  const o = t.orders;
  if (!here) return null;
  const at = typeof here.latitude === "number" && typeof here.longitude === "number" ? `${here.latitude}/${here.longitude}` : "";
  return (
    <Note className="space-y-2 text-sm" data-pick-up="">
      <h3 className="text-base font-bold">{o.pickUpTitle}</h3>
      <p className="font-semibold wrap-anywhere">{here.address} · {placeName({ en: here.town_name_en, am: here.town_name_am }, lang)}</p>
      {at ? <p><a href={`https://www.openstreetmap.org/?mlat=${here.latitude}&mlon=${here.longitude}#map=18/${at}`} target="_blank" rel="noopener noreferrer" className={LINK}>{o.pickUpMap}</a></p> : null}
      <OpeningLine opening={here.opening} lang={lang} t={t.opening} />
      {here.week ? <WeekTable week={here.week} lang={lang} t={t.hours} /> : null}
      {here.working_hours ? <p className="whitespace-pre-line wrap-anywhere">{here.working_hours}</p> : null}
      {part.status === "confirmed" ? <p>{codeHere ? o.pickUpWait : o.pickUpWaitElsewhere}</p> : part.handover_code ? null : <p>{o.pickUpCodeElsewhere}</p>}
    </Note>
  );
}

/** Whom to call and when to expect the goods, once the shop has confirmed:
 * the rider only while the goods are on their way, and no hours beside the
 * day something made to order will be ready. */
export function OrderContact({ part, lang, t, time }: { part: Part; lang: Locale; t: Messages["orders"]; time: Messages["time"] }) {
  const { seller_contact: shop, shipment } = part;
  // Once it is on its way to another town the day stands above (`FarWay`).
  const promised = shipment.promised_hours && !part.ready_by && !(shipment.arrives_on && part.status === "out_for_delivery") && !part.is_late && ["confirmed", "ready", "out_for_delivery"].includes(part.status);
  const rider = part.status === "out_for_delivery" && !shipment.arrives_on && (shipment.rider_name || shipment.rider_phone);
  if (!shop && !rider && !promised && !part.ready_by && !part.is_late && !part.last_day) return null;
  return (
    <div className="space-y-1 text-sm">
      {part.ready_by ? <p className="font-semibold text-pine">{fill(t.readyBy, { date: formatDate(part.ready_by, lang) })}</p> : null}
      {shipment.to_other_town ? <p>{fill(t.fromTown, { town: lang === "am" ? part.town_name_am : part.town_name_en })}</p> : null}
      {promised ? <p>{fill(t.expected, { time: howLong(shipment.promised_hours ?? 24, { time }) })}</p> : null}
      {/* Not sent in the time that was promised: what is true, and what the buyer can do (D-184). */}
      {part.is_late ? <p className="font-semibold text-clay" data-late="">{part.can_cancel ? t.late : t.lateCall}</p> : null}
      {part.last_day ? <p data-kept-until="">{fill(t.keptUntil, { day: formatDate(part.last_day, lang) })}</p> : null}
      {rider ? (
        <p>{fill(t.rider, { name: shipment.rider_name ?? "", phone: shipment.rider_phone ?? "" })}</p>
      ) : null}
      {shop ? (
        <>
          <p><a href={`tel:${shop.phone}`} className="inline-flex min-h-12 items-center font-semibold text-highland underline">{fill(t.sellerContact, { phone: shop.phone })}</a></p>
          {part.pick_up ? null : <p className="text-slate">{fill(t.shopAddress, { address: shop.shop_address })}</p>}
        </>
      ) : null}
    </div>
  );
}

/** What the shop gave back of a sale that stands. Of one that came to nothing the page says that there is
 * nothing to pay: nobody knows whether it had been paid. */
const givenBack = (part: Pick<Part, "status" | "given_back_santim">) => (part.status === "completed" ? part.given_back_santim : 0);

/** What was bought from this shop, and what it comes to. */
export function OrderItems({ part, digital, lang, t }: { part: Part; digital: boolean; lang: Locale; t: Messages }) {
  const o = t.orders;
  // Nobody pays for what came to nothing.
  const paidBy = part.payment_method && (part.paid_at || !isLost(part.status)) ? paymentLabel(t, part.payment_method, part.delivery_method) : null;
  const comesBy = t.checkout[`method_${part.delivery_method}` as "method_seller_rider"] ?? part.delivery_method;
  return (
    <div className="space-y-3 border-t border-line pt-3">
      <h3 className="font-semibold">{o.items}</h3>
      <ul className="space-y-3 text-sm">
        {part.items.map((item) => (
          <li key={item.id} className="flex flex-wrap items-start gap-3">
            <ProductThumb url={item.thumb_url} />
            <WithAmount amount={formatPrice(item.line_total_santim, lang)}>
              {times(item.quantity, item.unit, t.units)} <ShopWords page={lang}>{item.title}</ShopWords>{item.variant_label ? ` (${item.variant_label})` : ""}
              <MadeToOrderLine days={item.made_to_order_days} note={item.buyer_note} words={{ madeToOrder: o.madeToOrder, note: o.buyerNote }} />
              {item.digital_delivery ? <span className="block font-semibold text-pine">{t.digital[`badge_${item.digital_delivery}`]}</span> : null}
            </WithAmount>
          </li>
        ))}
      </ul>
      <div className="space-y-1 border-t border-line pt-3">
        {digital ? <p className="text-sm text-slate">{t.digital.noDelivery}</p> : (
          <>
            <AmountLine label={t.cart.itemsTotal} amount={formatPrice(part.items_total_santim, lang)} />
            {/* What is picked up is no delivery (D-187). */}
            <AmountLine label={part.delivery_method === "shop_collection" ? comesBy : `${o.deliveryFee} · ${comesBy}`} amount={formatPrice(part.delivery_fee_santim, lang)} />
          </>
        )}
        <AmountLine label={o.partTotal} amount={formatPrice(part.total_santim, lang)} sum="part" />
        {/* As on the shop's page: what ended a problem, once it has (D-176). */}
        {givenBack(part) ? <AmountLine label={o.givenBack} amount={formatPrice(givenBack(part), lang)} /> : null}
        {paidBy ? <p className="text-sm text-slate">{fill(o.payment, { method: paidBy })}{part.paid_at ? ` · ${o.paidAt}` : ""}</p> : null}
      </div>
    </div>
  );
}

/** What an order comes to, or that there is nothing to pay for it any more. */
export function orderTotalText(order: Parameters<typeof orderTotals>[0], lang: Locale, t: Messages["orders"]): string {
  const { total, nothing } = orderTotals(order);
  return nothing ? t.nothingToPay : fill(t.total, { total: formatPrice(total, lang) });
}

/** What an order from several shops comes to: every part as it was ordered,
 * and what came to nothing of it taken off again. */
export function WholeOrder({ order, lang, t }: { order: Order; lang: Locale; t: Messages }) {
  if (order.seller_orders.length < 2) return null;
  const { lost, total } = orderTotals(order);
  const back = order.seller_orders.reduce((sum, part) => sum + givenBack(part), 0);
  return (
    <section aria-labelledby="whole" className={`${CARD} space-y-1 p-4`}>
      <h2 id="whole" className={HEADING}>{t.orders.wholeTitle}</h2>
      <AmountLine label={t.cart.itemsTotal} amount={formatPrice(order.items_total_santim, lang)} />
      <AmountLine label={order.seller_orders.every((part) => part.delivery_method === "shop_collection") ? t.checkout.method_shop_collection : t.orders.deliveryFee} amount={formatPrice(order.delivery_total_santim, lang)} />
      {lost ? <AmountLine label={t.orders.lostParts} amount={`−${formatPrice(lost, lang)}`} /> : null}
      <AmountLine label={t.checkout.grandTotal} amount={formatPrice(total, lang)} sum="whole" />
      {back ? <AmountLine label={t.orders.givenBack} amount={formatPrice(back, lang)} /> : null}
    </section>
  );
}

/** Everything that happened to this part, the oldest first, folded away. */
export function OrderHistory({ part, reasons, lang, t }: { part: Part; reasons: boolean; lang: Locale; t: Messages }) {
  return (
    <details className="border-t border-line pt-1">
      <FoldTitle>{t.orders.timeline}</FoldTitle>
      <ol className="space-y-2 border-l-2 border-line pl-4 text-sm">
        {part.events.map((event, index) => {
          const reason = reasons ? reasonText(t, event.reason) : null;
          return (
            <li key={`${event.to_status}-${index}`}>
              <span className="font-semibold">{statusLabel(t, event.to_status, part.delivery_method)}</span>
              <span className="text-slate"> · {formatDateTime(event.occurred_at, lang)}{event.actor_type === "rider" ? ` · ${t.orders.byRider}` : null}</span>
              {reason ? <span className="block break-words text-slate">{reason}</span> : null}
            </li>
          );
        })}
      </ol>
    </details>
  );
}
