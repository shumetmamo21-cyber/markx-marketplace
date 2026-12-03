import Link from "next/link";
import { notFound } from "next/navigation";

import { BillSummary } from "@/components/BillView";
import { serverApi } from "@/lib/api/server";
import { fill, isLocale } from "@/lib/i18n";
import { getMessages } from "@/lib/messages";
import { getMe } from "@/lib/session";

const STATUSES = ["draft", "sent", "paid"] as const;
type Status = (typeof STATUSES)[number];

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
  const { data } = await api.GET("/api/v1/admin/bills", { params: { query: status ? { status } : {} } });
  const bills = data?.bills ?? [];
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
          <Link
            key={label}
            href={`/${lang}/admin/bills${tab ? `?status=${tab}` : ""}`}
            aria-current={tab === status ? "page" : undefined}
            className={`flex min-h-12 items-center rounded-full border px-4 font-semibold ${tab === status ? "border-highland bg-highland text-white" : "border-line bg-white"}`}
          >
            {label}
          </Link>
        ))}
      </nav>
      {bills.length === 0 ? <p className="text-slate">{a.billsNone}</p> : null}
      <ul className="space-y-3">
        {bills.map((bill) => (
          <li key={bill.id}>
            <Link href={`/${lang}/admin/bills/${bill.id}`} className="block space-y-1 rounded-card border border-line bg-white p-4 hover:border-highland">
              <span className="block font-semibold">{bill.shop_name}</span>
              <BillSummary bill={bill} lang={lang} t={t} />
            </Link>
          </li>
        ))}
      </ul>
      <section className="space-y-2 rounded-card border border-line bg-white p-4 text-sm">
        <h2 className="font-bold">{a.paymentDetailsTitle}</h2>
        {data?.payment_details ? <p className="whitespace-pre-line break-words font-semibold">{data.payment_details}</p> : <p>{a.paymentDetailsEmpty}</p>}
        {data ? <p className="text-slate">{fill(t.seller.overdueRule, { days: data.pause_after_days })}</p> : null}
      </section>
    </div>
  );
}
