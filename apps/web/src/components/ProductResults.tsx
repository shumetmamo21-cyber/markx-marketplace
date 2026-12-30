import type { ReactNode } from "react";

import type { CategoryNode, SearchResult } from "@/lib/api/types";
import { address, chosen, type Chosen, type Filters, needsArea, PAGE_SIZE, pageCount } from "@/lib/browse";
import { flattenCategories } from "@/lib/categories";
import { formatPrice } from "@/lib/format";
import { fill, type Locale, type Messages } from "@/lib/i18n";
import { howLong } from "@/lib/how-long";
import { BACK, CLOSE, NEXT, PIN, SLIDERS } from "@/lib/icons";
import { BADGE, BUTTON_QUIET, RESULTS_GRID } from "@/lib/ui";

import { deliverToHref } from "./DeliverTo";
import { FilterPanel, PANEL_ID, sortWords } from "./FilterPanel";
import { Icon } from "./Icon";
import { PageLink } from "./PageLink";
import { ProductList } from "./ProductList";

function chosenWords(key: Chosen["key"], filters: Filters, lang: Locale, t: Messages, categories: CategoryNode[], place: string | null): string {
  const s = t.search;
  switch (key) {
    case "sort": return sortWords(t, filters.sort);
    case "category": return flattenCategories(categories).find((c) => c.slug === filters.category)?.name ?? s.category;
    case "condition": return t.condition[filters.condition as keyof Messages["condition"]];
    case "max": return fill(s.upTo, { price: formatPrice(Number(filters.max) * 100, lang) });
    case "stock": return s.inStock;
    case "rating": return fill(s.ratingAtLeast, { stars: filters.rating });
    case "level": return fill(s.levelAtLeast, { level: filters.level });
    case "zone": return place ?? s.zone;
    case "speed": return fill(s.speedWithin, { time: howLong(Number(filters.speed), t) });
  }
}

/** A page of products with its filters (D-123), for search and for every
 * category: the panel of filters and sorting, what is chosen now (each with
 * its own way out), the products, and the pages. `empty` is what the page
 * says when nothing matches. */
export function ProductResults({ path, filters, result, categories, ownCategory = false, inShop = false, place, lang, t, empty }: {
  path: string;
  filters: Filters;
  result: SearchResult;
  categories: CategoryNode[];
  /** A category's own page: the category is the page, not a choice. */
  ownCategory?: boolean;
  /** Only the goods of one shop (D-193). */
  inShop?: boolean;
  /** What the buyer's place is called, or null while nobody has said it (D-180). */
  place: string | null;
  lang: Locale;
  t: Messages;
  empty: ReactNode;
}) {
  const s = t.search;
  const inAddress = ownCategory ? { ...filters, category: "" } : filters;
  const choices = chosen(inAddress);
  const pages = pageCount(result.total);
  return (
    <div className="lg:grid lg:grid-cols-[15rem_1fr] lg:items-start lg:gap-8">
      <FilterPanel path={path} filters={inAddress} categories={ownCategory ? null : categories} inShop={inShop} t={t} />
      <div className="min-w-0 space-y-4">
        <div className="flex flex-wrap items-center gap-2">
          {result.total || choices.length ? (
            <button type="button" popoverTarget={PANEL_ID} className={`opens-sheet flex-wrap lg:hidden ${BUTTON_QUIET}`}>
              <Icon d={SLIDERS} />
              {s.filterAndSort}
              {choices.length ? <span className={BADGE}>{fill(s.filtersOn, { count: choices.length })}</span> : null}
            </button>
          ) : null}
          {choices.map(({ key, without }) => {
            const words = chosenWords(key, filters, lang, t, categories, place);
            return (
              <PageLink key={key} href={address(path, inAddress, without)} aria-label={fill(s.remove, { filter: words })} className="inline-flex min-h-12 items-center gap-1 rounded-full bg-mint px-3 text-sm font-semibold text-pine hover:underline">
                {words}
                <Icon d={CLOSE} className="h-4 w-4" />
              </PageLink>
            );
          })}
        </div>
        {needsArea(filters, result.zone_code ?? undefined) ? (
          <p role="status" className="flex flex-wrap items-center gap-2 rounded-card border border-line bg-mint p-3 text-sm font-semibold">
            <Icon d={PIN} className="h-5 w-5 text-highland" />
            <span className="min-w-0 flex-1 basis-48">{s.needZone}</span>
            <PageLink href={deliverToHref(lang, address(path, inAddress))} className={BUTTON_QUIET}>{t.town.ask}</PageLink>
          </p>
        ) : null}
        {result.results.length ? (
          <ProductList cards={result.results} facts={result.on_cards ?? []} place={place} zone={filters.zone} lang={lang} t={t} eager={4} columns={RESULTS_GRID} />
        ) : empty}
        {pages > 1 ? (
          <nav aria-label={s.pages} className="flex items-center justify-between gap-2 pt-2">
            {filters.page > 1 ? (
              <PageLink href={address(path, inAddress, { page: filters.page - 1 })} className={BUTTON_QUIET}><Icon d={BACK} />{s.previous}</PageLink>
            ) : <span />}
            <span className="text-sm text-slate">{fill(s.pageOf, { page: filters.page, pages })}</span>
            {filters.page < pages ? (
              <PageLink href={address(path, inAddress, { page: filters.page + 1 })} className={BUTTON_QUIET}>{s.next}<Icon d={NEXT} /></PageLink>
            ) : <span />}
          </nav>
        ) : null}
        {/* One can turn no further, and it is said (D-193). */}
        {filters.page === pages && result.total > pages * PAGE_SIZE ? <p className="text-sm text-slate">{s.goesOn}</p> : null}
      </div>
    </div>
  );
}
