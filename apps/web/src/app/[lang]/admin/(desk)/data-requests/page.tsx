import Link from "next/link";
import { notFound } from "next/navigation";

import { AnswerDataRequest, CloseDataRequest } from "@/components/admin/ReceivedForms";
import { More } from "@/components/More";
import { serverApi } from "@/lib/api/server";
import { daysSince, formatDateTime } from "@/lib/format";
import { fill, isLocale } from "@/lib/i18n";
import { codeLabel } from "@/lib/labels";
import { getMessages } from "@/lib/messages";
import { askedMore } from "@/lib/more";

/** So many at first, and with each "more" (D-193). */
const STEP = 100;

// Who asks MarkX to see, correct or delete their data, and since when (C-28,
// D-134): staff answer in writing, then close the request.
export default async function DataRequestsPage({ params, searchParams }: PageProps<"/[lang]/admin/data-requests">) {
  const { lang } = await params;
  if (!isLocale(lang)) notFound();
  const t = await getMessages(lang);
  const a = t.admin;
  const query = await searchParams;
  const status = query.status === "closed" ? "closed" : "open";
  const many = askedMore(query.more, STEP);
  const { data, response } = await (await serverApi()).GET("/api/v1/admin/data-requests", { params: { query: { status, limit: many + 1 } } });
  if (response.status === 403) return <p role="alert" className="font-semibold text-clay">{a.notAllowed}</p>;
  if (!data) return <p role="alert" className="font-semibold text-clay">{t.apiErrors.unknown}</p>;
  const text = { admin: a, apiErrors: t.apiErrors };
  return (
    <div className="space-y-4">
      <h1 className="text-2xl font-extrabold">{a.dataRequestsTitle}</h1>
      <p className="max-w-3xl text-sm text-slate">{a.dataRequestsLead}</p>
      <nav aria-label={a.statusFilter} className="flex flex-wrap gap-2">
        {(["open", "closed"] as const).map((one) => (
          <Link key={one} href={`/${lang}/admin/data-requests${one === "open" ? "" : "?status=closed"}`} aria-current={one === status ? "page" : undefined} className={`min-h-12 rounded-full border px-4 py-3 font-semibold ${one === status ? "border-highland bg-highland text-white" : "border-line bg-white"}`}>
            {one === "open" ? a.dataOpen : a.dataClosed}
          </Link>
        ))}
      </nav>
      {data.length === 0 ? <p className="text-slate">{status === "open" ? a.dataRequestsNone : a.dataRequestsNoneClosed}</p> : null}
      <ul id="data-requests" className="space-y-4">
        {data.slice(0, many).map((request) => {
          const days = daysSince(request.created_at);
          return (
            <li key={request.id} className="space-y-3 rounded-card border border-line bg-white p-4">
              <div className="space-y-1">
                <h2 className="text-lg font-bold">{codeLabel(t, "dataRequestKind", request.kind)}</h2>
                <p className="text-sm text-slate">
                  {fill(a.dataSince, { date: formatDateTime(request.created_at, lang) })}
                  {status === "open" ? (days > 0 ? ` · ${fill(a.dataSinceDays, { days })}` : "") : ` · ${codeLabel(t, "dataRequestStatus", request.status)}`}
                </p>
                <p className="wrap-anywhere">
                  <span className="font-semibold">{request.name ?? a.dataNoName}</span>
                  {request.phone ? <> · {request.phone}</> : null}
                  {request.email ? <> · {request.email}{request.email_confirmed ? "" : ` (${a.dataEmailUnconfirmed})`}</> : null}
                </p>
                {request.note ? <p className="whitespace-pre-line wrap-anywhere">{request.note}</p> : null}
              </div>
              {(request.answers ?? []).map((answer, index) => (
                <div key={index} className="rounded-card border border-line bg-mint p-3 text-sm">
                  <p className="font-semibold">{fill(a.dataAnswered, { date: formatDateTime(answer.created_at, lang) })}</p>
                  <p className="whitespace-pre-line wrap-anywhere">{answer.body}</p>
                </div>
              ))}
              {request.status === "open" ? (
                <>
                  <AnswerDataRequest requestId={request.id} t={text} />
                  {request.answers?.length ? <CloseDataRequest requestId={request.id} t={text} /> : <p className="text-sm text-slate">{a.dataCloseAfter}</p>}
                </>
              ) : null}
            </li>
          );
        })}
      </ul>
      <More path={`/${lang}/admin/data-requests`} query={{ status: status === "closed" ? status : undefined }} list="data-requests" shown={Math.min(data.length, many)} many={many} step={STEP} there={data.length > many} t={t} />
    </div>
  );
}
