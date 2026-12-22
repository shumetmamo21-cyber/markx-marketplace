import type { Locale } from "./i18n";

// Which of the buyer's orders a page shows (D-124), from its address.

export type OrdersView = { show: "all" | "to_receive"; before?: string };

/** Orders, offers or listings on one page of a shop (PROVISIONAL P-124-6). */
export const SHOP_PAGE = 50;

const UUID = /^[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}$/;

const one = (value: string | string[] | undefined) => (Array.isArray(value) ? value[0] : value);

/** The last row of the page before, from the address; nothing for what is no
 * row's id. */
export function pageBefore(value: string | string[] | undefined): string | undefined {
  const before = one(value);
  return before && UUID.test(before) ? before : undefined;
}

/** What the address asks for: `show=to_receive`, and `before`, the last
 * order of the page before. Anything else opens the newest of all. */
export function ordersView(search: { show?: string | string[]; before?: string | string[] }): OrdersView {
  const before = pageBefore(search.before);
  const show = one(search.show) === "to_receive" ? "to_receive" : "all";
  return before ? { show, before } : { show };
}

/** One page of a list that is asked for with one row more than it holds:
 * its rows, and the last of them when older ones follow. */
export function pageOf<Row extends { id: string }>(rows: readonly Row[], size: number): { page: Row[]; older: string | null } {
  const page = rows.slice(0, size);
  return { page, older: rows.length > size ? (page.at(-1)?.id ?? null) : null };
}

export function ordersHref(lang: Locale, view: OrdersView): string {
  const query = new URLSearchParams();
  if (view.show === "to_receive") query.set("show", "to_receive");
  if (view.before) query.set("before", view.before);
  return `/${lang}/orders${query.size ? `?${query}` : ""}`;
}
