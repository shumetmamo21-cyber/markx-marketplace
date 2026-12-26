import { notFound } from "next/navigation";

import { PageLink } from "@/components/PageLink";
import { MeaningButtons, MeaningForm } from "@/components/admin/SearchWords";
import { AddSynonymForm, RemoveSynonymButton } from "@/components/admin/StaffActions";
import { found } from "@/lib/api/found";
import { serverApi } from "@/lib/api/server";
import { flattenCategories } from "@/lib/categories";
import { formatDateTime } from "@/lib/format";
import { fill, isLocale } from "@/lib/i18n";
import { getMessages } from "@/lib/messages";
import { BADGE, BUTTON_QUIET, CARD, CHIP, CHIP_CHOSEN, FIELD } from "@/lib/ui";
import { firstSigns } from "@/lib/words-lang";

/** How far back the list of searches looks. */
const DAYS = 7;
const ON_A_PAGE = 25;

// What buyers searched for and did not find, and the synonym tool (AD-07).
export default async function SearchToolsPage({ params, searchParams }: PageProps<"/[lang]/admin/search">) {
  const { lang } = await params;
  if (!isLocale(lang)) notFound();
  const asked = await searchParams;
  const q = typeof asked.q === "string" ? firstSigns(asked.q, 100) : "";
  const only = asked.only === "staff" || asked.only === "off" ? asked.only : "all";
  const page = Math.max(1, Math.min(200, Math.floor(Number(asked.page)) || 1));
  const t = await getMessages(lang);
  const api = await serverApi();
  const [zero, synonyms, listed, tree] = await Promise.all([
    api.GET("/api/v1/admin/search/zero-results", { params: { query: { days: DAYS } } }),
    api.GET("/api/v1/admin/search/synonyms", {}),
    api.GET("/api/v1/admin/search/words", { params: { query: { q, only, limit: ON_A_PAGE, offset: (page - 1) * ON_A_PAGE } } }),
    api.GET("/api/v1/catalog/categories", { params: { query: { lang } } }),
  ]);
  const a = t.admin;
  const text = { admin: a, apiErrors: t.apiErrors };
  if (zero.response.status === 403) return <p role="alert" className="font-semibold text-clay">{t.admin.notAllowed}</p>;
  const words = found(listed);
  const categories = flattenCategories(tree.data ?? []).map((one) => ({ slug: one.slug, label: one.label }));
  const here = (more: { only?: string; page?: number }) => {
    const query = new URLSearchParams({ ...(q ? { q } : {}), ...((more.only ?? only) === "all" ? {} : { only: more.only ?? only }), ...(more.page && more.page > 1 ? { page: String(more.page) } : {}) });
    return `/${lang}/admin/search${query.size ? `?${query}` : ""}#words`;
  };
  return (
    <div className="space-y-6">
      <h1 className="text-2xl font-extrabold">{a.searchTitle}</h1>
      <section className="space-y-2">
        <h2 className="text-lg font-bold">{fill(a.zeroTitle, { days: DAYS })}</h2>
        {(found(zero)).length === 0 ? <p className="text-slate">{a.noZero}</p> : null}
        <ul className="divide-y divide-line rounded-card border border-line bg-white">
          {(found(zero)).map((row) => (
            <li key={row.normalized} className="flex flex-wrap justify-between gap-2 p-3">
              <span className="min-w-0 font-semibold wrap-anywhere">{row.example}</span>
              <span className="text-sm text-slate">{fill(a.searches, { count: row.searches })} · {formatDateTime(row.last_searched_at, lang)}</span>
            </li>
          ))}
        </ul>
      </section>
      <section id="words" aria-labelledby="words-title" className="space-y-3">
        <h2 id="words-title" className="text-lg font-bold">{a.wordsTitle}</h2>
        <p className="max-w-prose text-slate">{fill(a.wordsLead, { goods: words.goods })}</p>
        <form method="get" action={`/${lang}/admin/search#words`} role="search" className="flex flex-wrap items-end gap-2">
          <label className="min-w-0 flex-1 basis-48 space-y-1"><span className="block text-sm font-semibold">{a.wordsFind}</span><input name="q" type="search" defaultValue={q} maxLength={100} className={FIELD} /></label>
          {only === "all" ? null : <input type="hidden" name="only" value={only} />}
          <button type="submit" className={BUTTON_QUIET}>{a.wordsFind}</button>
        </form>
        <nav aria-label={a.wordsTitle} className="flex flex-wrap gap-2">
          {([["all", a.wordsAll], ["staff", a.wordsStaff], ["off", a.wordsOff]] as const).map(([one, label]) => (
            <PageLink key={one} href={here({ only: one })} aria-current={one === only ? "page" : undefined} className={one === only ? CHIP_CHOSEN : CHIP}>{label}</PageLink>
          ))}
        </nav>
        <p aria-live="polite" className="text-sm text-slate">{words.total ? fill(a.wordsCount, { count: words.total }) : a.wordsNone}</p>
        <ul className="divide-y divide-line rounded-card border border-line bg-white">
          {words.words.map((one) => (
            // Drawn anew when it was changed: the form then holds what MarkX has now.
            <li key={`${one.code}${JSON.stringify(one)}`} className="p-3">
              <details>
                <summary className="min-h-12 cursor-pointer space-y-1">
                  <span className="font-bold wrap-anywhere">{one.english[0] ?? one.latin[0] ?? one.code}</span>
                  {one.amharic[0] ? <span lang="am" className="ml-2 font-bold wrap-anywhere">{one.amharic[0]}</span> : null}
                  {one.by_staff ? <span className={`ml-2 ${BADGE}`}>{one.from_markx ? a.wordsByStaff : a.wordsNew}</span> : null}
                  {one.is_active ? null : <span className="ml-2 font-semibold text-clay">{a.wordsIsOff}</span>}
                  <span className="block text-sm text-slate wrap-anywhere">{[...one.english.slice(1), ...one.amharic.slice(1), ...one.latin].slice(0, 12).join(" · ")}</span>
                </summary>
                <div className="space-y-3 pt-3">
                  <MeaningForm meaning={one} categories={categories} what={t.labels.wordWhat} t={text} />
                  <MeaningButtons meaning={one} t={text} />
                </div>
              </details>
            </li>
          ))}
        </ul>
        {page * ON_A_PAGE < words.total || page > 1 ? (
          <p className="flex flex-wrap gap-3">
            {page > 1 ? <PageLink href={here({ page: page - 1 })} className={BUTTON_QUIET}>{t.search.previous}</PageLink> : null}
            {page * ON_A_PAGE < words.total ? <PageLink href={here({ page: page + 1 })} className={BUTTON_QUIET}>{a.wordsMore}</PageLink> : null}
          </p>
        ) : null}
        <details className={`p-4 ${CARD}`}>
          <summary className="min-h-12 cursor-pointer font-bold">{a.wordsAdd}</summary>
          <MeaningForm categories={categories} what={t.labels.wordWhat} t={text} />
        </details>
      </section>
      <section className="space-y-3">
        <h2 className="text-lg font-bold">{a.synonymsTitle}</h2>
        <p className="text-slate">{a.synonymsLead}</p>
        <AddSynonymForm t={text} />
        {(found(synonyms)).length === 0 ? <p className="text-slate">{a.noSynonyms}</p> : null}
        <ul className="divide-y divide-line rounded-card border border-line bg-white">
          {(found(synonyms)).map((row) => (
            <li key={row.id} className="flex flex-wrap items-center justify-between gap-2 px-3">
              <span className="min-w-0 wrap-anywhere">{row.term} → {row.expansion}</span>
              <RemoveSynonymButton id={row.id} t={text} />
            </li>
          ))}
        </ul>
      </section>
    </div>
  );
}
