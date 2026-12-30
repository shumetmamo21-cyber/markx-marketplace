import { notFound } from "next/navigation";

import { More } from "@/components/More";
import { serverApi } from "@/lib/api/server";
import { formatDateTime } from "@/lib/format";
import { fill, isLocale } from "@/lib/i18n";
import { codeLabel } from "@/lib/labels";
import { getMessages } from "@/lib/messages";
import { askedMore } from "@/lib/more";

// Operations (D-064): the marketplace's own checks. Open alerts, the
// scheduled jobs and the outbox, as the API reports them; nothing here acts.
/** So many at first, and with each "more" (D-193). */
const STEP = 20;

export default async function OpsPage({ params, searchParams }: PageProps<"/[lang]/admin/ops">) {
  const { lang } = await params;
  if (!isLocale(lang)) notFound();
  const t = await getMessages(lang);
  const many = askedMore((await searchParams).more, STEP);
  const api = await serverApi();
  const [status, recent] = await Promise.all([
    api.GET("/api/v1/admin/ops/status", {}),
    api.GET("/api/v1/admin/ops/alerts", { params: { query: { limit: many + 1 } } }),
  ]);
  const a = t.admin;
  if (status.response.status === 403) return <p role="alert" className="font-semibold text-clay">{a.notAllowed}</p>;
  if (!status.data) return <p role="alert" className="font-semibold text-clay">{t.apiErrors.unknown}</p>;
  const { open_alerts: open, jobs, outbox, notices, news_by_email: news } = status.data;
  const lately = recent.data ?? [];
  const resolved = lately.slice(0, many).filter((alert) => alert.resolved_at);
  const when = (iso: string) => formatDateTime(iso, lang);
  return (
    <div className="space-y-6">
      <h1 className="text-2xl font-extrabold">{a.opsTitle}</h1>
      {/* D-111: what this server runs without on purpose (the bot check
          switched off, PROVISIONAL P-111-1), above everything else. */}
      {notices.length > 0 ? (
        <section aria-labelledby="server-notices" className="space-y-2">
          <h2 id="server-notices" className="text-lg font-bold">{a.noticesTitle}</h2>
          {notices.map((code) => (
            <p key={code} role="alert" className="rounded-card border-2 border-clay bg-white p-4 font-bold text-clay">
              {codeLabel(t, "serverNotice", code)}
            </p>
          ))}
        </section>
      ) : null}
      <section className="space-y-2">
        <h2 className="text-lg font-bold">{a.openAlerts}</h2>
        {open.length === 0 ? <p className="text-slate">{a.noAlerts}</p> : null}
        <ul className="space-y-2">
          {open.map((alert) => (
            <li key={alert.id} className="space-y-1 rounded-card border border-clay bg-white p-4">
              <p className="font-bold">{codeLabel(t, "alertSeverity", alert.severity)} · {alert.summary}</p>
              <p className="text-sm text-slate">{alert.source} · {fill(a.alertSeen, { first: when(alert.first_seen_at), last: when(alert.last_seen_at), count: alert.occurrences })}</p>
            </li>
          ))}
        </ul>
      </section>
      {/* News of orders by email (D-166): whoever has no Telegram may have missed one. */}
      {news ? (
        <section aria-labelledby="news-by-email" className="space-y-1 rounded-card border border-line bg-white p-4">
          <h2 id="news-by-email" className="text-lg font-bold">{a.newsMailTitle}</h2>
          <p className="text-sm text-slate">{a.newsMailLead}</p>
          <p>{fill(a.newsMailSent, { sent: news.sent, limit: news.limit })}</p>
          {news.no_room ? <p className="font-bold text-clay">{fill(a.newsMailNoRoom, { count: news.no_room })}</p> : <p>{a.newsMailNoRoomNone}</p>}
          {news.not_taken ? <p>{fill(a.newsMailNotTaken, { count: news.not_taken })}</p> : null}
          {news.new_orders ? <p className="font-bold text-clay">{fill(a.newsMailCall, { count: news.new_orders })}</p> : null}
        </section>
      ) : null}
      <section className="space-y-2">
        <h2 className="text-lg font-bold">{a.jobsTitle}</h2>
        <ul className="divide-y divide-line rounded-card border border-line bg-white">
          {jobs.map((job) => (
            <li key={job.name} className="space-y-1 p-3 text-sm">
              <p className="font-semibold">{job.name}</p>
              <p className="text-slate">
                {fill(a.jobNext, { time: when(job.next_run_at) })} · {job.last_succeeded_at ? fill(a.jobLastOk, { time: when(job.last_succeeded_at) }) : a.jobNever}
              </p>
              {job.consecutive_failures > 0 ? <p className="font-semibold text-clay">{fill(a.jobFailures, { count: job.consecutive_failures })}{job.last_error ? ` · ${fill(a.jobError, { error: job.last_error })}` : ""}</p> : null}
            </li>
          ))}
        </ul>
      </section>
      <section className="space-y-2">
        <h2 className="text-lg font-bold">{a.outboxTitle}</h2>
        {outbox.length === 0 ? <p className="text-slate">{a.noOutbox}</p> : null}
        <ul className="divide-y divide-line rounded-card border border-line bg-white">
          {outbox.map((row) => (
            <li key={`${row.topic}-${row.status}`} className="flex justify-between gap-2 p-3 text-sm"><span className="min-w-0 wrap-anywhere">{row.topic} · {codeLabel(t, "outboxStatus", row.status)}</span><span className="font-semibold">{row.count}</span></li>
          ))}
        </ul>
      </section>
      {resolved.length > 0 || lately.length > many ? (
        <section className="space-y-2">
          <h2 className="text-lg font-bold">{a.recentAlerts}</h2>
          <ul id="alerts" className="divide-y divide-line rounded-card border border-line bg-white">
            {resolved.map((alert) => (
              <li key={alert.id} className="p-3 text-sm">{codeLabel(t, "alertSeverity", alert.severity)} · {alert.summary} · {fill(a.resolvedAt, { time: when(alert.resolved_at ?? alert.last_seen_at) })}</li>
            ))}
          </ul>
          <More path={`/${lang}/admin/ops`} list="alerts" shown={resolved.length} many={many} step={STEP} there={lately.length > many} t={t} />
        </section>
      ) : null}
    </div>
  );
}
