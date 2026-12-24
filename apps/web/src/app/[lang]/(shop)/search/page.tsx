import type { Metadata } from "next";
import { notFound, redirect } from "next/navigation";

import { EmptyState } from "@/components/EmptyState";
import { PageLink } from "@/components/PageLink";
import { ProductList } from "@/components/ProductList";
import { ProductRequestForm } from "@/components/ProductRequestForm";
import { ProductResults } from "@/components/ProductResults";
import { errorCode } from "@/lib/api/code";
import { found } from "@/lib/api/found";
import { serverApi } from "@/lib/api/server";
import { address, chosen, one, pageCount, readFilters, searchQuery, withoutGone } from "@/lib/browse";
import { formatCount } from "@/lib/format";
import { fill, isLocale } from "@/lib/i18n";
import { publicPage } from "@/lib/link-card";
import { isLite } from "@/lib/lite-server";
import { getMessages } from "@/lib/messages";
import { BUTTON_QUIET, CARD, HEADING, RESULTS_GRID } from "@/lib/ui";
import { zonesWithAreas } from "@/lib/zones";

export async function generateMetadata({ params, searchParams }: PageProps<"/[lang]/search">): Promise<Metadata> {
  const { lang } = await params;
  const q = one((await searchParams).q);
  if (!isLocale(lang)) return {};
  const t = await getMessages(lang);
  // What somebody looks for is in the address already; the card says only that it is a search.
  return { ...publicPage({ lang, t, path: "/search", title: t.search.label }), title: q || t.search.label, robots: { index: false } };
}

export default async function SearchPage({ params, searchParams }: PageProps<"/[lang]/search">) {
  const { lang } = await params;
  if (!isLocale(lang)) notFound();
  const filters = readFilters(await searchParams);
  const [t, lite, api] = await Promise.all([getMessages(lang), isLite(), serverApi()]);
  const [answer, categories, zones] = await Promise.all([
    api.GET("/api/v1/search", { params: { query: searchQuery(filters, lang) } }),
    api.GET("/api/v1/catalog/categories", { params: { query: { lang } } }),
    api.GET("/api/v1/delivery/zones", {}),
  ]);
  const { q } = filters;
  const s = t.search;
  const path = `/${lang}/search`;
  const gone = withoutGone(filters, errorCode(answer.error));
  if (gone) redirect(address(path, filters, gone));
  const result = found(answer);
  const last = pageCount(result.total);
  if (filters.page > last) redirect(address(path, filters, { page: last }));
  const words = q ? { query: q } : null;
  const count = formatCount(result.total);
  const heading = words
    ? result.total === 1 ? fill(s.resultOne, words) : fill(s.results, { count, ...words })
    : result.total === 1 ? s.foundOne : fill(s.found, { count });
  const filtered = chosen(filters).some(({ key }) => key !== "sort");

  return (
    <div className="space-y-4">
      <h1 className="text-xl font-extrabold wrap-anywhere" aria-live="polite">{heading}</h1>
      <ProductResults
        path={path}
        filters={filters}
        result={result}
        categories={categories.data ?? []}
        zones={zonesWithAreas(zones.data ?? [])}
        lang={lang}
        t={t}
        lite={lite}
        empty={
          <div className="space-y-6">
            <EmptyState title={q ? fill(s.noResults, { query: q }) : filtered ? s.noneTitle : t.home.nothingYet} lead={filtered ? s.noneFiltered : q ? s.tryAgain : t.home.nothingYetLead}>
              {filtered ? <PageLink href={address(path, readFilters({ q }))} className={BUTTON_QUIET}>{s.clear}</PageLink> : null}
              <PageLink href={`/${lang}/categories`} className={BUTTON_QUIET}>{t.home.allCategories}</PageLink>
            </EmptyState>
            {result.did_you_mean.length ? (
              <section aria-labelledby="dym" className="space-y-3">
                <h2 id="dym" className={HEADING}>{s.didYouMean}</h2>
                <ProductList cards={result.did_you_mean} facts={result.on_cards ?? []} lang={lang} t={t} lite={lite} columns={RESULTS_GRID} />
              </section>
            ) : null}
            {q ? (
              <section aria-labelledby="request" className={`mx-auto max-w-lg space-y-3 p-4 ${CARD}`}>
                <h2 id="request" className={HEADING}>{s.requestTitle}</h2>
                <p className="text-slate">{s.requestBody}</p>
                <ProductRequestForm query={q} t={s} />
              </section>
            ) : null}
          </div>
        }
      />
    </div>
  );
}
