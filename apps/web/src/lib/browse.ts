// The filters and the order of a page of products (D-123). Search and every
// category page read them from the address, so a page can be shared, opened
// again and used before any script loads, and both offer the same ones.
import { typedSantim } from "./amounts";
import type { Locale } from "./i18n";
import { firstSigns } from "./words-lang";

/** PROVISIONAL (P-123-4): products on one page, in whole rows of two, three
 * and four cards. */
export const PAGE_SIZE = 24;
/** The API goes no further into its results than this many: the last page one
 * can turn to. A search with more is narrowed with the filters. */
const FURTHEST = 1000;
export const LAST_PAGE = Math.floor(FURTHEST / PAGE_SIZE) + 1;
/** PROVISIONAL (P-179-1): how many more products each "Show more" brings, on the home page and on
 * a shop's: whole lines of two, of four and of six. */
export const OTHERS_STEP = 24;
/** So many at most on one page, which grows with each press; "All products" goes on. */
export const MOST_OTHERS = 480;

/** How many products the address asks for: "?more=2" is after two presses. */
export function moreAsked(more: string | string[] | undefined): number {
  const presses = Math.max(0, Number.parseInt(one(more), 10) || 0);
  return Math.min(MOST_OTHERS, (presses + 1) * OTHERS_STEP);
}

export const SORTS = ["relevance", "newest", "price", "total", "freshness"] as const;
export type Sort = (typeof SORTS)[number];
/** PROVISIONAL (P-107-1, D-107): the delivery-speed choices, in hours; a week since goods come from
 * other towns too (D-180). */
export const SPEEDS = ["24", "48", "72", "168"] as const;
export const CONDITIONS = ["new", "used", "refurbished"] as const;
export const RATINGS = ["4", "3"] as const;
export const LEVELS = ["1", "2", "3"] as const;

export type Filters = {
  q: string;
  category: string;
  condition: string;
  /** The highest price in whole birr, as digits; empty for none. */
  max: string;
  stock: boolean;
  rating: string;
  level: string;
  zone: string;
  speed: string;
  sort: Sort;
  page: number;
};

type Raw = Record<string, string | string[] | undefined>;

export function one(value: string | string[] | undefined): string {
  return (Array.isArray(value) ? value[0] : value)?.trim() ?? "";
}

const among = (values: readonly string[], value: string) => (values.includes(value) ? value : "");

/** The code of a delivery area, and the short name of a category, as the API
 * writes them; empty for anything else. Whether there is such an area or
 * category is the API's to say (`withoutGone`). */
export const areaCode = (value: string) => (/^[a-z][a-z0-9_]{1,59}$/.test(value) ? value : "");
const categorySlug = (value: string) => (value.length <= 60 && /^[a-z0-9]+(-[a-z0-9]+)*$/.test(value) ? value : "");

/** Whole birr from what someone typed: "9,000", "9000.50", "9 000 ብር" and "1e4" too. What could mean
 * two things ("1.500", "12,50") is left out, and not read as one birr (D-189). */
function birr(typed: string): string {
  const santim = typedSantim(typed, { price: true }) ?? (/^\d{1,3}e\d$/i.test(typed) ? Number(typed) * 100 : 0);
  const amount = Math.floor(santim / 100);
  return amount > 0 && Number.isSafeInteger(amount * 100) ? String(amount) : "";
}

/** What the address asks for; anything it says that is not a choice of ours
 * is left out. */
export function readFilters(raw: Raw): Filters {
  return {
    q: firstSigns(one(raw.q), 100),
    category: categorySlug(one(raw.category)),
    condition: among([...CONDITIONS, "open_box"], one(raw.condition)),
    max: birr(one(raw.max)),
    stock: one(raw.stock) === "1",
    rating: among(RATINGS, one(raw.rating)),
    level: among(LEVELS, one(raw.level)),
    zone: areaCode(one(raw.zone)),
    speed: among(SPEEDS, one(raw.speed)),
    sort: (among(SORTS, one(raw.sort)) || "relevance") as Sort,
    page: Math.min(LAST_PAGE, Math.max(1, Number.parseInt(one(raw.page), 10) || 1)),
  };
}

