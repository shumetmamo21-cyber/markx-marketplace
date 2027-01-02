import { notFound, redirect } from "next/navigation";

import { Countdown } from "@/components/Countdown";
import { EmptyState } from "@/components/EmptyState";
import { Older } from "@/components/Older";
import { PageLink } from "@/components/PageLink";
import { ProductThumb } from "@/components/ProductThumb";
import { NotAllowed } from "@/components/seller/NotAllowed";
import { ProblemsLine } from "@/components/seller/SellerSummary";
import { ShopStatusBadge } from "@/components/StatusBadge";
import { Tabs } from "@/components/Tabs";
import { allowed, tried } from "@/lib/api/found";
import { serverApi } from "@/lib/api/server";
import { lastSaid } from "@/lib/digital-pay";
import type { operations } from "@/lib/api/schema";
import { feeLine, shopKeeps } from "@/lib/bills";
import { formatDateTime, formatDay, formatPrice } from "@/lib/format";
import { fill, isLocale } from "@/lib/i18n";
import { getMessages } from "@/lib/messages";
import { SHOP_PAGE, pageBefore, pageOf } from "@/lib/orders-view";
import { shopTitled } from "@/lib/title";
import { BADGE, CARD } from "@/lib/ui";
import { times } from "@/lib/units";
import { langOf } from "@/lib/words-lang";

type Status = NonNullable<NonNullable<operations["list_seller_orders_api_v1_seller__seller_id__orders_get"]["parameters"]["query"]>["status"]>;

export const generateMetadata = ({ params }: PageProps<"/[lang]/seller/[sellerId]/orders">) => shopTitled(params, (t) => t.seller.navOrders);

const PHOTOS = 3;

// Tabs over the API's status filter; some combine several: what the summary
// counts as "to prepare" is what stands under "to pack" (D-124).
const TABS: Record<string, Status[]> = {
  placed: ["placed"],
  confirmed: ["confirmed", "paid"],
  ready: ["ready"],
  on_the_way: ["out_for_delivery", "delivery_failed"],
  done: ["delivered", "disputed", "completed"],
  all: [],
};

