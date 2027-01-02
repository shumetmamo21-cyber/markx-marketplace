import { SHORTS } from "@/lib/brand";
import { notFound } from "next/navigation";

import { sizedGoods } from "@/lib/which-size";
import { DispatchForm, FeeReversalForm, ReissueCodeForm, ResolveProblemForm } from "@/components/admin/StaffActions";
import { WithAmount } from "@/components/AmountLine";
import { StaffPaid } from "@/components/DigitalPayPart";
import { StaffRiderLink } from "@/components/admin/StaffRiderLink";
import { StaffReceived } from "@/components/admin/StaffReceived";
import { ByPhone } from "@/components/admin/ByPhone";
import { HowItWent } from "@/components/admin/HowItWent";
import { OrdersList, SHOWS } from "@/components/admin/OrdersList";
import { FoldTitle } from "@/components/Fold";
import { Icon } from "@/components/Icon";
import { PageLink } from "@/components/PageLink";
import { RiderThen } from "@/components/RiderThen";
import { MadeToOrderLine } from "@/components/MadeToOrder";
import { Note } from "@/components/Note";
import { StaffProblem } from "@/components/admin/StaffProblem";
import { ProductThumb } from "@/components/ProductThumb";
import { ShopWords } from "@/components/ShopWords";
import { StatusBadge } from "@/components/StatusBadge";
import { allowed, found } from "@/lib/api/found";
import { serverApi } from "@/lib/api/server";
import { formatDateTime, formatPrice } from "@/lib/format";
import { fill, isLocale, listed } from "@/lib/i18n";
import { actorWords, statusLabel } from "@/lib/labels";
import { getMessages } from "@/lib/messages";
import { orderWay } from "@/lib/order-progress";
import { reasonText } from "@/lib/order-reason";
import { passOnWords } from "@/lib/rider-words";
import { staffRules } from "@/lib/rules";
import { getMe } from "@/lib/session";
import { staffTitled } from "@/lib/title";
import { BACK } from "@/lib/icons";
import { BUTTON, CARD, FIELD, HEADING, LINK } from "@/lib/ui";
import { times } from "@/lib/units";

const PART = /^[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}$/;
// As somebody says it on the phone: also without the two letters or the line between (D-206).
const CODE = /^(?:[A-Z]{2})?[34679ACDEFGHJKMNPQRTUVWXY]{6}$/;

export const generateMetadata = ({ params }: PageProps<"/[lang]/admin/orders">) => staffTitled(params, (t) => t.admin.navOrders);

