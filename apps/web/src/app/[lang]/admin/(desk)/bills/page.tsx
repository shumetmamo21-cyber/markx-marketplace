import { notFound } from "next/navigation";

import { BillSummary } from "@/components/BillView";
import { EmptyState } from "@/components/EmptyState";
import { PageLink } from "@/components/PageLink";
import { found } from "@/lib/api/found";
import { serverApi } from "@/lib/api/server";
import { fill, isLocale } from "@/lib/i18n";
import { getMessages } from "@/lib/messages";
import { getMe } from "@/lib/session";
import { staffTitled } from "@/lib/title";
import { CARD, CHIP, CHIP_CHOSEN, HEADING } from "@/lib/ui";

const STATUSES = ["draft", "sent", "paid"] as const;
type Status = (typeof STATUSES)[number];

export const generateMetadata = ({ params }: PageProps<"/[lang]/admin/bills">) => staffTitled(params, (t) => t.admin.navBills);

// The shops' monthly bills (D-116): each month MarkX prepares one draft per
// shop from its completed sales; staff check it, send it and record the
// payment ("approve money", C.4). The API checks the capability again.
export default async function BillsPage({ params, searchParams }: PageProps<"/[lang]/admin/bills">) {
  const { lang } = await params;
  if (!isLocale(lang)) notFound();
  const t = await getMessages(lang);
  const a = t.admin;
  const me = await getMe();
  if (!me?.staff?.capabilities.includes("approve_money")) return <p role="alert" className="font-semibold text-clay">{a.notAllowed}</p>;
  const raw = (await searchParams).status;
  const status = STATUSES.find((s) => s === raw) as Status | undefined;
  const api = await serverApi();
  const data = found(await api.GET("/api/v1/admin/bills", { params: { query: status ? { status } : {} } }));
  const { bills } = data;
  const tabs: [Status | undefined, string][] = [
    [undefined, a.billsAll],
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
            aria-current={tab === status ? "page" : undefined}
            className={tab === status ? CHIP_CHOSEN : CHIP}
          >
            {label}
          </PageLink>
        ))}
      </nav>
      {bills.length === 0 ? <EmptyState title={a.billsNone} /> : null}
      <ul className="space-y-3">
        {bills.map((bill) => (
          <li key={bill.id}>
            <PageLink href={`/${lang}/admin/bills/${bill.id}`} className={`${CARD} group block space-y-1 p-4 hover:border-highland`}>
              <span className="block font-semibold wrap-anywhere group-hover:underline">{bill.shop_name}</span>
              <BillSummary bill={bill} lang={lang} t={t} />
            </PageLink>
          </li>
        ))}
      </ul>
      <section className={`${CARD} space-y-2 p-4 text-sm`}>
        <h2 className={HEADING}>{a.paymentDetailsTitle}</h2>
        {data.payment_details ? <p className="whitespace-pre-line break-words font-semibold">{data.payment_details}</p> : <p>{a.paymentDetailsEmpty}</p>}
        <p className="text-slate">{fill(t.seller.overdueRule, { days: data.pause_after_days })}</p>
      </section>
    </div>
  );
}
