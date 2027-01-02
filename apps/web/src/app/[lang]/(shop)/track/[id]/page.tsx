import type { Metadata } from "next";
import { notFound } from "next/navigation";
import { cache } from "react";

import { GuestCancel } from "@/components/GuestCancel";
import { GuestProblem } from "@/components/GuestProblem";
import { KeepOrder } from "@/components/KeepOrder";
import { KeepCodes } from "@/components/phone/KeepCodes";
import { NeedsScript } from "@/components/NeedsScript";
import { Note } from "@/components/Note";
import { Notices } from "@/components/Notices";
import { FarWay, HandoverCode, OrderContact, OrderHistory, OrderItems, OrderPart, orderTotalText, PickUpHere, WholeOrder } from "@/components/OrderParts";
import { PageLink } from "@/components/PageLink";
import { ProblemCard } from "@/components/ProblemCard";
import { ReceivedPart } from "@/components/ReceivedPart";
import { found } from "@/lib/api/found";
import { serverApi } from "@/lib/api/server";
import { formatDateTime } from "@/lib/format";
import { cancelWords, guestMayCancel } from "@/lib/guest-cancel";
import { reportWords } from "@/lib/order-words";
import { keepErrors, ORDER_ERRORS, withErrors } from "@/lib/page-errors";
import { ANSWER_HOURS } from "@/lib/settling";
import { type Locale, fill, isLocale } from "@/lib/i18n";
import { statusLabel } from "@/lib/labels";
import { keptCodes } from "@/lib/phone/kept-codes";
import { getMessages } from "@/lib/messages";
import { awaitsGoods, orderStatus, orderWay } from "@/lib/order-progress";
import { ONLY_MARKX_AND_PICTURE } from "@/lib/link-card";
import { titled } from "@/lib/title";
import { LINK } from "@/lib/ui";

type Link = { expires: number; signature: string };

function linkOf(raw: Record<string, string | string[] | undefined>): Link | null {
  const one = (value: string | string[] | undefined) => (Array.isArray(value) ? value[0] : value) ?? "";
  const expires = Number.parseInt(one(raw.expires), 10);
  const signature = one(raw.signature);
  return Number.isFinite(expires) && signature.length >= 20 ? { expires, signature } : null;
}

// Read once, for the page and for its title.
const readOrder = cache(async (lang: Locale, id: string, expires: number, signature: string) =>
  (await serverApi()).GET("/api/v1/track/{order_id}", { params: { path: { order_id: id }, query: { expires, signature, lang } } }));

export async function generateMetadata({ params, searchParams }: PageProps<"/[lang]/track/[id]">): Promise<Metadata> {
  const { id } = await params;
  const link = linkOf(await searchParams);
  const named = await titled(params, async (t, lang) => {
    const data = link && (await readOrder(lang, id, link.expires, link.signature)).data;
    return data ? fill(t.orders.code, { code: data.code }) : undefined;
  });
  // Whoever has the address has the order: it is given to nobody (D-048).
  return { ...named, openGraph: ONLY_MARKX_AND_PICTURE, robots: { index: false, follow: false }, referrer: "no-referrer" };
}

