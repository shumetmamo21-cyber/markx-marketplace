import { notFound, redirect } from "next/navigation";
import { cache } from "react";

import { AddToCart } from "@/components/AddToCart";
import { DigitalItem } from "@/components/DigitalItem";
import { DigitalPayPart, EndedByStaff } from "@/components/DigitalPayPart";
import { FoldTitle } from "@/components/Fold";
import { Icon } from "@/components/Icon";
import { JustDone } from "@/components/JustDone";
import { NeedsScript } from "@/components/NeedsScript";
import { Note } from "@/components/Note";
import { NoNews } from "@/components/NoNews";
import { NotForStaff } from "@/components/NotForStaff";
import { Notices } from "@/components/Notices";
import { NotLoaded } from "@/components/NotLoaded";
import { OrderActions } from "@/components/OrderActions";
import { HandoverCode, OrderContact, OrderHistory, OrderItems, OrderPart, orderTotalText, WholeOrder } from "@/components/OrderParts";
import { PageLink } from "@/components/PageLink";
import { PhotoUpload } from "@/components/PhotoUpload";
import { ProblemMessageForm } from "@/components/ProblemMessageForm";
import { ProblemPhotos } from "@/components/ProblemPhotos";
import { ReceivedPart } from "@/components/ReceivedPart";
import { ReorderButton } from "@/components/ReorderButton";
import { ReviewForm } from "@/components/ReviewForm";
import { Naming, ShopWords } from "@/components/ShopWords";
import { addToCartLabels } from "@/lib/add-to-cart";
import { found, tried } from "@/lib/api/found";
import { serverApi } from "@/lib/api/server";
import { digitalStage } from "@/lib/digital";
import { formatDateTime, formatPrice } from "@/lib/format";
import { type Locale, fill, isLocale } from "@/lib/i18n";
import { BACK, PIN, STAR } from "@/lib/icons";
import { codeLabel, paymentLabel, statusLabel } from "@/lib/labels";
import { isLite } from "@/lib/lite-server";
import { getMessages } from "@/lib/messages";
import { goesTo } from "@/lib/order-address";
import { isOver, orderStatus, orderWay } from "@/lib/order-progress";
import { buyerOrderWords } from "@/lib/order-words";
import { ORDER_ERRORS, withErrors } from "@/lib/page-errors";
import { reviewErrors } from "@/lib/review-words";
import { getSignedIn } from "@/lib/session";
import { titled } from "@/lib/title";
import { CARD, HEADING, LINK } from "@/lib/ui";
import { langOf } from "@/lib/words-lang";

// Read once, for the page and for its title.
const readOrder = cache(async (lang: Locale, id: string) =>
  (await serverApi()).GET("/api/v1/me/orders/{order_id}", { params: { path: { order_id: id }, query: { lang } } }));

export async function generateMetadata({ params }: PageProps<"/[lang]/orders/[id]">) {
  const { id } = await params;
  return titled(params, async (t, lang) => {
    const { data } = await readOrder(lang, id);
    return data && fill(t.orders.code, { code: data.code });
  });
}

