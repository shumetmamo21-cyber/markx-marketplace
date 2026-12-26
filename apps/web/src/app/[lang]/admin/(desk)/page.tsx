import { notFound } from "next/navigation";

import { EmptyState } from "@/components/EmptyState";
import { PageLink } from "@/components/PageLink";
import { Rows } from "@/components/Rows";
import { found } from "@/lib/api/found";
import { serverApi } from "@/lib/api/server";
import { formatDate } from "@/lib/format";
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
  const { waiting, goal } = found(answer);
  const icons = new Map(adminGroups(lang, me?.staff?.capabilities ?? [], t).flatMap((group) => group.items.map((item) => [item.href, item.icon])));
  return (
    <div className="space-y-6">
      <h1 className="text-2xl font-extrabold">{t.staffMenu.today}</h1>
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