/** A total to the door and a delivery time exist only for a place (C-03):
 * without the buyer's place they are not asked for, and the page says why. */
export function needsArea(filters: Filters, zone: string | undefined = filters.zone || undefined): boolean {
  return !zone && (filters.sort === "total" || filters.speed !== "");
}

/** The question for the API's search. `zone`: where the goods should go, as the browser remembers it
 * (D-180); an old link may name a place too, which counts where nothing is remembered. */
export function searchQuery(filters: Filters, lang: Locale, zone: string | undefined = filters.zone || undefined) {
  return {
    q: filters.q,
    lang,
    sort: filters.sort === "total" && !zone ? ("relevance" as const) : filters.sort,
    limit: PAGE_SIZE,
    offset: (filters.page - 1) * PAGE_SIZE,
    category: filters.category || undefined,
    condition: filters.condition || undefined,
    max_price: filters.max ? Number(filters.max) * 100 : undefined,
    in_stock: filters.stock,
    min_rating: filters.rating ? Number(filters.rating) : undefined,
    min_level: filters.level ? Number(filters.level) : undefined,
    zone,
    max_delivery_hours: zone && filters.speed ? Number(filters.speed) : undefined,
  };
}

/** The address of the same page with some of it changed. Changing a filter
 * goes back to the first page. */
export function address(path: string, filters: Filters, changes: Partial<Filters> = {}): string {
  const next = { ...filters, page: 1, ...changes };
  const query = new URLSearchParams();
  for (const key of ["q", "category", "condition", "max", "rating", "level", "zone", "speed"] as const) {
    if (next[key]) query.set(key, next[key]);
  }
  if (next.stock) query.set("stock", "1");
  if (next.sort !== "relevance") query.set("sort", next.sort);
  if (next.page > 1) query.set("page", String(next.page));
  const words = query.toString();
  return words ? `${path}?${words}` : path;
}

/** A product's page as its card opens it: with the version that the card's
 * price is for, where the page would open with another one, and with the
 * place that the address names, where the browser remembers none. */
export function productAddress(lang: Locale, slug: string, version?: string | null, zone?: string | null): string {
  const query = new URLSearchParams();
  if (version) query.set("variant", version);
  if (zone) query.set("zone", zone);
  const words = query.toString();
  return `/${lang}/p/${slug}${words ? `?${words}` : ""}`;
}

/** One thing the person chose: its name in the address, and the change that
 * takes it away again. */
export type Chosen = { key: "category" | "condition" | "max" | "stock" | "rating" | "level" | "zone" | "speed" | "sort"; without: Partial<Filters> };

export function chosen(filters: Filters): Chosen[] {
  const all: [Chosen["key"], boolean, Partial<Filters>][] = [
    ["sort", filters.sort !== "relevance", { sort: "relevance" }],
    ["category", filters.category !== "", { category: "" }],
    ["condition", filters.condition !== "", { condition: "" }],
    ["max", filters.max !== "", { max: "" }],
    ["stock", filters.stock, { stock: false }],
    ["rating", filters.rating !== "", { rating: "" }],
    ["level", filters.level !== "", { level: "" }],
    ["zone", filters.zone !== "", { zone: "" }],
    ["speed", filters.speed !== "", { speed: "" }],
  ];
  return all.filter(([, on]) => on).map(([key, , without]) => ({ key, without }));
}

/** The change that leaves out a category or an area that the API says it does
 * not have, or no longer has: an old link still finds something. */
export function withoutGone(filters: Filters, refusal: string): Partial<Filters> | null {
  if (refusal === "category_not_found" && filters.category) return { category: "" };
  if (refusal === "zone_not_found" && filters.zone) return { zone: "" };
  return null;
}

/** How many pages of the results one can turn to, at least one. */
export function pageCount(total: number): number {
  return Math.min(LAST_PAGE, Math.max(1, Math.ceil(total / PAGE_SIZE)));
}
