import type { Metadata } from "next";
import { notFound } from "next/navigation";
import { cache } from "react";

import { GuestCancel } from "@/components/GuestCancel";
import { KeepOrder } from "@/components/KeepOrder";
import { NeedsScript } from "@/components/NeedsScript";
import { Note } from "@/components/Note";
import { Notices } from "@/components/Notices";
import { HandoverCode, OrderContact, OrderHistory, OrderItems, OrderPart, orderTotalText, WholeOrder } from "@/components/OrderParts";
import { ReceivedPart } from "@/components/ReceivedPart";
import { found } from "@/lib/api/found";
import { serverApi } from "@/lib/api/server";
import { formatDateTime } from "@/lib/format";
import { cancelWords, guestMayCancel } from "@/lib/guest-cancel";
import { keepErrors } from "@/lib/page-errors";
import { type Locale, fill, isLocale } from "@/lib/i18n";
import { statusLabel } from "@/lib/labels";
import { isLite } from "@/lib/lite-server";
import { getMessages } from "@/lib/messages";
import { awaitsGoods, orderStatus, orderWay } from "@/lib/order-progress";
import { ONLY_MARKX_AND_PICTURE } from "@/lib/link-card";
import { titled } from "@/lib/title";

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
// guest's order, whose only page this is (C-07, D-108), and so does the one
// action: cancelling a shop's part before the shop answers (F-28, D-109).
export default async function TrackPage({ params, searchParams }: PageProps<"/[lang]/track/[id]">) {
  const { lang, id } = await params;
  if (!isLocale(lang)) notFound();
  const link = linkOf(await searchParams);
  if (!link) notFound();
  const { expires, signature } = link;
  const [t, lite] = await Promise.all([getMessages(lang), isLite()]);
  const order = found(await readOrder(lang, id, expires, signature));
  const o = t.orders;
  return (
    <div className="mx-auto max-w-3xl space-y-4">
      {order.is_guest ? <NeedsScript words={t.cart.needsScript} /> : null}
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
            <KeepOrder link={{ id, expires, signature, code: order.code, href: `/${lang}/track/${id}?expires=${expires}&signature=${signature}` }} copy lang={lang} t={{ keep: t.keep, apiErrors: keepErrors(t) }} />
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
              {part.handover_code ? <HandoverCode code={part.handover_code} t={o} /> : null}
              <OrderContact part={part} lang={lang} t={o} />
            </>
          }
        >
          {/* What it did is said here: the button goes away with it. */}
          <Notices>
            {guestMayCancel(order, part) ? (
              <GuestCancel orderId={order.id} partId={part.id} expires={expires} signature={signature} lang={lang} words={cancelWords(t, part.store_name)} done={fill(o.actionDone, { status: t.status.cancelled })} moved={o.movedOn} />
            ) : null}
          </Notices>
          <OrderItems part={part} digital={order.is_digital ?? false} lang={lang} t={t} lite={lite} />
          <OrderHistory part={part} reasons={order.is_guest} lang={lang} t={t} />
        </OrderPart>
      ))}
      <WholeOrder order={order} lang={lang} t={t} />
      {awaitsGoods(order) ? <p className="text-sm text-slate">{t.product.inspect}</p> : null}
    </div>
  );
}
