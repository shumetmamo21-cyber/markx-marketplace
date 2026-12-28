import { notFound } from "next/navigation";

import { EmptyState } from "@/components/EmptyState";
import { PageLink } from "@/components/PageLink";
import { allowed } from "@/lib/api/found";
import { serverApi } from "@/lib/api/server";
import { formatDateTime, isPast } from "@/lib/format";
import { fill, isLocale } from "@/lib/i18n";
import { getMessages } from "@/lib/messages";
import { staffTitled } from "@/lib/title";
import { BUTTON, BUTTON_QUIET, CARD } from "@/lib/ui";

export const generateMetadata = ({ params }: PageProps<"/[lang]/admin/problems">) => staffTitled(params, (t) => t.admin.navProblems);

// Problem cases waiting for a decision, the most urgent first (AD-09).
export default async function ProblemsPage({ params, searchParams }: PageProps<"/[lang]/admin/problems">) {
  const { lang } = await params;
  if (!isLocale(lang)) notFound();
  const t = await getMessages(lang);
  // Those that shop and buyer settle themselves (D-176): to read, not to do.
  const between = (await searchParams).show === "between";
  const api = await serverApi();
  const rows = allowed(await api.GET("/api/v1/admin/orders/problems", { params: { query: { limit: 100, between_them: between } } }));
  if (!rows) return <p role="alert" className="font-semibold text-clay">{t.admin.notAllowed}</p>;
  return (
    <div className="space-y-4">
      <h1 className="text-2xl font-extrabold">{t.admin.problemsTitle}</h1>
      <nav aria-label={t.admin.navProblems} className="flex flex-wrap gap-2">
        {([["", t.admin.problemsForStaff], ["?show=between", t.admin.problemsBetween]] as const).map(([query, words]) => (
          <PageLink key={query} href={`/${lang}/admin/problems${query}`} aria-current={between === Boolean(query) ? "page" : undefined} className={between === Boolean(query) ? BUTTON : BUTTON_QUIET}>{words}</PageLink>
        ))}
      </nav>
      {between ? <p className="text-slate">{t.admin.problemsBetweenLead}</p> : null}
      {rows.length === 0 ? <EmptyState title={between ? t.admin.noProblemsBetween : t.admin.noProblems} /> : null}
      <ul className="space-y-3">
        {rows.map((item) => {
          const late = isPast(item.decision_due_at);
          return (
            <li key={item.seller_order_id} className={`${CARD} flex flex-wrap items-center justify-between gap-3 p-4`}>
              <div className="min-w-0 flex-1 basis-48 space-y-1">
                <p className="font-bold wrap-anywhere">{fill(t.orders.code, { code: item.order_code })} · {item.store_slug}</p>
                {item.looked_at ? <p className="text-sm font-semibold text-pine">{fill(t.admin.reportLooked, { date: formatDateTime(item.looked_at, lang) })}</p> : null}
                <p>{t.problemType[item.problem_type as keyof typeof t.problemType] ?? item.problem_type}</p>
                {item.staff_why && item.staff_why !== "kind" ? <p className="text-sm">{t.settle[`why_${item.staff_why}` as "why_no_answer"]}</p> : null}
                {between ? <p className="text-sm">{fill(t.admin[`problemStage_${item.stage}` as "problemStage_shop"], { date: item.act_by ? formatDateTime(item.act_by, lang) : "" })}</p> : (
                  <p className={late ? "text-sm font-semibold text-clay" : "text-sm text-slate"}>
                    {fill(late ? t.admin.overdue : t.admin.due, { time: formatDateTime(item.decision_due_at, lang) })}
                  </p>
                )}
              </div>
              <PageLink href={`/${lang}/admin/orders?code=${item.order_code}`} className={BUTTON}>{t.admin.open}<span className="sr-only"> {item.order_code}</span></PageLink>
            </li>
          );
        })}
      </ul>
    </div>
  );
}
