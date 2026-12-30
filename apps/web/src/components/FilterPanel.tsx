import type { ReactNode } from "react";

import { PRICE_PATTERN } from "@/lib/amounts";
import type { CategoryNode } from "@/lib/api/types";
import { address, CONDITIONS, type Filters, LEVELS, RATINGS, SORTS, SPEEDS } from "@/lib/browse";
import { flattenCategories } from "@/lib/categories";
import { fill, type Messages } from "@/lib/i18n";
import { howLong } from "@/lib/how-long";
import { CLOSE } from "@/lib/icons";
import { BUTTON, FIELD, HEADING, LINK } from "@/lib/ui";

import { Icon } from "./Icon";
import { PageForm } from "./PageForm";
import { PageLink } from "./PageLink";
import { PanelManners } from "./PanelManners";

export const PANEL_ID = "filters";

export function sortWords(t: Messages, sort: Filters["sort"]): string {
  const s = t.search;
  return { relevance: s.sortRelevance, newest: s.sortNewest, price: s.sortPrice, total: s.sortTotal, freshness: s.sortFreshness }[sort];
}

function Choices({ title, name, value, choices }: { title: string; name: string; value: string; choices: readonly (readonly [string, string])[] }) {
  return (
    <fieldset className="space-y-2">
      <legend className="text-sm font-bold">{title}</legend>
      <div className="flex flex-wrap gap-2">
        {choices.map(([choice, words]) => (
          <label key={choice} className="relative cursor-pointer">
            <input type="radio" name={name} value={choice} defaultChecked={choice === value} className="peer sr-only" />
            <span className="inline-flex min-h-12 items-center rounded-full border border-line bg-white px-4 text-sm font-semibold lg:min-h-9 lg:px-3 lg:text-xs peer-checked:border-highland peer-checked:bg-highland peer-checked:text-white peer-focus-visible:outline-3 peer-focus-visible:outline-offset-2 peer-focus-visible:outline-pine hover:border-highland">{words}</span>
          </label>
        ))}
      </div>
    </fieldset>
  );
}

function Labelled({ title, children }: { title: string; children: ReactNode }) {
  return (
    <label className="block space-y-2">
      <span className="block text-sm font-bold">{title}</span>
      {children}
    </label>
  );
}

/** Every filter and the order, in one panel (D-123): on a phone it slides up
 * over the page, on a wide screen it stands beside the results (`.sheet` in
 * globals.css). A form that asks for the same page with the choices in its
 * address, with or without a script. A category's own page leaves out the
 * choice of category (`categories` is null there). Where the goods should go is
 * no filter: it stands above the page (`DeliverTo`, D-180).
 *
 * The part of the screen above the panel belongs to it too: a tap there
 * closes it. The page's own dimmed links must not get that tap, as they would
 * if the panel ended where one sees it end. */
export function FilterPanel({ path, filters, categories, inShop = false, t }: { path: string; filters: Filters; categories: CategoryNode[] | null; /** Inside one shop, whose level is that of all its goods (D-193). */ inShop?: boolean; t: Messages }) {
  const s = t.search;
  return (
    <section id={PANEL_ID} popover="auto" aria-labelledby={`${PANEL_ID}-title`} className="sheet text-ink">
      <button type="button" popoverTarget={PANEL_ID} popoverTargetAction="hide" aria-hidden="true" tabIndex={-1} className="opens-sheet min-h-0 flex-1 cursor-default lg:hidden" />
      <div className="sheet-box flex flex-col bg-white">
        <div className="flex items-center justify-between gap-2 border-b border-line py-1 pl-4 pr-2 lg:border-0 lg:p-0 lg:pb-3">
          <h2 id={`${PANEL_ID}-title`} className={HEADING}>{s.filterAndSort}</h2>
          <button type="button" popoverTarget={PANEL_ID} popoverTargetAction="hide" aria-label={s.closeFilters} className="opens-sheet inline-flex min-h-12 min-w-12 items-center justify-center rounded-full hover:bg-mint lg:hidden">
            <Icon d={CLOSE} className="h-6 w-6" />
          </button>
        </div>
        {/* Drawn anew for every address: a choice that was taken away, or that
            "back" undid, must not stay marked in the form. (Without the script
            a browser would fill in what it remembers: `autoComplete`.) */}
        <PageForm key={address(path, filters)} action={path} autoComplete="off" className="flex min-h-0 flex-1 flex-col">
          {filters.q ? <input type="hidden" name="q" value={filters.q} /> : null}
          {filters.zone ? <input type="hidden" name="zone" value={filters.zone} /> : null}
          <div className="min-h-0 flex-1 space-y-5 overflow-y-auto overscroll-contain p-4 lg:p-0">
            <Choices title={s.sort} name="sort" value={filters.sort} choices={SORTS.map((sort) => [sort, sortWords(t, sort)] as const)} />
            {categories ? (
              <Labelled title={s.category}>
                <select name="category" defaultValue={filters.category} className={FIELD}>
                  <option value="">{s.anyCategory}</option>
                  {flattenCategories(categories).filter((c) => c.is_active).map((c) => <option key={c.id} value={c.slug}>{c.label}</option>)}
                </select>
              </Labelled>
            ) : null}
            <Labelled title={s.maxPrice}>
              {/* Without a script too: the browser asks for this shape, and says the sentence (D-189). */}
              <input name="max" inputMode="numeric" pattern={PRICE_PATTERN} title={t.apiErrors.amount_unclear} defaultValue={filters.max} className={FIELD} />
            </Labelled>
            <Choices title={s.condition} name="condition" value={filters.condition} choices={[["", s.anyCondition], ...CONDITIONS.map((value) => [value, t.condition[value]] as const)]} />
            <Choices title={s.rating} name="rating" value={filters.rating} choices={[["", s.anyRating], ...RATINGS.map((stars) => [stars, fill(s.ratingAtLeast, { stars })] as const)]} />
            {inShop ? null : <Choices title={s.sellerLevel} name="level" value={filters.level} choices={[["", s.anyLevel], ...LEVELS.map((level) => [level, fill(s.levelAtLeast, { level })] as const)]} />}
            <Choices title={s.speed} name="speed" value={filters.speed} choices={[["", s.anySpeed], ...SPEEDS.map((hours) => [hours, fill(s.speedWithin, { time: howLong(Number(hours), t) })] as const)]} />
            <label className="flex min-h-12 items-center gap-3">
              <input type="checkbox" name="stock" value="1" defaultChecked={filters.stock} className="h-5 w-5" />
              <span className="font-semibold">{s.inStock}</span>
            </label>
          </div>
          {/* In view while any choice is: on a wide screen the choices are
              taller than the window. */}
          <div className="flex items-center gap-x-4 border-t border-line bg-white p-3 pb-[calc(0.75rem+env(safe-area-inset-bottom))] max-lg:flex-wrap lg:sticky lg:bottom-0 lg:flex-col lg:items-stretch lg:gap-1 lg:px-0">
            <button type="submit" className={`${BUTTON} max-lg:flex-1`}>{s.show}</button>
            <PageLink href={address(path, filters, { category: categories ? "" : filters.category, condition: "", max: "", stock: false, rating: "", level: "", zone: "", speed: "", sort: "relevance" })} className={`${LINK} justify-center text-sm`}>
              {s.clear}
            </PageLink>
          </div>
        </PageForm>
      </div>
      <PanelManners id={PANEL_ID} />
    </section>
  );
}
