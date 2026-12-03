import type { Metadata } from "next";
import Link from "next/link";
import { notFound, redirect } from "next/navigation";

import { AddToCart } from "@/components/AddToCart";
import { DigitalItem } from "@/components/DigitalItem";
import { OrderActions } from "@/components/OrderActions";
import { PhotoUpload } from "@/components/PhotoUpload";
import { ProblemMessageForm } from "@/components/ProblemMessageForm";
import { ProblemPhotos } from "@/components/ProblemPhotos";
import { ReorderButton } from "@/components/ReorderButton";
import { ReviewForm, ReviewNotices } from "@/components/ReviewForm";
import { serverApi } from "@/lib/api/server";
import { digitalStage } from "@/lib/digital";
import { formatDate, formatDateTime, formatPrice } from "@/lib/format";
import { fill, isLocale } from "@/lib/i18n";
import { codeLabel, statusLabel } from "@/lib/labels";
import { getMessages } from "@/lib/messages";
import { getMe } from "@/lib/session";
import { ProductThumb } from "@/components/ProductThumb";
import { MadeToOrderLine } from "@/components/MadeToOrder";
import { isLite } from "@/lib/lite-server";

export const metadata: Metadata = { robots: { index: false } };

export default async function OrderPage({ params }: PageProps<"/[lang]/orders/[id]">) {
  const { lang, id } = await params;
  if (!isLocale(lang)) notFound();
  if (!(await getMe())) redirect(`/${lang}/sign-in?next=/${lang}/orders/${id}`);
  const [t, lite] = await Promise.all([getMessages(lang), isLite()]);
  const api = await serverApi();
  const [{ data: order, response }, pending] = await Promise.all([
    api.GET("/api/v1/me/orders/{order_id}", { params: { path: { order_id: id }, query: { lang } } }),
    api.GET("/api/v1/me/reviews/pending", { params: { query: { lang } } }),
  ]);
  if (response.status === 404 || response.status === 422 || !order) notFound();
  const o = t.orders;
  // Items the API says are waiting for a review (completed, window open).
  const toRate = new Set((pending.data ?? []).filter((item) => item.order_id === order.id).map((item) => item.order_item_id));
  const reviewText = { reviews: t.reviews, apiErrors: t.apiErrors };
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
        return [part.id, data ?? []] as const;
      }),
    ),
  );

  return (
    <div className="mx-auto max-w-3xl space-y-5">
      <header className="space-y-1">
        <h1 className="text-2xl font-extrabold">{fill(o.code, { code: order.code })}</h1>
        <p className="text-slate">{fill(o.placedOn, { date: formatDateTime(order.created_at, lang) })} · {statusLabel(t, order.status)}</p>
        <p className="price text-lg">{fill(o.total, { total: formatPrice(order.grand_total_santim, lang) })}</p>
        <ReorderButton orderId={order.id} lang={lang} t={o} />
      </header>

      {order.seller_orders.map((part) => {
        // A digital order (D-115): the shop confirms, the buyer pays the shop
        // directly, and the shop's recorded payment releases the item here.
        const stage = order.is_digital ? digitalStage(part) : null;
        const method = part.payment_method ? (t.checkout[`pay_${part.payment_method}` as "pay_cash"] ?? part.payment_method) : "";
        return (
        <section key={part.id} aria-label={part.store_name} className="space-y-4 rounded-card border border-line bg-white p-4">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h2 className="text-lg font-bold">{part.store_name}</h2>
            <span className="rounded-full border border-line px-3 py-1 text-sm font-semibold">{statusLabel(t, part.status)}</span>
          </div>

          {stage === "waiting_shop" ? <p className="text-sm font-semibold">{t.digital.waitingShop}</p> : null}
          {stage === "pay_shop" ? (
            <div className="space-y-2 rounded-card border-2 border-highland bg-mint p-4" data-digital-pay="">
              <p className="font-bold">{t.digital.payTitle}</p>
              <p>{fill(t.digital.payLead, { store: part.store_name, amount: formatPrice(part.total_santim, lang), method })}</p>
            </div>
          ) : null}

          {part.handover_code ? (
            <div className="space-y-2 rounded-card border-2 border-highland bg-mint p-4">
              <p className="font-bold">{o.handoverTitle}</p>
              <p className="price text-center text-4xl tracking-[0.3em]" aria-label={part.handover_code.split("").join(" ")}>{part.handover_code}</p>
              <p className="text-sm">{o.handoverWarning}</p>
            </div>
          ) : null}

          {part.seller_contact ? (
            <div className="space-y-1 text-sm">
              <p><a href={`tel:${part.seller_contact.phone}`} className="font-semibold underline">{fill(o.sellerContact, { phone: part.seller_contact.phone })}</a></p>
              <p>{fill(o.shopAddress, { address: part.seller_contact.shop_address })}</p>
            </div>
          ) : null}
          {part.shipment.rider_name || part.shipment.rider_phone ? (
            <p className="text-sm">{fill(o.rider, { name: part.shipment.rider_name ?? "", phone: part.shipment.rider_phone ?? "" })}</p>
          ) : null}
          {part.shipment.promised_hours && ["confirmed", "ready", "out_for_delivery"].includes(part.status) ? (
            <p className="text-sm text-slate">{fill(o.expected, { hours: part.shipment.promised_hours })}</p>
          ) : null}
          {part.ready_by ? <p className="text-sm font-semibold text-pine">{fill(o.readyBy, { date: formatDate(part.ready_by, lang) })}</p> : null}

          <div>
            <h3 className="mb-1 font-semibold">{o.items}</h3>
            <ul className="space-y-1 text-sm">
              {part.items.map((item) => (
                <li key={item.id} className="flex items-center justify-between gap-3">
                  <ProductThumb url={item.thumb_url} lite={lite} size={48} />
                  <span className="min-w-0 flex-1">
                    {item.quantity} × {item.title}{item.variant_label ? ` (${item.variant_label})` : ""}
                    <MadeToOrderLine days={item.made_to_order_days} note={item.buyer_note} words={{ madeToOrder: o.madeToOrder, note: o.buyerNote }} />
                    {item.digital_delivery ? <span className="block font-semibold text-pine">{t.digital[`badge_${item.digital_delivery}`]}</span> : null}
                  </span>
                  <span className="price">{formatPrice(item.line_total_santim, lang)}</span>
                </li>
              ))}
              {order.is_digital ? (
                <li className="text-slate">{t.digital.noDelivery}</li>
              ) : (
                <li className="flex justify-between gap-3 text-slate"><span>{o.deliveryFee}</span><span className="price">{formatPrice(part.delivery_fee_santim, lang)}</span></li>
              )}
              <li className="flex justify-between gap-3 font-semibold"><span>{o.partTotal}</span><span className="price">{formatPrice(part.total_santim, lang)}</span></li>
            </ul>
            {order.is_digital ? (
              <div className="mt-3 space-y-3">
                {part.items.filter((item) => item.digital_delivery).map((item) => {
                  if (item.digital_key || item.can_download) {
                    return (
                      <div key={item.id} className="space-y-1">
                        <p className="text-sm font-semibold">{item.title}</p>
                        <DigitalItem orderId={order.id} item={item} t={{ digital: t.digital, apiErrors: t.apiErrors }} />
                      </div>
                    );
                  }
                  // Released but not usable any more (taken down or refunded), or not yet released.
                  const note = item.digital_released_at ? t.digital.itemStopped : stage === "closed" ? null : t.digital.itemLocked;
                  return note ? <p key={item.id} className="text-sm text-slate">{note}</p> : null;
                })}
              </div>
            ) : null}
            <ReviewNotices>
              {part.items.filter((item) => toRate.has(item.id)).map((item) => (
                <details key={item.id} className="mt-3 rounded-card border border-highland p-3">
                  <summary className="flex min-h-12 cursor-pointer items-center font-semibold">{t.reviews.rate}: {item.title}</summary>
                  <ReviewForm target={{ kind: "write", orderId: order.id, itemId: item.id }} t={reviewText} />
                </details>
              ))}
            </ReviewNotices>
            {part.payment_method ? (
              <p className="mt-1 text-sm text-slate">
                {fill(o.payment, { method: t.checkout[`pay_${part.payment_method}` as "pay_cash"] ?? part.payment_method })}
                {part.paid_at ? ` · ${o.paidAt}` : ""}
              </p>
            ) : null}
          </div>

          {part.problem ? (
            <div className="space-y-3 rounded-card border border-clay p-3 text-sm">
              <p className="font-semibold">{fill(o.problemOpen, { type: t.problemType[part.problem.problem_type as keyof typeof t.problemType] ?? part.problem.problem_type })}</p>
              <p className="whitespace-pre-line break-words">{part.problem.description}</p>
              {part.problem.messages.length ? (
                <div className="space-y-1">
                  <h3 className="font-semibold">{o.problemMessages}</h3>
                  <ul className="space-y-1">
                    {part.problem.messages.map((message, index) => (
                      <li key={index} className="break-words"><span className="font-semibold">{codeLabel(t, "author", message.author_type)}:</span> {message.body}</li>
                    ))}
                  </ul>
                </div>
              ) : null}
              {(photos.get(part.id) ?? []).length ? (
                <div className="space-y-1">
                  <h3 className="font-semibold">{o.problemPhotos}</h3>
                  <ProblemPhotos photos={photos.get(part.id) ?? []} lang={lang} t={t} />
                </div>
              ) : null}
              {part.problem.decision ? (
                <p className="font-semibold">{fill(o.problemDecision, { decision: t.decision[part.problem.decision as keyof typeof t.decision] ?? part.problem.decision })}</p>
              ) : null}
              {part.problem.status !== "resolved" ? (
                <div className="space-y-3 border-t border-line pt-3">
                  <ProblemMessageForm orderId={order.id} sellerOrderId={part.id} t={{ orders: t.orders, apiErrors: t.apiErrors }} />
                  <p className="text-slate">{o.problemPhotoHint}</p>
                  <PhotoUpload
                    path={`/api/v1/me/orders/${order.id}/seller-orders/${part.id}/problem/photos`}
                    label={o.problemPhotoAdd}
                    send={o.problemPhotoSend}
                    sent={o.problemPhotoSent}
                    t={{ apiErrors: t.apiErrors }}
                  />
                </div>
              ) : null}
            </div>
          ) : null}

          {(alternatives.get(part.id) ?? []).length ? (
            <div className="space-y-3 rounded-card border border-highland bg-mint p-3">
              <h3 className="font-bold">{o.alternativesTitle}</h3>
              <p className="text-sm">{o.alternativesLead}</p>
              <ul className="space-y-3">
                {(alternatives.get(part.id) ?? []).map((alternative) => {
                  const item = part.items.find((line) => line.id === alternative.order_item_id);
                  const offer = alternative.offer;
                  return (
                    <li key={alternative.order_item_id} className="space-y-2 rounded-card border border-line bg-white p-3 text-sm">
                      <p className="text-slate">{fill(o.alternativeFor, { quantity: alternative.quantity, title: item?.title ?? "" })}</p>
                      <p className="flex flex-wrap items-baseline justify-between gap-2">
                        <Link href={`/${lang}/s/${offer.store_slug}`} className="font-bold underline">{offer.store_name}</Link>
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
                          labels={{ add: o.alternativeAdd, adding: t.product.adding, added: t.product.added, failed: t.product.addFailed, cart: t.nav.cart }}
                        />
                      </div>
                    </li>
                  );
                })}
              </ul>
            </div>
          ) : null}

          <details>
            <summary className="flex min-h-12 cursor-pointer items-center font-semibold">{o.timeline}</summary>
            <ol className="space-y-2 border-l-2 border-line pl-4 text-sm">
              {part.events.map((event, index) => (
                <li key={`${event.to_status}-${index}`}>
                  <span className="font-semibold">{statusLabel(t, event.to_status)}</span>
                  <span className="text-slate"> · {formatDateTime(event.occurred_at, lang)}</span>
                  {event.reason ? <span className="block text-slate">{event.reason}</span> : null}
                </li>
              ))}
            </ol>
          </details>

          <OrderActions
            orderId={order.id}
            part={{ id: part.id, can_cancel: part.can_cancel, can_confirm_received: part.can_confirm_received, can_report_problem: part.can_report_problem }}
            t={o}
            types={t.problemType}
          />
        </section>
        );
      })}

      <p><Link href={`/${lang}/reviews`} className="inline-flex min-h-12 items-center font-semibold underline">{t.reviews.mine}</Link></p>

      {order.tracking_path ? (
        <section className="space-y-1 text-sm">
          <a href={order.tracking_path.replace("/api/v1/track/", `/${lang}/track/`)} className="font-semibold underline">{o.tracking}</a>
          <p className="text-slate">{o.trackingHint}</p>
        </section>
      ) : null}
    </div>
  );
}