export default async function SellerOrdersPage({ params, searchParams }: PageProps<"/[lang]/seller/[sellerId]/orders">) {
  const { lang, sellerId } = await params;
  if (!isLocale(lang)) notFound();
  const t = await getMessages(lang);
  const search = await searchParams;
  const tab = typeof search.tab === "string" && search.tab in TABS ? search.tab : "placed";
  const before = pageBefore(search.before);
  const newest = `/${lang}/seller/${sellerId}/orders?tab=${tab}`;
  const api = await serverApi();
  const statuses = TABS[tab] ?? [];
  const path = { seller_id: sellerId };
  const [results, summary] = await Promise.all([
    Promise.all((statuses.length ? statuses : [undefined]).map((status) =>
      api.GET("/api/v1/seller/{seller_id}/orders", { params: { path, query: { lang, status, before, limit: SHOP_PAGE + 1 } } }),
    )),
    // The orders stand without it.
    tried(api.GET("/api/v1/seller/{seller_id}/summary", { params: { path } })),
  ]);
  const lists = results.map(allowed).filter((list) => list !== null);
  if (lists.length < results.length) return <NotAllowed lang={lang} sellerId={sellerId} t={t} />;
  // Each status comes by itself, the newest first (an order's id carries its
  // time); the newest of them all make the page.
  const all = lists.flat().sort((a, b) => (a.id < b.id ? 1 : -1));
  const { page: orders, older } = pageOf(all, SHOP_PAGE);
  // An older page whose orders have all moved on since is no empty list.
  if (before && orders.length === 0) redirect(newest);
  // The newest stands first, but the time to answer runs out first for
  // another, which may be on an older page: that one is named above them.
  const first = summary.data?.orders?.answer_first;
  const urgent = tab === "placed" && first && orders[0]?.id !== first.seller_order_id ? first : null;
  const s = t.seller;
  const keeps = (order: (typeof orders)[number]) => {
    const amount = shopKeeps(order);
    return amount === null ? null : <span className="price text-ink">{fill(s.payout, { amount: formatPrice(amount, lang) })}</span>;
  };

  return (
    <div className="space-y-4">
      <h1 className="text-2xl font-extrabold">{s.navOrders}</h1>
      <Tabs
        label={s.navOrders}
        tabs={Object.keys(TABS).map((key) => ({ href: `/${lang}/seller/${sellerId}/orders?tab=${key}`, text: s[`tab_${key}` as "tab_placed"], here: key === tab }))}
      />
      <ProblemsLine orders={summary.data?.orders} base={`/${lang}/seller/${sellerId}`} t={t} />
      {orders.length === 0 ? <EmptyState title={s.empty} /> : null}
      {urgent ? (
        <PageLink href={`/${lang}/seller/${sellerId}/orders/${urgent.seller_order_id}`} className="flex min-h-12 flex-wrap items-center gap-x-3 rounded-card border border-highland bg-mint px-4 py-2 hover:underline">
          <span className="font-bold">{fill(s.answerFirst, { code: urgent.order_code })}</span>
          <Countdown deadline={urgent.answer_by} byText={fill(s.answerBy, { time: formatDateTime(urgent.answer_by, lang) })} leftText={s.answerLeft} lateText={s.answerLate} />
        </PageLink>
      ) : null}
      <ul className="space-y-3">
        {orders.map((order) => (
          <li key={order.id}>
            <PageLink href={`/${lang}/seller/${sellerId}/orders/${order.id}`} className={`${CARD} block space-y-2 p-4 hover:border-highland`}>
              <p className="flex flex-wrap items-center justify-between gap-2">
                <span>
                  <span className="font-bold">{fill(t.orders.code, { code: order.order_code })}</span>{" "}
                  <span className="text-sm text-slate">· {formatDay(order.placed_at, lang)}</span>
                </span>
                <ShopStatusBadge status={order.status} delivery={order.delivery_method} t={t} />
              </p>
              <div className={order.items.length > 1 ? "space-y-1" : "flex flex-wrap items-center gap-3"}>
                <span className="flex shrink-0 gap-2">
                  {order.items.slice(0, PHOTOS).map((item) => <ProductThumb key={item.id} url={item.thumb_url} size={48} />)}
                </span>
                <p className="min-w-0 flex-1 basis-32 text-sm">
                  {order.items.map((item, index) => <span key={item.id}>{index ? ", " : ""}{times(item.quantity, item.unit, t.units)} <span lang={langOf(item.title, lang)}>{item.title}</span>{item.variant_label ? ` (${item.variant_label})` : ""}</span>)}
                </p>
              </div>
              <p className="flex flex-wrap gap-x-4 text-sm text-slate">
                {keeps(order)}
                {order.status === "placed" && feeLine(order).kind === "estimate" ? <span>{fill(s.fee, { amount: formatPrice(feeLine(order).amount, lang) })}</span> : null}
                {order.delivery_method === "digital" ? (
                  // A digital order (D-115) has no area: nothing is carried.
                  <span>{t.digital.badge}</span>
                ) : order.delivery_method === "shop_collection" ? (
                  <span>{s.pickedUp}</span>
                ) : (
                  <span>{fill(s.buyerArea, { area: (lang === "am" ? order.delivery_area.area_name_am : order.delivery_area.area_name_en) ?? "" })}</span>
                )}
              </p>
              {/* The buyer has said it, and the shop has neither written it down nor answered (D-206). */}
              {order.status === "confirmed" && order.digital_payment && lastSaid(order.digital_payment) === "waiting" ? <p className={`${BADGE} w-fit`} data-says-paid="">{s.buyerSaysPaid}</p> : null}
              {order.status === "placed" ? (
                <p className="text-sm">
                  <Countdown
                    deadline={order.response_deadline}
                    byText={fill(s.answerBy, { time: formatDateTime(order.response_deadline, lang) })}
                    leftText={s.answerLeft}
                    lateText={s.answerLate}
                  />
                </p>
              ) : null}
            </PageLink>
          </li>
        ))}
      </ul>
      <Older list={s.navOrders} newest={before ? newest : null} older={older ? `${newest}&before=${older}` : null} words={t.orders} />
    </div>
  );
}