// One order (blueprint C-10): each shop's part on its own card, with where it
// is, whom to call, the code for the goods, what was bought and what it comes
// to; then the whole order, where it goes, and ordering it again (D-124).
export default async function OrderPage({ params }: PageProps<"/[lang]/orders/[id]">) {
  const { lang, id } = await params;
  if (!isLocale(lang)) notFound();
  if (!(await getSignedIn())) redirect(`/${lang}/sign-in?next=/${lang}/orders/${id}`);
  const [all, lite] = await Promise.all([getMessages(lang), isLite()]);
  const t = withErrors(all, ORDER_ERRORS);
  const api = await serverApi();
  const [answer, news, pending] = await Promise.all([
    readOrder(lang, id),
    tried(api.GET("/api/v1/me/news", {})),
    api.GET("/api/v1/me/reviews/pending", { params: { query: { lang } } }),
  ]);
  if (answer.response.status === 403) return <NotForStaff lang={lang} t={t} />;
  const order = found(answer);
  const o = t.orders;
  const pressed = buyerOrderWords(o);
  // Items the API says are waiting for a review (completed, window open).
  const toRate = new Set((pending.data ?? []).filter((item) => item.order_id === order.id).map((item) => item.order_item_id));
  const reviewText = { reviews: t.reviews, apiErrors: reviewErrors(all) };
  // The next-best offer for each line of a part the shop declined or let
  // expire (C-26, D-049); the API returns none for any other part.
  const alternatives = new Map(
    await Promise.all(
      order.seller_orders.filter((part) => part.status === "declined" || part.status === "expired").map(async (part) => {
        const { data } = await api.GET("/api/v1/me/orders/{order_id}/seller-orders/{seller_order_id}/alternatives", {
          params: { path: { order_id: order.id, seller_order_id: part.id } },
        });
        return [part.id, data ?? []] as const;
      }),
    ),
  );
  // Evidence photos, each link signed for this buyer (C-16, D-062).
  const photos = new Map(
    await Promise.all(
      order.seller_orders.filter((part) => part.problem).map(async (part) => {
        const { data } = await api.GET("/api/v1/me/orders/{order_id}/seller-orders/{seller_order_id}/problem/photos", {
          params: { path: { order_id: order.id, seller_order_id: part.id } },
        });
        return [part.id, data] as const;
      }),
    ),
  );
  const address = goesTo(order, lang);
  // An order that is over is opened to order the same again: on top then.
  const over = isOver(order);
  const again = <ReorderButton orderId={order.id} lang={lang} t={pressed} />;

  return (
    <div className="mx-auto max-w-3xl space-y-4">
      {/* Checkout leads here; said until a shop has done something. */}
      {order.seller_orders.every((part) => part.status === "placed") ? <JustDone what={`placed-${order.id}`} words={fill(t.guest.placed, { code: order.code })} /> : null}
      {/* The same, where something was changed after it was sent. */}
      <JustDone what={`older-${order.id}`} words={`${fill(t.guest.placed, { code: order.code })} ${t.guest.asFirstSent}`} className="font-semibold text-clay" />
      <NeedsScript words={t.cart.needsScript} />
      <header>
        <PageLink href={`/${lang}/orders`} className={LINK}><Icon d={BACK} className="h-4 w-4" />{o.title}</PageLink>
        <h1 className="text-2xl font-extrabold">{fill(o.code, { code: order.code })}</h1>
        <p className="text-slate">
          {fill(o.placedOn, { date: formatDateTime(order.created_at, lang) })}
          {/* One shop: its card says where the order is. */}
          {order.seller_orders.length > 1 ? ` · ${statusLabel(t, orderStatus(order), orderWay(order))}` : null}
        </p>
        <p className="price text-lg">{orderTotalText(order, lang, o)}</p>
      </header>
      {/* Of an order that is over nothing more is told. */}
      {over ? again : <NoNews news={news.data} who="buyer" lang={lang} t={t} />}

      {order.seller_orders.map((part) => {
        // A digital order (D-115): the shop confirms, the buyer pays the shop
        // directly, and the shop's recorded payment releases the item here.
        const stage = order.is_digital ? digitalStage(part) : null;
        const method = part.payment_method ? paymentLabel(t, part.payment_method, part.delivery_method) : "";
        const { problem } = part;
        const others = alternatives.get(part.id) ?? [];
        const evidence = photos.get(part.id);
        // The goods are there and the buyer is asked about them: before what
        // was bought. Cancelling comes after it.
        const asked = part.can_confirm_received;
        const actions = (
          // One key at both places: what it has to say survives the move.
          <OrderActions
            key="actions"
            orderId={order.id}
            done={fill(o.actionDone, { status: statusLabel(t, part.status, part.delivery_method) })}
            signIn={{ href: `/${lang}/sign-in?next=/${lang}/orders/${order.id}`, words: t.checkout.signIn, why: t.apiErrors.not_authenticated }}
            cancel={{ ask: fill(part.digital_payment?.claims.length ? t.digitalPay.cancelAsk : t.guest.cancelAsk, { shop: part.store_name }), yes: t.guest.cancelYes, no: t.guest.cancelNo }}
            part={{ id: part.id, can_cancel: part.can_cancel, can_confirm_received: part.can_confirm_received, can_report_problem: part.can_report_problem }}
            t={pressed}
            types={t.problemType}
          />
        );
        const first = (
          <>
            <EndedByStaff payment={part.digital_payment} t={t} />
            {/* The shop says it did not arrive: the buyer is asked (D-134). Or staff write about it. */}
            <ReceivedPart part={part} whose={{ orderId: order.id, partId: part.id }} lang={lang} t={t} />
            {stage === "waiting_shop" ? <p className="text-sm font-semibold">{t.digital.waitingShop}</p> : null}
            {stage === "pay_shop" ? (
              // Where to pay, "I have paid", and what became of it (D-132).
              <DigitalPayPart orderId={order.id} part={part} method={method} lang={lang} t={t} />
            ) : null}
            {part.handover_code ? <HandoverCode code={part.handover_code} t={o} /> : null}
            <OrderContact part={part} lang={lang} t={o} />
          </>
        );
        return (
          <OrderPart key={part.id} part={part} reasons lang={lang} t={t} first={first}>
            {asked ? actions : null}
            <Notices>
              {part.items.filter((item) => toRate.has(item.id)).map((item) => (
                <details key={item.id} className="rounded-card border border-highland p-3">
                  <FoldTitle><Icon d={STAR} className="mr-2 inline h-5 w-5 align-text-bottom text-highland" />{t.reviews.rate}: <ShopWords page={lang}>{item.title}</ShopWords></FoldTitle>
                  <ReviewForm target={{ kind: "write", orderId: order.id, itemId: item.id }} t={reviewText} />
                </details>
              ))}
            </Notices>

            {order.is_digital
              ? part.items.filter((item) => item.digital_delivery).map((item) => {
                  if (item.digital_key || item.can_download) {
                    return (
                      <div key={item.id} className="space-y-1">
                        <p lang={langOf(item.title, lang)} className="text-sm font-semibold">{item.title}</p>
                        <DigitalItem orderId={order.id} item={item} t={{ digital: t.digital, apiErrors: t.apiErrors }} />
                      </div>
                    );
                  }
                  // Released but not usable any more (taken down or refunded), or not yet released.
                  const note = item.digital_released_at ? t.digital.itemStopped : stage === "closed" ? null : t.digital.itemLocked;
                  return note ? <p key={item.id} className="text-sm text-slate">{note}</p> : null;
                })
              : null}

            <Notices>
              {problem ? (
                <Note tone="problem" className="space-y-3 text-sm">
                  <p className="font-semibold">{fill(o.problemOpen, { type: t.problemType[problem.problem_type as keyof typeof t.problemType] ?? problem.problem_type })}</p>
                  <p className="whitespace-pre-line break-words">{problem.description}</p>
                  {problem.messages.length ? (
                    <div className="space-y-1">
                      <h3 className="font-semibold">{o.problemMessages}</h3>
                      <ul className="space-y-1">
                        {problem.messages.map((message, index) => (
                          <li key={index} className="break-words"><span className="font-semibold">{codeLabel(t, "author", message.author_type)}:</span> {message.body}</li>
                        ))}
                      </ul>
                    </div>
                  ) : null}
                  {!evidence ? <NotLoaded t={t} /> : evidence.length ? (
                    <div className="space-y-1">
                      <h3 className="font-semibold">{o.problemPhotos}</h3>
                      <ProblemPhotos photos={evidence} lang={lang} t={t} />
                    </div>
                  ) : null}
                  {problem.decision ? (
                    <p className="font-semibold">{fill(o.problemDecision, { decision: t.decision[problem.decision as keyof typeof t.decision] ?? problem.decision })}</p>
                  ) : null}
                  {problem.status !== "resolved" ? (
                    <div className="space-y-3 border-t border-line pt-3">
                      <ProblemMessageForm from={{ orderId: order.id, sellerOrderId: part.id }} words={{ label: t.orders.problemMessage, send: t.orders.problemMessageSend, sent: t.orders.messageSent, decided: o.problemDecided }} t={{ apiErrors: t.apiErrors }} />
                      <p className="text-slate">{o.problemPhotoHint}</p>
                      <PhotoUpload
                        path={`/api/v1/me/orders/${order.id}/seller-orders/${part.id}/problem/photos`}
                        label={o.problemPhotoAdd}
                        send={o.problemPhotoSend}
                        sent={o.problemPhotoSent}
                        decided={o.problemDecided}
                        t={{ apiErrors: t.apiErrors }}
                      />
                    </div>
                  ) : null}
                </Note>
              ) : null}
            </Notices>

            {others.length ? (
              <Note tone="good" className="space-y-3">
                <h3 className="font-bold">{o.alternativesTitle}</h3>
                <p className="text-sm">{o.alternativesLead}</p>
                <ul className="space-y-3">
                  {others.map((alternative) => {
                    const item = part.items.find((line) => line.id === alternative.order_item_id);
                    const offer = alternative.offer;
                    return (
                      <li key={alternative.order_item_id} className="space-y-2 rounded-card border border-line bg-white p-3 text-sm">
                        <p className="text-slate"><Naming words={fill(o.alternativeFor, { quantity: alternative.quantity })} at="title" page={lang}>{item?.title ?? ""}</Naming></p>
                        <p className="flex flex-wrap items-baseline justify-between gap-2">
                          <PageLink href={`/${lang}/s/${offer.store_slug}`} className="inline-flex min-h-12 items-center font-bold wrap-anywhere underline">{offer.store_name}</PageLink>
                          <span className="price text-lg">{formatPrice(offer.price_santim, lang)}</span>
                        </p>
                        <p className="text-slate">
                          {fill(t.card.level, { level: offer.seller_verification_level })} · {t.condition[offer.condition as keyof typeof t.condition] ?? offer.condition} · {offer.warranty_months > 0 ? fill(t.product.warrantyMonths, { months: offer.warranty_months }) : t.product.noWarranty}
                        </p>
                        <div className="max-w-xs">
                          <AddToCart
                            offerId={offer.id}
                            quantity={alternative.quantity}
                            cartHref={`/${lang}/cart`}
                            labels={addToCartLabels(t, o.alternativeAdd)}
                          />
                        </div>
                      </li>
                    );
                  })}
                </ul>
              </Note>
            ) : null}

            <OrderItems part={part} digital={order.is_digital ?? false} lang={lang} t={t} lite={lite} />

            {asked ? null : actions}

            <OrderHistory part={part} reasons lang={lang} t={t} />
          </OrderPart>
        );
      })}

      <WholeOrder order={order} lang={lang} t={t} />

      {address ? (
        <section aria-labelledby="goes-to" className={`${CARD} space-y-1 p-4`}>
          <h2 id="goes-to" className={`${HEADING} flex items-center gap-2`}><Icon d={PIN} className="h-5 w-5 text-highland" />{o.deliverTo}</h2>
          {address.who ? <p className="break-words font-semibold">{address.who}</p> : null}
          {address.where ? <p className="break-words">{address.where}</p> : null}
          {address.notes ? <p className="whitespace-pre-line break-words text-sm text-slate">{address.notes}</p> : null}
        </section>
      ) : null}

      {over ? null : again}

      <div className="space-y-1">
        <p><PageLink href={`/${lang}/reviews`} className={LINK}>{t.reviews.mine}</PageLink></p>
        {order.tracking_path ? (
          <>
            <p><a href={order.tracking_path.replace("/api/v1/track/", `/${lang}/track/`)} className={LINK}>{o.tracking}</a></p>
            <p className="text-sm text-slate">{o.trackingHint}</p>
          </>
        ) : null}
      </div>
    </div>
  );
}