// The orders desk (P11): first the list, what needs somebody before everything (D-165); any order by its code, every part with its full
// timeline; dispatch, a new handover code, and problem decisions. Staff
// never see the handover code itself.
export default async function OrdersDeskPage({ params, searchParams }: PageProps<"/[lang]/admin/orders">) {
  const { lang } = await params;
  if (!isLocale(lang)) notFound();
  const messages = await getMessages(lang);
  const query = await searchParams;
  const one = (value: string | string[] | undefined) => (typeof value === "string" ? value : "");
  const code = one(query.code).replace(/[\s-]+/g, "").toUpperCase();
  // Without a code the page is the list (D-165).
  const show = SHOWS.find((name) => name === query.show) ?? "needs";
  const before = PART.test(one(query.before)) ? one(query.before) : undefined;
  const api = await serverApi();
  const t = { ...messages, admin: staffRules(messages.admin, (await api.GET("/api/v1/help", {})).data) };
  const asked = CODE.test(code) ? await api.GET("/api/v1/admin/orders/{code}", { params: { path: { code }, query: { lang } } }) : null;
  const list = code ? null : await api.GET("/api/v1/admin/orders", { params: { query: { show, before } } });
  if ((asked ?? list)?.response.status === 403) return <p role="alert" className="font-semibold text-clay">{t.admin.notAllowed}</p>;
  // "No order has that code" only when MarkX says so.
  const order = asked && asked.response.status !== 404 ? found(asked) : undefined;
  // Evidence on each reported problem, for staff who handle cases; for other
  // roles the API refuses and nothing is shown.
  const photos = new Map(
    await Promise.all(
      (order?.seller_orders ?? []).filter((part) => part.problem).map(async (part) => {
        const evidence = await api.GET("/api/v1/admin/orders/seller-orders/{seller_order_id}/problem/photos", { params: { path: { seller_order_id: part.id } } });
        return [part.id, allowed(evidence) ?? []] as const;
      }),
    ),
  );
  const a = t.admin;
  // The order's own copy of the name, the numbers and the place.
  const said = (key: string) => String(order?.address?.[key] ?? "").trim();
  const text = { admin: a, apiErrors: t.apiErrors };
  // Taking back MarkX's fee on a completed sale is a money decision (D-116).
  const may = (await getMe())?.staff?.capabilities ?? [];
  const approvesMoney = may.includes("approve_money");
  const handlesCases = may.includes("handle_cases");
  const sends = may.includes("intervene_in_orders");
  return (
    <div className="space-y-4">
      <h1 className="text-2xl font-extrabold">{a.ordersTitle}</h1>
      <form method="get" className="flex max-w-md items-end gap-2">
        <label className="flex-1 space-y-1">
          <span className="block text-sm font-semibold">{a.findCode}</span>
          <input name="code" defaultValue={code} placeholder={`${SHORTS[0]}-…`} autoCapitalize="characters" autoComplete="off" className={`${FIELD} uppercase`} />
        </label>
        <button type="submit" className={BUTTON}>{a.find}</button>
      </form>
      {code ? <PageLink href={`/${lang}/admin/orders`} className={LINK}><Icon d={BACK} className="h-4 w-4" />{t.desk.back}</PageLink> : null}
      {list ? <OrdersList show={show} before={before !== undefined} found={found(list)} lang={lang} t={messages} /> : null}
      {code && !order ? <p role="alert" className="text-clay">{a.notFound}</p> : null}
      {order ? (
        <div className="space-y-4">
          <p className="text-slate">
            {fill(t.orders.code, { code: order.code })} · {formatDateTime(order.created_at, lang)} · {statusLabel(t, order.status, orderWay(order))} · {formatPrice(order.grand_total_santim, lang)}
          </p>
          {order.seller_orders.map((part) => (
            <section key={part.id} className={`${CARD} space-y-3 p-4`}>
              <div className="flex flex-wrap items-center justify-between gap-2">
                <h2 className={`${HEADING} min-w-0 wrap-anywhere`}>{part.store_name}</h2>
                <StatusBadge status={part.status} delivery={part.delivery_method} t={t} />
              </div>
              <ul className="space-y-2 text-sm">
                {part.items.map((item) => (
                  <li key={item.id} className="flex flex-wrap items-center gap-3">
                    <ProductThumb url={item.thumb_url} size={48} />
                    <WithAmount amount={formatPrice(item.line_total_santim, lang)}>
                      {times(item.quantity, item.unit, t.units)} <ShopWords page={lang}>{item.title}</ShopWords>{item.variant_label ? ` (${item.variant_label})` : ""}
                      <MadeToOrderLine days={item.made_to_order_days} note={item.buyer_note} words={{ madeToOrder: t.orders.madeToOrder, note: t.orders.buyerNote }} />
                    </WithAmount>
                  </li>
                ))}
              </ul>
              <HowItWent part={part} to={said(`town_name_${lang}`)} lang={lang} t={t} />
              {part.problem ? (
                <Note tone="problem" className="space-y-2 text-sm">
                  <p className="font-semibold">{t.problemType[part.problem.problem_type as keyof typeof t.problemType] ?? part.problem.problem_type}</p>
                  <p className="whitespace-pre-line wrap-anywhere">{part.problem.description}</p>
                  <StaffProblem problem={part.problem} items={part.items} digital={order.is_digital ?? false} photos={photos.get(part.id) ?? []} lang={lang} t={t} />
                </Note>
              ) : null}
              <StaffPaid part={part} lang={lang} t={t} />
              <StaffReceived part={part} guest={order.is_guest ?? false} decides={handlesCases} lang={lang} t={t} />
              {part.status === "disputed" ? (
                <div className="space-y-2 border-t border-line pt-3">
                  <h3 className="font-bold">{a.decideTitle}</h3>
                  {part.problem && part.problem.stage !== "staff" ? <p className="text-sm">{a.decideMeanwhile}</p> : null}
                  <ResolveProblemForm sellerOrderId={part.id} digital={order.is_digital ?? false} goods={part.problem ? sizedGoods(part.problem, part.items) : []} sizes={{ ask: t.settle.sendWhich, left: t.settle.sizeFree }} t={text} />
                </div>
              ) : null}
              {["ready", "delivery_failed"].includes(part.status) && part.delivery_method !== "shop_collection" ? (
                <div className="border-t border-line pt-3"><DispatchForm sellerOrderId={part.id} before={part.status === "delivery_failed" ? part.shipment : undefined} same={t.seller.riderSame} far={part.shipment.to_other_town || part.delivery_method === "transport" ? { byTransport: part.delivery_method === "transport", words: t.seller } : null} t={text} /></div>
              ) : null}
              {part.status === "out_for_delivery" && sends && part.delivery_method !== "transport" ? (
                <div className="border-t border-line pt-3"><StaffRiderLink partId={part.id} phone={part.shipment.rider_phone} t={passOnWords(t)} /></div>
              ) : null}
              {handlesCases ? (
                <ByPhone
                  part={{ id: part.id, by_phone: part.by_phone }}
                  who={said("recipient_name")}
                  where={listed([...new Set([said(`area_name_${lang}`), said(`region_name_${lang}`), said("landmark")])], lang)}
                  numbers={[said("phone"), said("phone2")].filter(Boolean)}
                  lang={lang}
                  t={{ admin: a, apiErrors: t.apiErrors }}
                />
              ) : null}
              {["ready", "out_for_delivery", "delivery_failed"].includes(part.status) ? (
                <div className="border-t border-line pt-3"><ReissueCodeForm sellerOrderId={part.id} t={text} /></div>
              ) : null}
              {part.status === "completed" && approvesMoney ? (
                <details className="border-t border-line pt-3">
                  <FoldTitle>{a.feeReversalTitle}</FoldTitle>
                  <FeeReversalForm sellerOrderId={part.id} t={text} />
                </details>
              ) : null}
              <details>
                <FoldTitle>{t.orders.timeline}</FoldTitle>
                <ol className="space-y-1 border-l-2 border-line pl-4 text-sm">
                  {part.events.map((event, i) => (
                    <li key={i}>
                      <span className="font-semibold">{statusLabel(t, event.to_status, part.delivery_method)}</span>
                      <span className="text-slate"> · {actorWords(t, event.actor_type)} · {formatDateTime(event.occurred_at, lang)}</span>
                      <RiderThen event={event} t={t.orders} />
                      {event.reason ? <span className="block text-slate">{reasonText(t, event.reason)}</span> : null}
                    </li>
                  ))}
                </ol>
              </details>
            </section>
          ))}
        </div>
      ) : null}
    </div>
  );
}
