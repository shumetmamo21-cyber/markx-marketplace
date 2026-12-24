"use client";

import { usePathname } from "next/navigation";

import type { MenuItem } from "@/app/[lang]/seller/[sellerId]/menu";

import { GRID } from "@/lib/icons";

import { BAR, BarLink, SideLink } from "../NavLinks";

/** The seller centre's screens (D-124), the open one marked, also on the
 * pages under it: beside the page from a tablet on, the first ones at the
 * bottom of a phone, with `more` for the list of them all on the overview.
 * The pages outside the centre stand apart, last. */
export function SellerNav({ items, label, more, place }: { items: MenuItem[]; label: string; more: string; place: "side" | "bar" }) {
  const path = usePathname();
  const home = items[0]?.href ?? "";
  const own = items.filter((item) => item.href.startsWith(home));
  const outside = items.filter((item) => !own.includes(item));
  // The pages outside the centre are never "here": every address begins with the storefront's.
  const isHere = (item: MenuItem) => path === item.href || (item.href !== home && own.includes(item) && path.startsWith(`${item.href}/`));
  const link = (item: Pick<MenuItem, "href" | "label" | "icon">, here: boolean) => {
    const current = path === item.href ? "page" : here ? "true" : undefined;
    return place === "bar" ? <BarLink item={item} here={here} current={current} /> : <SideLink item={item} here={here} current={current} />;
  };
  if (place === "bar") {
    const first = own.filter((item) => item.primary);
    // A role whose work is on none of them has its own first screens there.
    const bar = first.length > 1 ? first : own.slice(0, 4);
    const rest = own.filter((item) => !bar.includes(item));
    const places = [...bar.map((item) => ({ item, here: isHere(item) })), ...(rest.length ? [{ item: { href: `${home}#screens`, label: more, icon: GRID }, here: rest.some(isHere) }] : [])];
    if (places.length < 2) return null;
    return (
      <nav aria-label={label} className={BAR}>
        <ul>
          {places.map(({ item, here }) => <li key={item.href}>{link(item, here)}</li>)}
        </ul>
      </nav>
    );
  }
  return (
    <nav aria-label={label} className="hidden md:block">
      <div className="sticky top-20 max-h-[calc(100dvh-5rem)] space-y-2 overflow-y-auto py-4">
        <ul>{own.map((item) => <li key={item.href}>{link(item, isHere(item))}</li>)}</ul>
        <ul className="border-t border-line pt-2">{outside.map((item) => <li key={item.href}>{link(item, false)}</li>)}</ul>
      </div>
    </nav>
  );
}