// The order page from a secure link, without signing in (blueprint D.14,
// D-048). The API leaves out the recipient's details and every action; a
// forged or expired link is "not found". The handover code comes only on a
// guest's order, whose only page this is (C-07, D-108), and so do the two
// actions: cancelling a shop's part before the shop answers (F-28, D-109), and
// reporting a problem and settling it (D-176).
export default async function TrackPage({ params, searchParams }: PageProps<"/[lang]/track/[id]">) {
  const { lang, id } = await params;
  if (!isLocale(lang)) notFound();
  const link = linkOf(await searchParams);
  if (!link) notFound();
  const { expires, signature } = link;
  const all = await getMessages(lang);
  const t = withErrors(all, ORDER_ERRORS);
  const order = found(await readOrder(lang, id, expires, signature));
  // The photos of a guest's problem open with the order's own link (D-176).
  const api = await serverApi();
  const photos = new Map(
    await Promise.all(
      order.seller_orders.filter((part) => part.problem).map(async (part) => {
        const { data } = await api.GET("/api/v1/track/{order_id}/seller-orders/{seller_order_id}/problem/photos", { params: { path: { order_id: id, seller_order_id: part.id }, query: { expires, signature } } });
        return [part.id, data] as const;
      }),
    ),
  );
  const o = t.orders;
  return (
    <div className="mx-auto max-w-3xl space-y-4">
      {order.is_guest ? <NeedsScript words={t.cart.needsScript} /> : null}
      {order.is_guest ? <KeepCodes mine={false} order={keptCodes(order, lang, t)} /> : null}
      <header className="space-y-1">
        <h1 className="text-2xl font-extrabold">{fill(o.code, { code: order.code })}</h1>
        <p className="text-slate">
          {fill(o.placedOn, { date: formatDateTime(order.created_at, lang) })}
          {order.seller_orders.length > 1 ? ` · ${statusLabel(t, orderStatus(order), orderWay(order))}` : null}
        </p>
        <p className="price text-lg">{orderTotalText(order, lang, o)}</p>
        {order.is_guest ? (
          <Note tone="good" className="space-y-3">
            <p className="font-semibold">{o.guestNote}</p>
            <KeepOrder link={{ id, expires, signature, code: order.code, href: `/${lang}/track/${id}?expires=${expires}&signature=${signature}` }} copy lang={lang} t={{ keep: t.keep, apiErrors: keepErrors(all) }} />
          </Note>
        ) : null}
      </header>
      {order.seller_orders.map((part) => (
        <OrderPart
          key={part.id}
          part={part}
          reasons={order.is_guest}
          lang={lang}
          t={t}
          first={
            <>
              {/* The API gives these on a guest's order only (D-134). */}
              <ReceivedPart part={part} whose={{ orderId: order.id, partId: part.id, expires, signature }} lang={lang} t={t} />
              <FarWay part={part} lang={lang} t={t} />
              {part.handover_code ? <HandoverCode code={part.handover_code} t={o} /> : null}
              <PickUpHere part={part} codeHere={order.is_guest} lang={lang} t={t} />
              <OrderContact part={part} lang={lang} t={o} time={t.time} />
            </>
          }
        >
          {/* What it did is said here: the button goes away with it. */}
          <Notices>
            {guestMayCancel(order, part) ? (
              <GuestCancel orderId={order.id} partId={part.id} expires={expires} signature={signature} lang={lang} words={{ ...cancelWords(t, part.store_name), ...(part.is_late ? { hint: t.guest.cancelLate } : {}) }} done={fill(o.actionDone, { status: t.status.cancelled })} moved={o.movedOn} />
            ) : null}
            {part.can_report_problem ? (
              <GuestProblem
                link={{ orderId: order.id, partId: part.id, expires, signature }} items={part.items.map(({ id: item, title, variant_label, quantity, unit, sizes }) => ({ id: item, title, variant_label, quantity, unit, sizes }))}
                hours={ANSWER_HOURS} open={o.problem} said={fill(o.actionDone, { status: t.status.disputed })} moved={o.movedOn} words={reportWords(t, part.items)} t={{ apiErrors: t.apiErrors }}
              />
            ) : null}
            <ProblemCard
              whose={{ orderId: order.id, partId: part.id, expires, signature }} part={{ problem: part.problem, items: part.items }} digital={false} photos={photos.get(part.id)}
              photoPath={`/api/v1/track/${order.id}/seller-orders/${part.id}/problem/photos?expires=${expires}&signature=${signature}`} lang={lang} t={t}
            />
          </Notices>
          <OrderItems part={part} digital={order.is_digital ?? false} lang={lang} t={t} />
          <OrderHistory part={part} reasons={order.is_guest} lang={lang} t={t} />
        </OrderPart>
      ))}
      <WholeOrder order={order} lang={lang} t={t} />
      {order.is_guest ? (
        <PageLink href={`/${lang}/track/${id}/delete?expires=${expires}&signature=${signature}&code=${order.code}`} className={LINK}>{t.leaving.orderLink}</PageLink>
      ) : null}
      {awaitsGoods(order) ? <p className="text-sm text-slate">{t.product.inspect}</p> : null}
    </div>
  );
}
