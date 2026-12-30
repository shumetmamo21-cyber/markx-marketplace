import type { Locale, Messages } from "@/lib/i18n";
import { fill } from "@/lib/i18n";
import { SEARCH } from "@/lib/icons";
import { BUTTON, FIELD } from "@/lib/ui";

import { Icon } from "./Icon";
import { PageForm } from "./PageForm";

/** A field that searches the goods of one shop (D-193): the same words and filters as in all of
 * MarkX. A plain form, so it works before any script has loaded. */
export function ShopSearch({ slug, name, q = "", lang, t }: { slug: string; name: string; q?: string; lang: Locale; t: Messages }) {
  return (
    // Drawn anew for other words, which "back" may bring.
    <PageForm key={q} action={`/${lang}/s/${slug}/search`} role="search" aria-label={fill(t.store.searchIn, { name })} className="space-y-1">
      <label htmlFor="in-shop" className="block text-sm font-semibold wrap-anywhere">{fill(t.store.searchIn, { name })}</label>
      <span className="flex gap-2 md:max-w-lg">
        <input id="in-shop" name="q" type="search" defaultValue={q} maxLength={100} autoComplete="off" enterKeyHint="search" className={`${FIELD} min-w-0 flex-1`} />
        <button type="submit" aria-label={t.search.submit} title={t.search.submit} className={`${BUTTON} shrink-0`}><Icon d={SEARCH} className="h-6 w-6" /></button>
      </span>
    </PageForm>
  );
}
