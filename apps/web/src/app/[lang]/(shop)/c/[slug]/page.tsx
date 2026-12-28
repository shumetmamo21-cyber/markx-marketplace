import type { Metadata } from "next";
import { notFound, redirect } from "next/navigation";

import { CategoryPicture } from "@/components/Drawing";
import { EmptyState } from "@/components/EmptyState";
import { Icon } from "@/components/Icon";
import { NoDeadEnd } from "@/components/NoDeadEnd";
import { PageLink } from "@/components/PageLink";
import { ProductResults } from "@/components/ProductResults";
import { DeliverTo } from "@/components/DeliverTo";
import { errorCode } from "@/lib/api/code";
import { found } from "@/lib/api/found";
import { serverApi } from "@/lib/api/server";
import { address, chosen, pageCount, readFilters, searchQuery, withoutGone } from "@/lib/browse";
import { formatCount } from "@/lib/format";
import { myPlace } from "@/lib/here";
import { fill, isLocale } from "@/lib/i18n";
import { NEXT } from "@/lib/icons";
import { publicPage } from "@/lib/link-card";
import { getMessages } from "@/lib/messages";
import { placeName } from "@/lib/my-place";
import { asked } from "@/lib/there";
import { ifAnswered } from "@/lib/title";
import { BUTTON_QUIET, CHIP } from "@/lib/ui";

async function load(lang: "am" | "en", slug: string) {
  if (!/^[a-z0-9]+(-[a-z0-9]+)*$/.test(slug)) notFound();
  const api = await serverApi();
  return found(await api.GET("/api/v1/catalog/categories/{slug}", { params: { path: { slug }, query: { lang } } }));
}

export async function generateMetadata({ params }: PageProps<"/[lang]/c/[slug]">): Promise<Metadata> {
  const { lang, slug } = await params;
  if (!isLocale(lang)) return {};
  const category = await ifAnswered(() => load(lang, slug));
  return category ? publicPage({ lang, t: await getMessages(lang), path: `/c/${category.slug}`, title: category.name }) : {};
}

// A category on its own page (blueprint I.5, D-123): where it sits, its
// subcategories, and its products (those of its subcategories included) with
// the same filters and sorting as search.
export default async function CategoryPage({ params, searchParams }: PageProps<"/[lang]/c/[slug]">) {
  const { lang, slug } = await params;
  if (!isLocale(lang)) notFound();
  const [t, category, raw, api, mine] = await Promise.all([getMessages(lang), load(lang, slug), searchParams, serverApi(), myPlace()]);
  // The words of a search and another category are not this page's to keep.
  const filters = readFilters({ ...raw, q: "", category: category.slug, ...(mine ? { zone: "" } : {}) });
  const answer = await asked(mine?.zone, (zone) => api.GET("/api/v1/search", { params: { query: searchQuery(filters, lang, zone ?? (filters.zone || undefined)) } }));
  const s = t.search;
  const path = `/${lang}/c/${category.slug}`;
  const inAddress = { ...filters, category: "" };
  const gone = withoutGone(inAddress, errorCode(answer.error));
  if (gone) redirect(address(path, inAddress, gone));
  const result = found(answer);
  const last = pageCount(result.total);
  if (filters.page > last) redirect(address(path, inAddress, { page: last }));
  const place = !result.zone_code ? null : mine ? placeName(mine, lang) : placeName({ en: result.zone_name_en ?? "", am: result.zone_name_am ?? "" }, lang);
  const filtered = chosen(inAddress).some(({ key }) => key !== "sort");
  return (
    <div className="space-y-4">
      <DeliverTo place={mine} back={address(path, inAddress, { page: filters.page })} lang={lang} t={t} />
      <nav aria-label={s.category} className="-my-2 flex flex-wrap items-center gap-x-1 text-sm text-slate">
        <PageLink href={`/${lang}/categories`} className="inline-flex min-h-12 items-center hover:underline">{t.home.allCategories}</PageLink>
        {category.breadcrumbs.map((crumb) => (
          <span key={crumb.id} className="inline-flex items-center gap-1">
            <Icon d={NEXT} className="h-3 w-3" />
            <PageLink href={`/${lang}/c/${crumb.slug}`} className="inline-flex min-h-12 min-w-12 items-center hover:underline">{crumb.name}</PageLink>
          </span>
        ))}
      </nav>
      <div className="flex flex-wrap items-center gap-3">
        <CategoryPicture slugs={[category.slug, ...category.breadcrumbs.map((crumb) => crumb.slug).reverse()]} className="h-14 w-14" />
        <div className="min-w-0 flex-1 basis-40">
          <h1 className="text-xl font-extrabold wrap-anywhere md:text-2xl">{category.name}</h1>
          <p className="text-sm text-slate" aria-live="polite">{result.total === 1 ? s.foundOne : fill(s.found, { count: formatCount(result.total) })}</p>
        </div>
      </div>
      {category.children.length ? (
        <ul className="rail md:flex-wrap">
          {category.children.map((child) => (
            <li key={child.id}><PageLink href={`/${lang}/c/${child.slug}`} className={CHIP}>{child.name}</PageLink></li>
          ))}
        </ul>
      ) : null}
      <ProductResults
        path={path}
        filters={filters}
        result={result}
        categories={[]}
        ownCategory
        place={place}
        lang={lang}
        t={t}
        empty={
          <div className="space-y-6">
            <EmptyState title={filtered ? s.noneTitle : s.categoryEmpty} lead={filtered ? s.noneFiltered : s.categoryEmptyLead}>
              {filtered ? <PageLink href={path} className={BUTTON_QUIET}>{s.clear}</PageLink> : null}
              <PageLink href={`/${lang}/categories`} className={BUTTON_QUIET}>{t.home.allCategories}</PageLink>
            </EmptyState>
            <NoDeadEnd words={category.name} result={result} place={place} lang={lang} t={t} />
          </div>
        }
      />
    </div>
  );
}
