import { notFound } from "next/navigation";

import { PageLink } from "@/components/PageLink";
import { NotAllowed } from "@/components/seller/NotAllowed";
import { ConfirmedNumbers, RefuseBuyer, RefusedBuyer, ReportBuyer, type RefusingWords, type Whom } from "@/components/seller/Refusing";
import { allowed } from "@/lib/api/found";
import { serverApi } from "@/lib/api/server";
import { formatDay } from "@/lib/format";
import { fill, isLocale } from "@/lib/i18n";
import { getMessages } from "@/lib/messages";
import { shopTitled } from "@/lib/title";
import { CARD, HEADING, LINK } from "@/lib/ui";
import { langOf } from "@/lib/words-lang";

export const generateMetadata = ({ params }: PageProps<"/[lang]/seller/[sellerId]/refused">) => shopTitled(params, (t) => t.refusing.nav);

const ID = /^[0-9a-f-]{36}$/;
const ERRORS = ["already_reported", "amount_least", "amount_unclear", "buyer_forgotten", "numbers_not_confirmed_now", "order_not_found", "permission_denied", "question_not_found", "rate_limited", "report_target_not_found", "validation_failed", "unknown"] as const;

// From whom this shop takes no orders, and whether it wants a confirmed phone number (D-216). An order and a
// question lead here with the one that they are about, because the page of an order has no room for it.
export default async function RefusedPage({ params, searchParams }: PageProps<"/[lang]/seller/[sellerId]/refused">) {
  const { lang, sellerId } = await params;
  if (!isLocale(lang)) notFound();
  const { order = "", question = "" } = await searchParams as { order?: string; question?: string };
  const [t, api] = await Promise.all([getMessages(lang), serverApi()]);
  const said = allowed(await api.GET("/api/v1/seller/{seller_id}/buyers-refused", { params: { path: { seller_id: sellerId } } }));
  if (!said) return <NotAllowed lang={lang} sellerId={sellerId} t={t} />;
  const r = t.refusing;
  const words: RefusingWords = {
    refusing: r, report: t.report, reasons: t.labels.reportReason,
    apiErrors: Object.fromEntries(ERRORS.map((code) => [code, t.apiErrors[code]])) as RefusingWords["apiErrors"],
  };
  // Whom the order or the question is of, as the shop knows them.
  const of: Whom | null = ID.test(order) ? { seller_order_id: order } : ID.test(question) ? { question_id: question } : null;
  const whom = of ? (await api.GET("/api/v1/seller/{seller_id}/buyers-refused/whom", { params: { path: { seller_id: sellerId }, query: of } })).data : undefined;
  const called = !whom ? "" : whom.question ? fill(r.whoAsked, { question: whom.question }) : whom.name ? fill(r.whoOrdered, { name: whom.name, code: whom.order_code ?? "" }) : fill(t.orders.code, { code: whom.order_code ?? "" });
  return (
    <div className="max-w-2xl space-y-6">
      <h1 className="text-2xl font-extrabold">{r.nav}</h1>
      <p className="text-slate">{r.lead}</p>
      {whom && of ? (
        <section aria-labelledby="whom" className={`${CARD} space-y-3 p-4`} data-whom="">
          <h2 id="whom" className={`${HEADING} wrap-anywhere`}>{called}</h2>
          {whom.refused ? <p className="font-semibold">{r.done}</p> : !whom.known ? <p>{t.apiErrors.buyer_forgotten}</p> : (
            <>
              <p>{r.what}</p>
              <RefuseBuyer sellerId={sellerId} whom={of} t={words} />
            </>
          )}
          <ReportBuyer sellerId={sellerId} whom={of} t={words} />
        </section>
      ) : null}
      <section aria-labelledby="refused" className="space-y-3">
        <h2 id="refused" className={HEADING}>{r.listTitle}</h2>
        {said.buyers.length > 1 ? <p className="text-sm text-slate">{r.twice}</p> : null}
        {said.buyers.length ? (
          <ul className="space-y-3">
            {said.buyers.map((one) => (
              <li key={one.id} className={`${CARD} flex flex-wrap items-center justify-between gap-3 p-4`}>
                <RefusedBuyer sellerId={sellerId} id={one.id} t={words}>
                  {one.question ? <p lang={langOf(one.question, lang)} className="font-semibold wrap-anywhere">«{one.question}»</p> : one.name ? <p className="font-semibold wrap-anywhere">{one.name}</p> : one.seller_order_id ? null : <p className="font-semibold">{r.whoAskedOnce}</p>}
                  {one.seller_order_id ? <PageLink href={`/${lang}/seller/${sellerId}/orders/${one.seller_order_id}`} className={LINK}>{fill(t.orders.code, { code: one.order_code ?? "" })}</PageLink> : null}
                  <p className="text-sm text-slate">{one.until ? fill(r.sinceUntil, { date: formatDay(one.refused_at, lang), until: formatDay(one.until, lang) }) : fill(r.since, { date: formatDay(one.refused_at, lang) })}</p>
                </RefusedBuyer>
              </li>
            ))}
          </ul>
        ) : <p>{r.none} {r.noneHow}</p>}
      </section>
      <section aria-labelledby="numbers" className={`${CARD} space-y-3 p-4`}>
        <h2 id="numbers" className={HEADING}>{r.numberTitle}</h2>
        <p>{r.numberLead}</p>
        {said.can_confirm_numbers ? null : <p className="font-semibold text-clay">{r.numberNotNow}</p>}
        <ConfirmedNumbers sellerId={sellerId} from={said.confirmed_number_from_santim} possible={said.can_confirm_numbers} t={words} />
      </section>
    </div>
  );
}
