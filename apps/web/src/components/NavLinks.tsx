import { Icon } from "./Icon";
import { PageLink } from "./PageLink";

type Item = { href: string; label: string; icon: string };
type Props = { item: Item; here: boolean; current: "page" | "true" | undefined };

// The links of the Seller centre's and the staff area's menus (D-124, D-148).

/** At the bottom of a phone. */
export function BarLink({ item, here, current }: Props) {
  return (
    <PageLink href={item.href} aria-current={current} className={`flex min-h-14 flex-col items-center gap-0.5 py-1 text-center text-xs font-semibold text-balance hyphens-auto wrap-anywhere ${here ? "text-highland" : "text-slate"}`}>
      {/* As in the storefront's bottom bar: marked by a shape, not by colour alone. */}
      <span className={`flex w-full max-w-14 justify-center rounded-full py-0.5 ${here ? "bg-highland text-white" : ""}`}><Icon d={item.icon} className="h-6 w-6" /></span>
      {item.label}
    </PageLink>
  );
}

/** Beside the page: as high as a finger is wide; lower for a mouse, so that all of them
 * fit on a laptop's screen. */
export function SideLink({ item, here, current }: Props) {
  return (
    <PageLink href={item.href} aria-current={current} className={`flex min-h-12 items-center gap-3 rounded-card px-3 font-semibold pointer-fine:min-h-9 ${here ? "bg-mint text-pine" : "hover:bg-mist"}`}>
      <Icon d={item.icon} className="h-5 w-5 text-highland" />
      {item.label}
    </PageLink>
  );
}

export const BAR = "bottom-bar fixed inset-x-0 bottom-0 z-20 border-t border-line bg-white pb-[env(safe-area-inset-bottom)] shadow-bar md:hidden";
