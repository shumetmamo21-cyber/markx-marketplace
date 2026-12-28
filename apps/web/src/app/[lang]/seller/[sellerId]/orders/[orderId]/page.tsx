import { headers } from "next/headers";
import { notFound } from "next/navigation";
import { cache } from "react";

import { AmountLine, WithAmount } from "@/components/AmountLine";
import { Countdown } from "@/components/Countdown";
import { FoldTitle } from "@/components/Fold";
import { Icon } from "@/components/Icon";
import { Notices } from "@/components/Notices";
import { PhotoUpload } from "@/components/PhotoUpload";
import { ProblemPhotos } from "@/components/ProblemPhotos";
import { SellerOrderActions } from "@/components/SellerOrderActions";
import { ShopStatusBadge } from "@/components/StatusBadge";
import { Steps } from "@/components/Steps";
import { serverApi } from "@/lib/api/server";
import { feeLine, formatRate, lastFreeDay, shopKeeps } from "@/lib/bills";
import { formatDate, formatDateTime, formatPrice } from "@/lib/format";
import { type Locale, fill, isLocale } from "@/lib/i18n";
import { BACK } from "@/lib/icons";
import { codeLabel, paymentLabel, statusLabel } from "@/lib/labels";
import { getMessages } from "@/lib/messages";
import { ORDER_ERRORS, withErrors } from "@/lib/page-errors";
import { orderSteps } from "@/lib/order-progress";
import { reasonText } from "@/lib/order-reason";
import { sellerOrderWords } from "@/lib/order-words";
import { mapHref, placeOf } from "@/lib/place";
import { passOnWords } from "@/lib/rider-words";
import { BUTTON_QUIET, CARD, HEADING, LINK } from "@/lib/ui";
import { MadeToOrderLine } from "@/components/MadeToOrder";
import { BuyerSaidPaid, EndedByStaff } from "@/components/DigitalPayPart";
import { Note } from "@/components/Note";
import { NotLoaded } from "@/components/NotLoaded";
import { PageLink } from "@/components/PageLink";
import { ProblemMessageForm } from "@/components/ProblemMessageForm";
import { ProductThumb } from "@/components/ProductThumb";
import { ShopReceived } from "@/components/ReceivedPart";
import { NotAllowed } from "@/components/seller/NotAllowed";
import { RiderLink } from "@/components/seller/RiderLink";
import { RiderThen } from "@/components/RiderThen";
import { allowed } from "@/lib/api/found";
import { isLite } from "@/lib/lite-server";
import { shopRefuses } from "@/lib/session";
import { shopTitled } from "@/lib/title";
import { langOf } from "@/lib/words-lang";

// Read once, for the page and for its title.
const readOrder = cache(async (lang: Locale, sellerId: string, orderId: string) =>
  (await serverApi()).GET("/api/v1/seller/{seller_id}/orders/{seller_order_id}", { params: { path: { seller_id: sellerId, seller_order_id: orderId }, query: { lang } } }));

export async function generateMetadata({ params }: PageProps<"/[lang]/seller/[sellerId]/orders/[orderId]">) {
  const { sellerId, orderId } = await params;
  return shopTitled(params, async (t, lang) => {
    const { data } = await readOrder(lang, sellerId, orderId);
    return data && fill(t.orders.code, { code: data.order_code });
  });
}

