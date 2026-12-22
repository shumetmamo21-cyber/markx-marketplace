import { CHIP, CHIP_CHOSEN } from "@/lib/ui";

import { BringIntoView } from "./BringIntoView";
import { PageLink } from "./PageLink";

export type Tab = { href: string; text: string; here: boolean; count?: number | null };

/** The views of one list, side by side (D-124): the one shown is green and
 * says so to a screen reader. On a phone too narrow for them they are swiped;
 * on a wider screen they go on in a second line. */
export function Tabs({ label, tabs }: { label: string; tabs: Tab[] }) {
  return (
    <nav aria-label={label}>
      <ul className="rail gap-2 md:flex-wrap">
        {tabs.map((tab) => (
          <li key={tab.href}>
            <PageLink href={tab.href} aria-current={tab.here ? "page" : undefined} className={`${tab.here ? CHIP_CHOSEN : CHIP} max-md:px-3`}>
              {tab.text}
              {tab.here ? <BringIntoView /> : null}
              {tab.count ? <span className={`rounded-full px-1.5 py-0.5 text-xs font-bold ${tab.here ? "bg-white text-pine" : "bg-mint text-pine"}`}>{tab.count}</span> : null}
            </PageLink>
          </li>
        ))}
      </ul>
    </nav>
  );
}
