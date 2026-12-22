"use client";

import { usePathname } from "next/navigation";

import { Icon } from "./Icon";
import { PageLink } from "./PageLink";

/** One item of the phone's bottom bar. The page shown is marked by a filled
 * shape behind its icon, not by its colour alone. In very large letters a
 * long name goes on in a second line, never over its neighbour. */
export function BottomNavLink({ href, icon, label }: { href: string; icon: string; label: string }) {
  const here = usePathname() === href;
  return (
    <PageLink href={href} aria-current={here ? "page" : undefined} className={`flex min-h-14 flex-col items-center gap-0.5 py-1 text-center text-xs font-semibold text-balance hyphens-auto wrap-anywhere ${here ? "text-highland" : "text-slate"}`}>
      <span className={`flex w-full max-w-14 justify-center rounded-full py-0.5 ${here ? "bg-highland text-white" : ""}`}><Icon d={icon} className="h-6 w-6" /></span>
      {label}
    </PageLink>
  );
}
