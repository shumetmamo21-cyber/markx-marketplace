"use client";

import { usePathname } from "next/navigation";
import { type ReactNode, useEffect, useRef } from "react";

import type { MenuGroup, MenuItem } from "@/app/[lang]/admin/(desk)/menu";

import { BAR, BarLink, SideLink } from "../NavLinks";

const under = (path: string, href: string) => path === href || path.startsWith(`${href}/`);
const current = (path: string, href: string, here: boolean) => (path === href ? "page" : here ? "true" : undefined);

/** At the bottom of a phone (D-148): Today, three groups and "More"; the one of the page
 * that is open is marked. */
export function AdminBar({ items, label }: { items: (MenuItem & { under: string[] })[]; label: string }) {
  const path = usePathname();
  return (
    <nav aria-label={label} className={BAR}>
      <ul>
        {items.map((item) => {
          const here = path === item.href || item.under.some((href) => under(path, href));
          return <li key={item.href}><BarLink item={item} here={here} current={current(path, item.href, here)} /></li>;
        })}
      </ul>
    </nav>
  );
}

/** Beside the page on a wide screen: every page the role may open, in its groups, and below
 * them, always in sight, `children`: the role and "Sign out". */
export function AdminSide({ home, groups, label, children }: { home: MenuItem; groups: MenuGroup[]; label: string; children: ReactNode }) {
  const path = usePathname();
  const list = useRef<HTMLDivElement>(null);
  // The page that is open stands in sight, however far down its group is.
  useEffect(() => {
    const [box, open] = [list.current, list.current?.querySelector<HTMLElement>("[aria-current]")];
    if (box && open) box.scrollTop = open.offsetTop - box.clientHeight / 2;
  }, [path]);
  const link = (item: MenuItem, here: boolean) => <SideLink item={item} here={here} current={current(path, item.href, here)} />;
  return (
    <nav aria-label={label} className="sticky top-20 flex max-h-[calc(100dvh-5rem)] flex-col py-4">
      {/* The room at the edges is the ring's around the link that has the keyboard. */}
      <div ref={list} className="relative -mx-1 min-h-0 flex-1 overflow-y-auto p-1">
        <ul><li>{link(home, path === home.href)}</li></ul>
        {groups.map((group) => (
          <div key={group.key} className="pt-3">
            <h2 id={`menu-${group.key}`} className="px-3 text-sm font-semibold text-slate">{group.title}</h2>
            <ul aria-labelledby={`menu-${group.key}`}>{group.items.map((item) => <li key={item.href}>{link(item, under(path, item.href))}</li>)}</ul>
          </div>
        ))}
      </div>
      <div className="space-y-2 border-t border-line px-3 pt-3 text-sm">{children}</div>
    </nav>
  );
}

/** One link of its own, marked while its page is open. */
export function SideLinkHere({ item }: { item: MenuItem }) {
  const here = under(usePathname(), item.href);
  return <SideLink item={item} here={here} current={here ? "page" : undefined} />;
}