export default async function SellerOrderPage({ params }: PageProps<"/[lang]/seller/[sellerId]/orders/[orderId]">) {
  const { lang, sellerId, orderId } = await params;
  if (!isLocale(lang)) notFound();
  const [all, api, lite] = await Promise.all([getMessages(lang), serverApi(), isLite()]);
  // Of the refusals only those that an order can get: all of them weigh more than the rest of the page.
  const t = withErrors(all, ORDER_ERRORS);
  const order = allowed(await readOrder(lang, sellerId, orderId));
  if (!order) return <NotAllowed lang={lang} sellerId={sellerId} t={t} />;
  const s = t.seller;
  const place = placeOf(order.buyer);
  const agent = place ? ((await headers()).get("user-agent") ?? "") : "";
  const trades = (await shopRefuses(sellerId, "handle_orders", true)) !== "seller_not_active";
  // Undefined when they could not be read: the page then says so.
  const photos = order.problem
    ? (await api.GET("/api/v1/seller/{seller_id}/orders/{seller_order_id}/problem/photos", { params: { path: { seller_id: sellerId, seller_order_id: orderId } } })).data
    : [];
  // The buyer's gate photo (C-08; D-107): only when the API says this shop
  // is delivering the order to the door now; a five-minute private link.
  const gate = order.has_gate_photo
    ? (await api.GET("/api/v1/seller/{seller_id}/orders/{seller_order_id}/gate-photo", { params: { path: { seller_id: sellerId, seller_order_id: orderId } } })).data
    : undefined;
  // The link for the rider of a parcel that is on its way (D-161), for the roles that have it.
  const riderLink = order.status === "out_for_delivery"
    ? (await api.GET("/api/v1/seller/{seller_id}/orders/{seller_order_id}/rider-link", { params: { path: { seller_id: sellerId, seller_order_id: orderId } } })).data
    : undefined;
  const rider = riderLink ? <RiderLink lang={lang} sellerId={sellerId} partId={order.id} link={riderLink} phone={order.shipment.rider_phone} t={passOnWords(t)} /> : null;
  // Nobody has opened it yet: to send it is what the shop has to do now.
  const riderFirst = riderLink?.state === "open" && !riderLink.opened_at;
  const method = t.checkout[`method_${order.delivery_method}` as "method_seller_rider"] ?? order.delivery_method;
  // A digital order (D-115): no address, nothing carried; the shop's recorded
  // payment releases the item to the buyer.
  const digital = order.delivery_method === "digital";
  // MarkX's fee (D-116): before the shop accepts, the fee if the sale
  // completes; afterwards the fee charged, or why there is none. The API
  // works out every amount, with the rule and cap copied onto the order.
  // A founding shop in its free months (D-117) sees 0, the last free day
  // and what the sale pays if it completes after that day.
  const fee = feeLine(order);
  const feeText =
    fee.kind === "founding"
      ? fill(s.feeFoundingBeforeAccept, { amount: formatPrice(0, lang), date: formatDate(lastFreeDay(fee.freeUntil), lang), after: formatPrice(fee.after, lang), rate: formatRate(order.fee_rate_bps ?? 0) })
      : {
          estimate: fill(s.feeBeforeAccept, { amount: formatPrice(fee.amount, lang), rate: formatRate(order.fee_rate_bps ?? 0), payout: formatPrice(order.total_santim - fee.amount, lang) }),
          charged: fill(s.feeCharged, { amount: formatPrice(fee.amount, lang) }),
          reversed: fill(s.feeReversed, { amount: formatPrice(fee.amount, lang) }),
          none: s.feeNone,
          free: s.feeFree,
          foundingFree: s.feeFoundingFree,
        }[fee.kind];
  const keeps = shopKeeps(order);

  const steps = orderSteps(order);
  // Two of them speak to the buyer; the shop reads them about the buyer.
  const names = { ...t.steps, received: s.stepReceived, paid_and_yours: s.stepReleased };
  const decision = { ...t.decision, seller_refunded: s.decisionRefunded };
  const ended = steps ? null : reasonText({ ...t, decision }, order.closed_reason);
  // Why it did not reach the buyer: the shop decides by it whether to send it again.
  const failed = order.status === "delivery_failed" ? reasonText({ ...t, decision }, order.shipment.failure_reason) : null;

  // The buyer's words with the shop's answer right under them (D-124).
  const answers = order.problem !== null && order.problem.status !== "resolved";
  const problem = order.problem ? (
    <Note tone="problem" as="section" className="space-y-2 text-sm">
      <h2 className={HEADING}>{s.problemTitle}</h2>
      <p className="font-semibold">{t.problemType[order.problem.problem_type as keyof typeof t.problemType] ?? order.problem.problem_type}</p>
      <p className="whitespace-pre-line wrap-anywhere">{order.problem.description}</p>
      <ul className="space-y-1">
        {order.problem.messages.map((message, index) => (
          <li key={index} className="break-words"><span className="font-semibold">{codeLabel(t, "author", message.author_type)}:</span> {message.body}</li>
        ))}
      </ul>
      {!photos || photos.length ? (
        <div className="space-y-1">
          <h3 className="font-semibold">{t.orders.problemPhotos}</h3>
          {photos ? <ProblemPhotos photos={photos} lang={lang} t={t} /> : <NotLoaded t={t} />}
        </div>
      ) : null}
      {order.problem.decision ? (
        <p className="font-semibold">{fill(t.orders.problemDecision, { decision: decision[order.problem.decision as keyof typeof decision] ?? order.problem.decision })}</p>
      ) : null}
      {answers ? (
        <div className="space-y-4 border-t border-line pt-3">
          <ProblemMessageForm asked from={{ sellerId, sellerOrderId: order.id }} words={{ label: s.problemReply, send: s.send, sent: s.answerSent, decided: t.orders.problemDecided }} t={{ apiErrors: t.apiErrors }} />
          <div className="space-y-2">
            <p className="text-slate">{t.orders.problemPhotoHint}</p>
            <PhotoUpload
              path={`/api/v1/seller/${sellerId}/orders/${orderId}/problem/photos`}
              label={t.orders.problemPhotoAdd}
              send={t.orders.problemPhotoSend}
              sent={t.orders.problemPhotoSent}
              decided={t.orders.problemDecided}
              t={{ apiErrors: t.apiErrors }}
            />
          </div>
        </div>
      ) : null}
    </Note>
  ) : null;

  return (
    <div className="space-y-4">
      {/* What an action has led to that takes its own form off the page stands under the heading (D-128). */}
      <Notices
        head={
          <header className="space-y-1">
            <PageLink href={`/${lang}/seller/${sellerId}/orders`} className={LINK}><Icon d={BACK} className="h-4 w-4" />{s.navOrders}</PageLink>
            <div className="flex flex-wrap items-center justify-between gap-2">
              <h1 className="text-2xl font-extrabold">{fill(t.orders.code, { code: order.order_code })}</h1>
              <ShopStatusBadge status={order.status} delivery={order.delivery_method} t={t} />
            </div>
            <p className="text-sm text-slate">{fill(t.orders.placedOn, { date: formatDateTime(order.placed_at, lang) })}</p>
            {order.ready_by ? <p className="font-semibold text-pine">{fill(t.orders.readyBy, { date: formatDate(order.ready_by, lang) })}</p> : null}
            {order.status === "placed" ? (
              <p>
                <Countdown deadline={order.response_deadline} byText={fill(s.answerBy, { time: formatDateTime(order.response_deadline, lang) })} leftText={s.answerLeft} lateText={s.answerLate} />
              </p>
            ) : null}
            {ended ? <p className="whitespace-pre-line break-words text-sm">{ended}</p> : null}
            {failed ? <p className="whitespace-pre-line break-words text-sm">{failed}</p> : null}
          </header>
        }
      >
        {/* A problem that waits for an answer comes before everything else. */}
        {answers ? problem : null}
        <EndedByStaff shop payment={order.digital_payment} t={t} />
        <ShopReceived part={order} whose={{ sellerId, partId: order.id }} t={t} />

        {digital ? <BuyerSaidPaid order={order} lang={lang} t={t} /> : null}
        {order.where_to_pay_missing ? (
          <Note tone="problem">
            <p className="font-semibold">{t.digitalPay.missing}</p>
            <PageLink href={`/${lang}/seller/${sellerId}/buyers-pay`} className={LINK}>{t.digitalPay.write}</PageLink>
          </Note>
        ) : null}
        {order.status === "placed" ? (
          <Note className="space-y-1">
            {/* What the buyer asks for decides whether the shop accepts; the items stand further down. */}
            {order.items.map((item) => item.buyer_note ? (
              <p key={item.id} className="whitespace-pre-line wrap-anywhere">
                <span lang={langOf(item.title, lang)} className="block font-semibold">{item.title}</span>
                {fill(s.buyerNote, { note: item.buyer_note })}
              </p>
            ) : null)}
            <p className="font-semibold" data-testid="fee-before-accept">{feeText}</p>
          </Note>
        ) : null}
        {/* What the shop has to do comes first, on a phone's first screen; then where the order is. */}
        {riderFirst ? rider : null}
        <SellerOrderActions lang={lang} sellerId={sellerId} order={order} done={fill(t.orders.actionDone, { status: statusLabel(t, order.status, order.delivery_method) })} movedOn={t.orders.movedOn} trades={trades} t={sellerOrderWords(t)} />
        {riderFirst ? null : rider}
        {/* The fee of this order stands above the button; what is the same for every order, below it. */}
        {order.status === "placed" && (fee.kind === "estimate" || fee.kind === "founding") ? (
          <p className="px-4 text-sm text-slate">
            {fee.kind === "estimate" && order.fee_cap_santim ? `${fill(s.feeCapNote, { cap: formatPrice(order.fee_cap_santim, lang) })} ` : null}
            {s.feeBilledMonthly}
          </p>
        ) : null}
        {steps ? (
          <div className={`${CARD} p-4`}>
            <Steps
              of="order"
              label={t.steps.order}
              done={t.steps.done}
              steps={steps.map((step) => ({ id: step.id, name: names[step.id], state: step.state, note: step.at ? formatDateTime(step.at, lang) : null }))}
            />
          </div>
        ) : null}

        <section className={`${CARD} space-y-2 p-4`}>
          <h2 className={HEADING}>{t.orders.items}</h2>
          <ul className="space-y-1 text-sm">
            {order.items.map((item) => (
              <li key={item.id} className="flex flex-wrap items-center gap-3">
                <ProductThumb url={item.thumb_url} lite={lite} size={48} />
                <WithAmount amount={formatPrice(item.line_total_santim, lang)}>
                  {item.quantity} × <span lang={langOf(item.title, lang)}>{item.title}</span>{item.variant_label ? ` (${item.variant_label})` : ""}
                  <MadeToOrderLine days={item.made_to_order_days} note={item.buyer_note} words={{ madeToOrder: t.orders.madeToOrder, note: s.buyerNote }} />
                  {item.digital_delivery ? <span className="block font-semibold text-pine">{t.digital[`badge_${item.digital_delivery}`]}</span> : null}
                </WithAmount>
              </li>
            ))}
          </ul>
          <div className="space-y-1 border-t border-line pt-3">
            {digital ? null : (
              <>
                <AmountLine label={t.cart.itemsTotal} amount={formatPrice(order.items_total_santim, lang)} />
                <AmountLine label={t.orders.deliveryFee} amount={formatPrice(order.delivery_fee_santim, lang)} />
              </>
            )}
            <AmountLine label={t.orders.partTotal} amount={formatPrice(order.total_santim, lang)} sum="part" />
          </div>
          <p className="text-sm">
            {fee.kind === "estimate" || fee.kind === "founding" ? fill(s.fee, { amount: formatPrice(fee.amount, lang) }) : feeText}
            {keeps === null ? null : <> · <span className="font-semibold">{fill(s.payout, { amount: formatPrice(keeps, lang) })}</span></>}
          </p>
          <p className="text-sm text-slate">{fill(s.delivery, { method })}</p>
          {order.paid_at && order.paid_method ? (
            <p className="text-sm font-semibold">{fill(s.paid, { method: paymentLabel(t, order.paid_method, order.delivery_method) })}</p>
          ) : null}
          {digital && order.paid_at ? <p className="text-sm font-semibold text-highland">{t.digital.sellerReleased}</p> : null}
        </section>

        <section className={`${CARD} space-y-1 p-4 text-sm`}>
          <h2 className={HEADING}>{s.buyer}</h2>
          {digital ? (
            <p>{t.digital.sellerArea}</p>
          ) : (
            <p>{fill(s.buyerArea, { area: (lang === "am" ? order.delivery_area.area_name_am : order.delivery_area.area_name_en) ?? "" })}</p>
          )}
          {order.buyer ? (
            <>
              {order.buyer.recipient_name ? <p className="wrap-anywhere">{fill(s.recipient, { name: order.buyer.recipient_name })}</p> : null}
              {order.buyer.landmark ? <p className="wrap-anywhere">{fill(s.landmark, { landmark: order.buyer.landmark })}</p> : null}
              {order.buyer.driver_notes ? <p className="whitespace-pre-line wrap-anywhere">{fill(s.notes, { notes: order.buyer.driver_notes })}</p> : null}
              {/* Both numbers that the buyer gave, and the point on the map, each with one press (D-164). */}
              <div className="flex flex-wrap gap-2 pt-2 empty:hidden">
                {([[order.buyer.phone, t.rider.callBuyer], [order.buyer.phone2, t.rider.callSecond]] as const).map(([phone, words]) => phone ? (
                  <a key={words} href={`tel:${phone}`} className={`${BUTTON_QUIET} max-w-full`}><span className="min-w-0 text-center wrap-anywhere">{words} <bdi dir="ltr">{phone}</bdi></span></a>
                ) : null)}
                {place ? <a href={mapHref(place, agent, t.rider.mapName)} rel="noopener noreferrer" className={BUTTON_QUIET} data-map="">{t.rider.openMap}</a> : null}
              </div>
            </>
          ) : null}
          {gate ? (
            <div className="space-y-1 pt-2">
              <h3 className="font-semibold">{s.gatePhoto}</h3>
              <p className="text-slate">{s.gatePhotoLead}</p>
              {/* eslint-disable-next-line @next/next/no-img-element -- a private five-minute link from the API (D-107) */}
              <img src={gate.url} alt={s.gatePhotoAlt} loading="lazy" className="h-72 w-full rounded-card border border-line bg-white object-contain" />
            </div>
          ) : null}
        </section>

        {answers ? null : problem}

        <details className={`${CARD} px-4 py-1`}>
          <FoldTitle>{t.orders.timeline}</FoldTitle>
          <ol className="mb-3 space-y-1 border-l-2 border-line pl-4 text-sm">
            {order.events.map((event, index) => {
              const reason = reasonText({ ...t, decision }, event.reason);
              return (
                <li key={index}>
                  <span className="font-semibold">{statusLabel(t, event.to_status, order.delivery_method)}</span>
                  <span className="text-slate"> · {formatDateTime(event.occurred_at, lang)}{event.actor_type === "rider" ? ` · ${t.orders.byRider}` : null}</span>
                  <RiderThen event={event} t={t.orders} />
                  {reason ? <span className="block break-words text-slate">{reason}</span> : null}
                </li>
              );
            })}
          </ol>
        </details>
      </Notices>
    </div>
  );
}
