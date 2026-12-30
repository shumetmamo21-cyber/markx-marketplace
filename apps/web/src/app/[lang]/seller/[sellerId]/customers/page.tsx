import { notFound } from "next/navigation";

import { EmptyState } from "@/components/EmptyState";
import { Icon } from "@/components/Icon";
import { More } from "@/components/More";
import { PageForm } from "@/components/PageForm";
import { PageLink } from "@/components/PageLink";
import { NotAllowed } from "@/components/seller/NotAllowed";
import { allowed } from "@/lib/api/found";
import { serverApi } from "@/lib/api/server";
import { formatDateTime, formatPrice } from "@/lib/format";
import { fill, isLocale } from "@/lib/i18n";
import { NEXT } from "@/lib/icons";
import { statusLabel } from "@/lib/labels";
import { getMessages } from "@/lib/messages";
import { askedMore } from "@/lib/more";
import { shopTitled } from "@/lib/title";
import { BUTTON_QUIET, CARD, FIELD } from "@/lib/ui";
import { firstSigns } from "@/lib/words-lang";

export const generateMetadata = ({ params }: PageProps<"/[lang]/seller/[sellerId]/customers">) => shopTitled(params, (t) => t.seller.customersTitle);

// The shop's own customers (blueprint S-11; D-106): the people whose orders
// it confirmed, with only what their order pages already show it (name,
// phone, area), newest first. The API builds the list and decides who may
// see it (the members who see buyers' contacts, C.3); this shows it.
/** So many at first, and with each "more" (D-193). */
const STEP = 200;

export default async function SellerCustomersPage({ params, searchParams }: PageProps<"/[lang]/seller/[sellerId]/customers">) {
  const { lang, sellerId } = await params;
  if (!isLocale(lang)) notFound();
  const { q: raw, more } = await searchParams;
  const many = askedMore(more, STEP);
  const q = firstSigns(((Array.isArray(raw) ? raw[0] : raw) ?? "").trim(), 60);
  const t = await getMessages(lang);
  const api = await serverApi();
  const customers = allowed(await api.GET("/api/v1/seller/{seller_id}/customers", {
    params: { path: { seller_id: sellerId }, query: { lang, q: q || undefined, limit: many + 1 } },
  }));
  const s = t.seller;
  if (!customers) return <NotAllowed lang={lang} sellerId={sellerId} t={t} />;
  return (
    <div className="space-y-4">
      <h1 className="text-2xl font-extrabold">{s.customersTitle}</h1>
      <p className="text-slate">{s.customersLead}</p>
      <PageForm action={`/${lang}/seller/${sellerId}/customers`} role="search" className="flex flex-wrap items-end gap-2">
        <label className="min-w-0 flex-1 basis-40 space-y-1">
          <span className="block text-sm font-semibold">{s.customersSearch}</span>
          <input name="q" defaultValue={q} maxLength={60} className={FIELD} />
        </label>
        <button type="submit" className={BUTTON_QUIET}>{s.customersFind}</button>
      </PageForm>
      {customers.length === 0 ? <EmptyState title={q ? s.customersNoMatch : s.customersNone} /> : null}
      <ul id="customers" className="space-y-3">
        {customers.slice(0, many).map((customer) => (
          <li key={customer.phone} className={`${CARD} space-y-2 p-4`}>
            <div className="flex flex-wrap items-start justify-between gap-2">
              <div className="min-w-0">
                <p className="font-bold wrap-anywhere">{customer.name}</p>
                {/* Whoever picked everything up has said no place (D-187). */}
                {customer.area_name ? <p className="text-sm text-slate">{customer.area_name}</p> : null}
              </div>
              <a href={`tel:${customer.phone}`} className={`${BUTTON_QUIET} max-w-full wrap-anywhere`}>
                {fill(s.customerCall, { phone: customer.phone })}
              </a>
            </div>
            <p className="text-sm">
              {fill(s.customerOrders, { count: customer.orders, completed: customer.completed_orders })} · {fill(s.customerLast, { date: formatDateTime(customer.last_order_at, lang) })}
            </p>
            <ul className="divide-y divide-line border-t border-line text-sm">
              {customer.recent_orders.map((order) => (
                <li key={order.seller_order_id}>
                  <PageLink href={`/${lang}/seller/${sellerId}/orders/${order.seller_order_id}`} className="group flex min-h-12 flex-wrap items-center gap-x-2 py-1.5">
                    <span className="min-w-0 flex-1 basis-32">
                      <span className="block font-semibold group-hover:underline">{fill(t.orders.code, { code: order.order_code })}</span>
                      <span className="block text-slate">{statusLabel(t, order.status, order.delivery_method)}</span>
                    </span>
                    <span className="price shrink-0 font-bold">{formatPrice(order.total_santim, lang)}</span>
                    <Icon d={NEXT} className="h-4 w-4 text-slate" />
                  </PageLink>
                </li>
              ))}
            </ul>
          </li>
        ))}
      </ul>
      <More path={`/${lang}/seller/${sellerId}/customers`} query={{ q }} list="customers" shown={Math.min(customers.length, many)} many={many} step={STEP} there={customers.length > many} t={t} />
    </div>
  );
}
