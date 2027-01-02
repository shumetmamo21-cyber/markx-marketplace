import { notFound } from "next/navigation";

import { AmountLine } from "@/components/AmountLine";
import { EmptyState } from "@/components/EmptyState";
import { Note } from "@/components/Note";
import { PageLink } from "@/components/PageLink";
import { Rows } from "@/components/Rows";
import { found } from "@/lib/api/found";
import { serverApi } from "@/lib/api/server";
import { formatMonth } from "@/lib/bills";
import { formatDate, formatDateTime, formatPrice } from "@/lib/format";
import { fill, isLocale, type Messages } from "@/lib/i18n";
import { getMessages } from "@/lib/messages";
import { getSignedIn } from "@/lib/session";
import { staffTitled } from "@/lib/title";
import { CARD, HEADING, LINK } from "@/lib/ui";

import { adminGroups } from "./menu";

export const generateMetadata = ({ params }: PageProps<"/[lang]/admin">) => staffTitled(params, (t) => t.staffMenu.today);

// The staff area's first page (D-148): what waits, list by list, the most urgent first, each
// one tap away. The API counts it where the daily message of D-146 is counted, and gives
// each role its own lists only. Below it, for the super administrator, the first goal.
export default async function TodayPage({ params }: PageProps<"/[lang]/admin">) {
  const { lang } = await params;
  if (!isLocale(lang)) notFound();
  const [t, me, answer] = await Promise.all([getMessages(lang), getSignedIn(), serverApi().then((api) => api.GET("/api/v1/admin/today", {}))]);
  const w = t.today;
  const { waiting, goal, earnings, refused, being_settled: settled, worker_quiet_since: quiet } = found(answer);
  const groups = refused ? ([[w.refused_others, refused.rules.filter((rule) => rule.of_strangers)], [w.refused_own, refused.rules.filter((rule) => !rule.of_strangers)]] as const) : [];
  const icons = new Map(adminGroups(lang, me?.staff?.capabilities ?? [], t).flatMap((group) => group.items.map((item) => [item.href, item.icon])));
  return (
    <div className="space-y-6">
      <h1 className="text-2xl font-extrabold">{t.staffMenu.today}</h1>
      {quiet ? <Note tone="problem" role="alert"><p className="font-semibold">{fill(w.quiet, { time: formatDateTime(quiet, lang) })}</p><PageLink href={`/${lang}/admin/ops`} className={LINK}>{t.admin.navOps}</PageLink></Note> : null}
      {waiting.length === 0 ? <EmptyState title={w.nothing} lead={w.nothingLead} /> : (
        <section aria-labelledby="waits" className="space-y-2">
          <h2 id="waits" className={HEADING}>{w.waits}</h2>
          <Rows
            places={waiting.map((list) => {
              const href = `/${lang}/admin/${list.path}`;
              return {
                href,
                icon: icons.get(href.split("?")[0]!) ?? "",
                title: w[`list_${list.key}` as keyof Messages["today"]] ?? list.key,
                mark: fill(w.count, { count: list.count }),
                note: [list.since ? fill(w.since, { date: formatDate(list.since, lang) }) : null, list.own ? fill(w.own, { count: list.own }) : null].filter(Boolean).join(" "),
              };
            })}
          />
        </section>
      )}
      {settled ? <p data-being-settled={settled}>{fill(w.settled, { count: settled })} <PageLink href={`/${lang}/admin/problems?show=between`} className={LINK}>{t.admin.navProblems}</PageLink></p> : null}
      {refused ? (
        <section aria-labelledby="refused" className="space-y-2" data-refused={refused.because_of_strangers}>
          <h2 id="refused" className={HEADING}>{w.refused}</h2>
          <div className={`${CARD} space-y-3 p-4`}>
            <p className="font-semibold">{refused.people ? fill(w.refused_people, { count: refused.people.toLocaleString("en"), others: refused.because_of_strangers.toLocaleString("en") }) : w.refused_none}</p>
            {groups.map(([title, rules]) => rules.length ? (
              <div key={title} className="space-y-1">
                <h3 className="text-sm font-bold">{title}</h3>
                {rules.map((rule) => <AmountLine key={rule.rule} label={lang === "am" ? rule.name_am : rule.name_en} amount={rule.people.toLocaleString("en")} />)}
              </div>
            ) : null)}
            <p className="text-sm text-slate">{w.refused_note}</p>
          </div>
        </section>
      ) : null}
      {earnings ? (
        <section aria-labelledby="earnings" className="space-y-2" data-earnings="">
          <h2 id="earnings" className={HEADING}>{w.earnings}</h2>
          <div className="grid gap-3 sm:grid-cols-2">
            {earnings.map((month) => (
              <div key={month.month} className={`${CARD} space-y-2 p-4`}>
                <h3 className="font-bold">{formatMonth(month.month, lang)}</h3>
                <AmountLine label={fill(w.earn_sales, { count: month.sales.toLocaleString("en") })} amount={formatPrice(month.sales_santim, lang)} />
                <AmountLine label={w.earn_fee} amount={formatPrice(month.fee_santim, lang)} sum="part" />
                <AmountLine label={w.earn_free} amount={formatPrice(month.free_santim, lang)} />
                <AmountLine label={w.earn_billed} amount={formatPrice(month.billed_santim, lang)} />
                <AmountLine label={w.earn_paid} amount={formatPrice(month.paid_santim, lang)} />
              </div>
            ))}
          </div>
          <p className="text-sm text-slate">{w.earn_note}</p>
        </section>
      ) : null}
      {goal ? (
        <section aria-labelledby="goal" className="space-y-2">
          <h2 id="goal" className={HEADING}>{w.goal}</h2>
          <dl className="grid gap-3 sm:grid-cols-3">
            {(["shops", "products", "orders"] as const).map((key) => (
              <div key={key} className={`${CARD} flex flex-col-reverse justify-end gap-1 p-4`}>
                <dt className="text-sm text-slate">{w[`goal_${key}`]}</dt>
                <dd className="price text-2xl font-extrabold">{fill(w.goalOf, { have: goal[key].have.toLocaleString("en"), of: goal[key].of.toLocaleString("en") })}</dd>
              </div>
            ))}
          </dl>
          <PageLink href={`/${lang}/admin/before-customers`} className={LINK}>{t.launch.open}</PageLink>
        </section>
      ) : null}
    </div>
  );
}
