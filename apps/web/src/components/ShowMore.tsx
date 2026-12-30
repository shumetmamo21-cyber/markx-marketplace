"use client";

import Link, { useLinkStatus } from "next/link";
import { useEffect, useRef } from "react";

import { BUTTON_QUIET } from "@/lib/ui";

function Words({ show, loading }: { show: string; loading: string }) {
  const { pending } = useLinkStatus();
  return <span aria-live="polite" className={pending ? "opacity-60" : undefined}>{pending ? loading : show}</span>;
}

/** "Show more" under the products of the home page and of a shop (D-179): the same page with more of
 * them, in its place. It is a plain link, so it works before any script has loaded; the
 * phone's Back leaves the page, and coming back from a product finds as many as before.
 * Whoever goes on with the keyboard goes on at the first of the new ones, also after the
 * last press: `href` is null when nothing is left, and only then is the button gone.
 * `list`: the id of the list, `shown`: how many stand in it now. */
export function ShowMore({ href, list, shown, t }: { href: string | null; list: string; shown: number; t: { showMore: string; showingMore: string } }) {
  const before = useRef<number | null>(null);
  useEffect(() => {
    if (before.current === null || shown <= before.current) return;
    const row = document.querySelector<HTMLElement>(`#${list} > li:nth-child(${before.current + 1})`);
    const first = row?.querySelector<HTMLElement>("a, button") ?? row;
    // A row in which there is nothing to press (D-193).
    if (first && first === row) first.tabIndex = -1;
    first?.focus({ preventScroll: true });
    before.current = null;
  }, [list, shown]);
  if (href === null) return null;
  return (
    <div className="pt-4">
      <Link href={href} prefetch={false} replace scroll={false} onNavigate={() => { before.current = shown; }} className={`${BUTTON_QUIET} w-full`}>
        <Words show={t.showMore} loading={t.showingMore} />
      </Link>
    </div>
  );
}
