import { notFound } from "next/navigation";

import { CorrectionCard } from "@/components/admin/CorrectionCard";
import { PageLink } from "@/components/PageLink";
import { Tabs } from "@/components/Tabs";
import { found } from "@/lib/api/found";
import { serverApi } from "@/lib/api/server";
import { isLocale } from "@/lib/i18n";
import { getMessages } from "@/lib/messages";
import { chapterIn, readingWords } from "@/lib/reading";
import { staffTitled } from "@/lib/title";
import { BUTTON_QUIET, LINK } from "@/lib/ui";

export const generateMetadata = ({ params }: PageProps<"/[lang]/admin/amharic/corrections">) => staffTitled(params, (t) => t.reading.corrections);

const STATES = ["waiting", "taken", "left"] as const;
const AT_ONCE = 40;

// What readers would write better (D-157): the super administrator takes it or leaves it.
// Nothing on MarkX changes by it; the taken ones come with a later version.
export default async function CorrectionsPage({ params, searchParams }: PageProps<"/[lang]/admin/amharic/corrections">) {
  const { lang } = await params;
  if (!isLocale(lang)) notFound();
  const asked = await searchParams;
  const state = STATES.find((one) => one === asked.state) ?? "waiting";
  const page = chapterIn(asked.page) ?? 1;
  const t = await getMessages(lang);
  const r = t.reading;
  const { data, response } = await (await serverApi()).GET("/api/v1/admin/amharic/corrections", { params: { query: { state } } });
  if (response.status === 403) return <p role="alert" className="font-semibold text-clay">{t.admin.notAllowed}</p>;
  const { items, waiting } = found({ data, response });
  const home = `/${lang}/admin/amharic`;
  const shown = items.slice((page - 1) * AT_ONCE, page * AT_ONCE);
  // Those that were decided are gone from the list that waits: it is read again from its top.
  const next = state === "waiting" ? 1 : page + 1;
  const at = (number: number) => `${home}/corrections?state=${state}${number > 1 ? `&page=${number}` : ""}`;
  return (
    <div className="max-w-3xl space-y-4">
      <PageLink href={home} className={LINK}>{r.title}</PageLink>
      <h1 className="text-2xl font-extrabold">{r.corrections}</h1>
      <p className="text-slate">{r.correctionsLead}</p>
      <Tabs label={r.corrections} tabs={STATES.map((one) => ({ href: `${home}/corrections?state=${one}`, text: r[one], here: one === state, count: one === "waiting" ? waiting : undefined }))} />
      {shown.length ? (
        <ul key={`${state}-${page}`} className="space-y-4">{shown.map((one) => <CorrectionCard key={one.id} correction={one} lang={lang} t={readingWords(t)} />)}</ul>
      ) : <p>{r.correctionsNone}</p>}
      <div className="flex flex-wrap gap-2">
        {page > 1 ? <PageLink href={at(page - 1)} className={BUTTON_QUIET}>{t.search.previous}</PageLink> : null}
        {items.length > page * AT_ONCE ? <PageLink href={at(next)} className={BUTTON_QUIET}>{t.search.next}</PageLink> : null}
      </div>
    </div>
  );
}
