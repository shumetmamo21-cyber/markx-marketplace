import { NEXT } from "@/lib/icons";
import { CARD, ROW } from "@/lib/ui";

import { Icon } from "./Icon";
import { PageLink } from "./PageLink";

export type Place = { href: string; icon: string; title: string; note?: string | null; mark?: string | null };

/** Places to go, one under the other (D-124): each with its icon, its name,
 * what stands there now, a mark when something waits, and an arrow. On a wide
 * screen they stand two and two, each a card of its own; with very large
 * letters the words have the icon's room too. */
export function Rows({ places }: { places: Place[] }) {
  return (
    <ul className={`${CARD} divide-y divide-line md:grid md:grid-cols-2 md:gap-3 md:divide-y-0 md:border-0 md:bg-transparent md:shadow-none`}>
      {places.map((place) => (
        <li key={`${place.href} ${place.title}`} className="@container md:rounded-card md:border md:border-line md:bg-white md:shadow-card md:hover:border-highland">
          <PageLink href={place.href} className={`${ROW} h-full rounded-card`}>
            <span className="grid h-10 w-10 shrink-0 place-items-center rounded-full bg-mint text-highland @max-[14rem]:hidden">
              <Icon d={place.icon} />
            </span>
            <span className="min-w-0 flex-1">
              <span className="block font-semibold group-hover:underline">{place.title}</span>
              {place.note ? <span className="block break-words text-sm text-slate">{place.note}</span> : null}
              {place.mark ? <span className="mt-0.5 inline-block rounded-full bg-highland px-2 py-0.5 text-xs font-bold text-white">{place.mark}</span> : null}
            </span>
            <Icon d={NEXT} className="h-4 w-4 text-slate" />
          </PageLink>
        </li>
      ))}
    </ul>
  );
}
