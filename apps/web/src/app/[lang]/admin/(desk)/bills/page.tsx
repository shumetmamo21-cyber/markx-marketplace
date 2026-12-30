import { notFound } from "next/navigation";

import { BillSummary, saidWords } from "@/components/BillView";
import { EmptyState } from "@/components/EmptyState";
import { More } from "@/components/More";
import { PageLink } from "@/components/PageLink";
import { found } from "@/lib/api/found";
import { serverApi } from "@/lib/api/server";
import { fill, isLocale } from "@/lib/i18n";
import { getMessages } from "@/lib/messages";
import { askedMore } from "@/lib/more";
import { getMe } from "@/lib/session";
import { staffTitled } from "@/lib/title";
import { BUTTON, CARD, CHIP, CHIP_CHOSEN, FIELD, HEADING } from "@/lib/ui";

const STATUSES = ["told", "draft", "sent", "paid"] as const;
type Status = (typeof STATUSES)[number];
/** So many at first, and with each "more" (D-193). */
const STEP = 200;

export const generateMetadata = ({ params }: PageProps<"/[lang]/admin/bills">) => staffTitled(params, (t) => t.admin.navBills);

// The shops' monthly bills (D-116): each month MarkX prepares one draft per
// shop from its completed sales; staff check it and send it. First stand the bills
// whose shop says that it has paid: staff look, and answer (D-175; "approve
// money", C.4). The API checks the capability again.
export default async function BillsPage({ params, searchParams }: PageProps<"/[lang]/admin/bills">) {
  const { lang } = await params;
  if (!isLocale(lang)) notFound();
  const t = await getMessages(lang);
  const a = t.admin;
  const me = await getMe();
  if (!me?.staff?.capabilities.includes("approve_money")) return <p role="alert" className="font-semibold text-clay">{a.notAllowed}</p>;
  const query = await searchParams;
  const status = STATUSES.find((s) => s === query.status) as Status | undefined;
  // The number that stood beside a payment (D-175).
  const number = typeof query.number === "string" && query.number.trim() ? query.number.trim().slice(0, 40) : undefined;
  const many = askedMore(query.more, STEP);
  const api = await serverApi();
  const data = found(await api.GET("/api/v1/admin/bills", { params: { query: { limit: many, ...(status ? { status } : {}), ...(number ? { number } : {}) } } }));
  const { bills } = data;
  const tabs: [Status | undefined, string][] = [
    [undefined, a.billsAll],
    ["told", a.billsTold],
    ["draft", t.seller.billStage_draft],
    ["sent", t.seller.billStage_due],
    ["paid", t.seller.billStage_paid],
  ];
  return (
    <div className="space-y-4">
      <h1 className="text-2xl font-extrabold">{a.billsTitle}</h1>
      <p className="max-w-prose text-slate">{a.billsLead}</p>
      <nav aria-label={a.billsTitle} className="flex flex-wrap gap-2">
        {tabs.map(([tab, label]) => (
          <PageLink
            key={label}
            href={`/${lang}/admin/bills${tab ? `?status=${tab}` : ""}`}
            aria-current={tab === status && !number ? "page" : undefined}
            className={tab === status && !number ? CHIP_CHOSEN : CHIP}
          >
            {label}
          </PageLink>
        ))}
      </nav>
      <form method="get" role="search" className="flex flex-wrap items-end gap-2">
        <label className="min-w-0 flex-1 basis-48 space-y-1"><span className="block text-sm font-semibold">{a.billsFind}</span><input name="number" inputMode="numeric" autoComplete="off" required maxLength={40} defaultValue={number} className={FIELD} /></label>
        <button type="submit" className={BUTTON}>{a.billsFindGo}</button>
      </form>
      {status === "draft" && bills.length ? <p><PageLink href={`/${lang}/admin/bills/send`} className={BUTTON}>{a.draftsLink}</PageLink></p> : null}
      {bills.length === 0 ? <EmptyState title={a.billsNone} /> : null}
      <ul id="bills" className="space-y-3">
        {bills.map((bill) => (
          <li key={bill.id}>
            <PageLink href={`/${lang}/admin/bills/${bill.id}`} className={`${CARD} group block space-y-1 p-4 hover:border-highland`}>
              <span className="block font-semibold wrap-anywhere group-hover:underline">{bill.shop_name}</span>
              <BillSummary bill={bill} lang={lang} t={t} />
              {bill.claim ? <span className="block border-t border-line pt-2 text-sm font-semibold wrap-anywhere">{a.billClaimTitle}: {saidWords(bill.claim, lang, t)}</span> : null}
            </PageLink>
          </li>
        ))}
      </ul>
      <More path={`/${lang}/admin/bills`} query={{ status, number }} list="bills" shown={bills.length} many={many} step={STEP} there={data.more ?? false} t={t} />
      <section className={`${CARD} space-y-2 p-4 text-sm`}>
        <h2 className={HEADING}>{a.paymentDetailsTitle}</h2>
        {data.payment_details ? <p className="whitespace-pre-line break-words font-semibold">{data.payment_details}</p> : <p>{a.paymentDetailsEmpty}</p>}
        {/* Only whoever may change a setting is led to it (D-191). */}
        {!data.payment_details && me.staff.capabilities.includes("manage_staff_and_settings") ? <p><PageLink href={`/${lang}/admin/settings#billing.markx_payment_details`} className={BUTTON}>{a.billNowhereLink}</PageLink></p> : null}
        <p className="text-slate">{fill(t.seller.overdueRule, { days: data.pause_after_days })}</p>
      </section>
    </div>
  );
}
