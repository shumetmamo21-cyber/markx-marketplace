import { notFound } from "next/navigation";

import { EmptyState } from "@/components/EmptyState";
import { Icon } from "@/components/Icon";
import { More } from "@/components/More";
import { PageLink } from "@/components/PageLink";
import { allowed } from "@/lib/api/found";
import { serverApi } from "@/lib/api/server";
import type { components } from "@/lib/api/schema";
import { formatDateTime, formatDay, formatPrice, isPast } from "@/lib/format";
import { fill, isLocale, type Locale, type Messages } from "@/lib/i18n";
import { BACK } from "@/lib/icons";
import { getMessages } from "@/lib/messages";
import { askedMore } from "@/lib/more";
import { staffTitled } from "@/lib/title";
import { BUTTON, BUTTON_QUIET, CARD, LINK } from "@/lib/ui";

export const generateMetadata = ({ params }: PageProps<"/[lang]/admin/problems">) => staffTitled(params, (t) => t.admin.navProblems);

/** So many of each kind at first, and with each "more" (D-193). */
const STEP = 100;

/** Those that wait for a decision come from three lists, each with its own end: one that has more than was
 * asked for goes on. */
function goesOn(rows: components["schemas"]["OpenProblemOut"][], many: number): boolean {
  const own = (kind: string) => ["paid_not_released", "received_after_all"].includes(kind) ? kind : "case";
  const count = new Map<string, number>();
  for (const { problem_type } of rows) count.set(own(problem_type), (count.get(own(problem_type)) ?? 0) + 1);
  return [...count.values()].some((so_many) => so_many > many);
}

const UUID = /^[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}$/i;

function ProblemsOfShop({ rows, of, many, lang, t }: { rows: components["schemas"]["OpenProblemOut"][]; of: string; many: number; lang: Locale; t: Messages }) {
  const a = t.admin;
  const shop = rows[0]?.store_name;
  return (
    <div className="space-y-4" data-problems-of-shop="">
      <p><PageLink href={`/${lang}/admin/problems`} className={LINK}><Icon d={BACK} className="h-4 w-4" />{a.navProblems}</PageLink></p>
      <h1 className="text-2xl font-extrabold wrap-anywhere">{shop ? fill(a.problemsOfShop, { shop }) : a.problemsOfOneShop}</h1>
      {rows.length === 0 ? <EmptyState title={a.noProblemsOfShop} /> : <p className="text-slate">{a.problemsOfShopLead}</p>}
      <ul id="problems" className="space-y-3">
        {rows.slice(0, many).map((item) => (
          <li key={item.seller_order_id} className={`${CARD} flex flex-wrap items-center justify-between gap-3 p-4`}>
            <div className="min-w-0 flex-1 basis-48 space-y-1">
              <p className="font-bold wrap-anywhere">{fill(t.orders.code, { code: item.order_code })}</p>
              <p>{t.problemType[item.problem_type as keyof typeof t.problemType] ?? item.problem_type}</p>
              <p className="text-sm">
                {item.decision && item.ended_at
                  ? fill(a[`problemEnded_${item.decision}`], { date: formatDay(item.ended_at, lang), amount: formatPrice(item.given_back_santim ?? 0, lang) })
                  : fill(a[`problemStage_${item.stage}` as "problemStage_shop"], { date: item.act_by ? formatDateTime(item.act_by, lang) : "" })}
              </p>
            </div>
            <PageLink href={`/${lang}/admin/orders?code=${item.order_code}`} className={BUTTON}>{a.open}<span className="sr-only"> {item.order_code}</span></PageLink>
          </li>
        ))}
      </ul>
      <More path={`/${lang}/admin/problems`} query={{ shop: of }} list="problems" shown={Math.min(rows.length, many)} many={many} step={STEP} there={rows.length > many} t={t} />
    </div>
  );
}

// Problem cases waiting for a decision, the most urgent first (AD-09).
export default async function ProblemsPage({ params, searchParams }: PageProps<"/[lang]/admin/problems">) {
  const { lang } = await params;
  if (!isLocale(lang)) notFound();
  const t = await getMessages(lang);
  // Those that shop and buyer settle themselves (D-176): to read, not to do.
  const { show, shop, more } = await searchParams;
  const many = askedMore(more, STEP);
  const between = show === "between";
  // All of one shop, those that have ended too (D-189): from "Shops to call" and the shop's own page.
  const ofShop = typeof shop === "string" && UUID.test(shop) ? shop : null;
  const api = await serverApi();
  const rows = allowed(await api.GET("/api/v1/admin/orders/problems", { params: { query: ofShop ? { limit: many + 1, seller_id: ofShop } : { limit: many + 1, between_them: between } } }));
  if (!rows) return <p role="alert" className="font-semibold text-clay">{t.admin.notAllowed}</p>;
  if (ofShop) return <ProblemsOfShop rows={rows} of={ofShop} many={many} lang={lang} t={t} />;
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
      <ul id="problems" className="space-y-3">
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
      <More path={`/${lang}/admin/problems`} query={{ show: between ? "between" : undefined }} list="problems" shown={rows.length} many={many} step={STEP} there={goesOn(rows, many)} t={t} />
    </div>
  );
}
