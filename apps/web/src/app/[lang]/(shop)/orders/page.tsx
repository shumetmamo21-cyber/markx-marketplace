import { notFound, redirect } from "next/navigation";

import { EmptyState } from "@/components/EmptyState";
import { NotForStaff } from "@/components/NotForStaff";
import { Older } from "@/components/Older";
import { orderTotalText } from "@/components/OrderParts";
import { OrderTabs } from "@/components/OrderTabs";
import { PageLink } from "@/components/PageLink";
import { ProductThumb } from "@/components/ProductThumb";
import { ShopWords } from "@/components/ShopWords";
import { StatusBadge } from "@/components/StatusBadge";
import { found } from "@/lib/api/found";
import { serverApi } from "@/lib/api/server";
import { formatDay } from "@/lib/format";
import { fill, isLocale } from "@/lib/i18n";
import { getMessages } from "@/lib/messages";
import { orderStatus, orderWay } from "@/lib/order-progress";
import { ordersHref, ordersView, pageOf } from "@/lib/orders-view";
import { getSignedIn } from "@/lib/session";
import { titled } from "@/lib/title";
import { BUTTON, CARD } from "@/lib/ui";
import { times } from "@/lib/units";

export const generateMetadata = ({ params }: PageProps<"/[lang]/orders">) => titled(params, (t) => t.orders.title);

/** PROVISIONAL (P-124-6): orders on one page of the list. */
const PAGE_SIZE = 20;

// The buyer's orders (blueprint I.5), newest first: all of them, or only
// those still to receive (D-124). Each stands on a card with its shops, its
// first photo, where it is and what it came to.
export default async function OrdersPage({ params, searchParams }: PageProps<"/[lang]/orders">) {
  const { lang } = await params;
  if (!isLocale(lang)) notFound();
  const view = ordersView(await searchParams);
  if (!(await getSignedIn())) redirect(`/${lang}/sign-in?next=${encodeURIComponent(ordersHref(lang, view))}`);
  const t = await getMessages(lang);
  const api = await serverApi();
  // One more than a page holds says whether there is an older page.
  const [list, waiting, toReview] = await Promise.all([
    api.GET("/api/v1/me/orders", { params: { query: { lang, show: view.show, before: view.before, limit: PAGE_SIZE + 1 } } }),
    api.GET("/api/v1/me/orders/count", {}),
    api.GET("/api/v1/me/reviews/pending", { params: { query: { lang } } }),
  ]);
  if (list.response.status === 403) return <NotForStaff lang={lang} t={t} />;
  const o = t.orders;
  const answered = found(list);
  // An older page whose orders have all arrived since is no empty list.
  if (view.before && answered.length === 0) redirect(ordersHref(lang, { show: view.show }));
  const { page: orders, older } = pageOf(answered, PAGE_SIZE);
  return (
    <div className="mx-auto max-w-3xl space-y-4">
      <h1 className="text-2xl font-extrabold">{o.title}</h1>
      <OrderTabs lang={lang} here={view.show} toReceive={waiting.data?.to_receive} toReview={toReview.data?.length} t={t} />
      {orders.length === 0 ? (
        <EmptyState title={view.show === "all" ? o.empty : o.toReceiveNone} lead={view.show === "all" ? o.emptyLead : undefined}>
          <PageLink href={`/${lang}`} className={BUTTON}>{t.cart.browse}</PageLink>
        </EmptyState>
      ) : (
        <ul className="space-y-3">
          {orders.map((order) => {
            const items = order.seller_orders.flatMap((part) => part.items);
            const [first] = items;
            return (
              <li key={order.id}>
                {/* As low as it can be, so that several stand on a phone's screen. */}
                <PageLink href={`/${lang}/orders/${order.id}`} className={`${CARD} group flex flex-wrap items-start gap-3 p-3 hover:border-highland`}>
                  <ProductThumb url={first?.thumb_url} size={64} />
                  <div className="min-w-0 flex-1 basis-40 space-y-1">
                    <div className="flex flex-wrap items-center justify-between gap-x-2 gap-y-1">
                      <p className="min-w-0 break-words font-bold">{order.seller_orders.map((part) => part.store_name).join(" · ")}</p>
                      <StatusBadge status={orderStatus(order)} delivery={orderWay(order)} t={t} />
                    </div>
                    {first ? <p className="text-sm">{times(first.quantity, first.unit, t.units)} <ShopWords page={lang}>{first.title}</ShopWords>{first.variant_label ? ` (${first.variant_label})` : ""}{items.length > 1 ? ` ${fill(o.more, { count: items.length - 1 })}` : ""}</p> : null}
                    <div className="flex flex-wrap items-baseline justify-between gap-x-3">
                      <p className="text-sm text-slate">{fill(o.code, { code: order.code })} · {formatDay(order.created_at, lang)}</p>
                      <p className="price">{orderTotalText(order, lang, o)}</p>
                    </div>
                  </div>
                </PageLink>
              </li>
            );
          })}
        </ul>
      )}
      <Older list={t.orders.title} newest={view.before ? ordersHref(lang, { show: view.show }) : null} older={older ? ordersHref(lang, { show: view.show, before: older }) : null} words={o} />
    </div>
  );
}
