"use client";

import { usePathname } from "next/navigation";

import { Icon } from "./Icon";
import { PageLink } from "./PageLink";

/** One item of the phone's bottom bar. The page shown is marked by a filled
 * shape behind its icon, not by its colour alone: whichever part of it is
 * shown (`?show=`), and with `also` the pages under it and beside it (D-124).
 * In very large letters a long name goes on in a second line, never over its
 * neighbour. */
export function BottomNavLink({ href, icon, label, also }: { href: string; icon: string; label: string; also?: string }) {
  const path = usePathname();
  const own = href.split("?")[0] ?? href;
  const exact = path === own;
  const here = exact || (also !== undefined && (path === also || path.startsWith(`${own}/`)));
  return (
    <PageLink href={href} aria-current={exact ? "page" : here ? "true" : undefined} className={`flex min-h-14 flex-col items-center gap-0.5 py-1 text-center text-xs font-semibold text-balance hyphens-auto wrap-anywhere ${here ? "text-highland" : "text-slate"}`}>
      <span className={`flex w-full max-w-14 justify-center rounded-full py-0.5 ${here ? "bg-highland text-white" : ""}`}><Icon d={icon} className="h-6 w-6" /></span>
      {label}
    </PageLink>
  );
}
