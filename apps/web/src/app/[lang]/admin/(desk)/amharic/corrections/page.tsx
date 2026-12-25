import { notFound } from "next/navigation";

import { Corrections } from "@/components/admin/CorrectionCard";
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
  const from = chapterIn(asked.from) ?? 0;
  const t = await getMessages(lang);
  const r = t.reading;
  const { data, response } = await (await serverApi()).GET("/api/v1/admin/amharic/corrections", { params: { query: { state } } });
  if (response.status === 403) return <p role="alert" className="font-semibold text-clay">{t.admin.notAllowed}</p>;
  const { items, waiting } = found({ data, response });
  const home = `/${lang}/admin/amharic`;
  const here = `${home}/corrections?state=${state}`;
  const shown = items.slice(from, from + AT_ONCE);
  return (
    <div className="max-w-3xl space-y-4">
      <PageLink href={home} className={LINK}>{r.title}</PageLink>
      <h1 className="text-2xl font-extrabold">{r.corrections}</h1>
      <p className="text-slate">{r.correctionsLead}</p>
      <Tabs label={r.corrections} tabs={STATES.map((one) => ({ href: `${home}/corrections?state=${one}`, text: r[one], here: one === state, count: one === "waiting" ? waiting : undefined }))} />
      {shown.length ? (
        <Corrections key={`${state}-${shown[0]!.id}`} some={shown} from={from} more={items.length > from + AT_ONCE} next={{ href: here, label: t.search.next }} waits={state === "waiting"} lang={lang} t={readingWords(t)} />
      ) : <p>{r.correctionsNone}</p>}
      {from ? <PageLink href={here} className={BUTTON_QUIET}>{t.search.previous}</PageLink> : null}
    </div>
  );
}
