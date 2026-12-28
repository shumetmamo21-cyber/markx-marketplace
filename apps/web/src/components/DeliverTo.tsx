import type { Locale, Messages } from "@/lib/i18n";
import { DOWN, PIN } from "@/lib/icons";
import { type MyPlace, placeName } from "@/lib/my-place";

import { Icon } from "./Icon";
import { PageLink } from "./PageLink";

export const deliverToHref = (lang: Locale, back: string) => `/${lang}/deliver-to?next=${encodeURIComponent(back)}`;

/** Where the goods should go (D-180): one line under the search box, on the pages where people look
 * for goods and on no other. It asks nothing: whoever has not said it looks around all the same.
 * `back`: the page it is on. */
export function DeliverTo({ place, back, lang, t }: { place: MyPlace | null; back: string; lang: Locale; t: Pick<Messages, "town"> }) {
  return (
    <p className="-mt-3 -mb-3 text-sm md:-mt-4" data-deliver-to="">
      <PageLink href={deliverToHref(lang, back)} className="inline-flex min-h-12 max-w-full items-center gap-1 hover:underline">
        <Icon d={PIN} className="h-5 w-5 shrink-0 text-highland" />
        <span className="truncate">{place ? <>{t.town.deliverTo} <b>{placeName(place, lang)}</b></> : t.town.ask}</span>
        <Icon d={DOWN} className="h-4 w-4 shrink-0 text-highland" />
      </PageLink>
    </p>
  );
}
