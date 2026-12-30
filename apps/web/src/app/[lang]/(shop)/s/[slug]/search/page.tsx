import type { Metadata } from "next";
import { notFound, redirect } from "next/navigation";

import { DeliverTo } from "@/components/DeliverTo";
import { EmptyState } from "@/components/EmptyState";
import { PageLink } from "@/components/PageLink";
import { ProductResults } from "@/components/ProductResults";
import { ShopSearch } from "@/components/ShopSearch";
import { errorCode } from "@/lib/api/code";
import { found } from "@/lib/api/found";
import { serverApi } from "@/lib/api/server";
import { address, chosen, one, pageCount, readFilters, searchQuery, withoutGone } from "@/lib/browse";
import { formatCount } from "@/lib/format";
import { myPlace } from "@/lib/here";
import { fill, isLocale } from "@/lib/i18n";
import { publicPage } from "@/lib/link-card";
import { getMessages } from "@/lib/messages";
import { placeName } from "@/lib/my-place";
import { asked } from "@/lib/there";
import { ifAnswered } from "@/lib/title";
import { BUTTON_QUIET, LINK } from "@/lib/ui";

export async function generateMetadata({ params, searchParams }: PageProps<"/[lang]/s/[slug]/search">): Promise<Metadata> {
  const { lang, slug } = await params;
  if (!isLocale(lang)) return {};
  const [t, api, { q }] = await Promise.all([getMessages(lang), serverApi(), searchParams]);
  const store = (await ifAnswered(() => api.GET("/api/v1/catalog/stores/{slug}", { params: { path: { slug } } })))?.data;
  if (!store) return {};
  // What somebody looks for is in the address already; the card says only whose goods are searched.
  const title = fill(t.store.searchIn, { name: store.name });
  return { ...publicPage({ lang, t, path: `/s/${slug}/search`, title }), title: one(q) || title, robots: { index: false } };
}

/** The search in the goods of one shop (D-193), with the words, filters and languages of the search in
 * all of MarkX, at this shop's own prices. */
export default async function ShopSearchPage({ params, searchParams }: PageProps<"/[lang]/s/[slug]/search">) {
  const { lang, slug } = await params;
  if (!isLocale(lang)) notFound();
  const [t, api, mine, raw] = await Promise.all([getMessages(lang), serverApi(), myPlace(), searchParams]);
  const filters = readFilters({ ...raw, level: "", ...(mine ? { zone: "" } : {}) });
  const [answer, categories] = await Promise.all([
    asked(mine?.zone, (zone) => api.GET("/api/v1/search", { params: { query: { ...searchQuery(filters, lang, zone ?? (filters.zone || undefined)), store: slug } } })),
    api.GET("/api/v1/catalog/categories", { params: { query: { lang } } }),
  ]);
  const { q } = filters;
  const s = t.search;
  const path = `/${lang}/s/${slug}/search`;
  const gone = withoutGone(filters, errorCode(answer.error));
  if (gone) redirect(address(path, filters, gone));
  const result = found(answer);
  const last = pageCount(result.total);
  if (filters.page > last) redirect(address(path, filters, { page: last }));
  const name = result.store_name ?? "";
  const words = q ? { query: q } : null;
  const count = formatCount(result.total);
  const heading = words
    ? result.total === 1 ? fill(s.resultOne, words) : fill(s.results, { count, ...words })
    : result.total === 1 ? s.foundOne : fill(s.found, { count });
  const lacking = (result.without ?? []).join(" ");
  const place = !result.zone_code ? null : mine ? placeName(mine, lang) : placeName({ en: result.zone_name_en ?? "", am: result.zone_name_am ?? "" }, lang);
  const filtered = chosen(filters).some(({ key }) => key !== "sort");
  return (
    <div className="space-y-4">
      <DeliverTo place={mine} back={address(path, filters, { page: filters.page })} lang={lang} t={t} />
      <PageLink href={`/${lang}/s/${slug}`} className={`${LINK} wrap-anywhere`}>{name}</PageLink>
      <ShopSearch slug={slug} name={name} q={q} lang={lang} t={t} />
      <h1 className="text-xl font-extrabold wrap-anywhere" aria-live="polite">{heading}</h1>
      {q && result.total && lacking ? <p className="wrap-anywhere">{fill(s.without, { words: lacking })}</p> : null}
      <ProductResults
        path={path}
        filters={filters}
        result={result}
        categories={categories.data ?? []}
        inShop
        place={place}
        lang={lang}
        t={t}
        empty={
          <EmptyState title={q ? fill(s.noResults, { query: q }) : filtered ? s.noneTitle : t.store.noOffers} lead={filtered ? s.noneFiltered : q ? s.tryAgain : undefined}>
            {filtered ? <PageLink href={address(path, readFilters({ q }))} className={BUTTON_QUIET}>{s.clear}</PageLink> : null}
          </EmptyState>
        }
      />
      {/* Another shop may have it. */}
      {q ? <PageLink href={address(`/${lang}/search`, readFilters({ q }))} className={BUTTON_QUIET}>{s.everywhere}</PageLink> : null}
    </div>
  );
}
