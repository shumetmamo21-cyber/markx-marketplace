import type { Locale, Messages } from "@/lib/i18n";
import { SEARCH } from "@/lib/icons";

import { Icon } from "./Icon";
import { PageForm } from "./PageForm";
import { SearchBox } from "./SearchBox";

// The search box of the header (D-118, D-123): large, white, with its button
// inside at the end. Without a script it is a plain form: search works before
// any script loads (blueprint F.1); the box adds suggestions once it does.
export function SearchForm({ lang, t }: { lang: Locale; t: Messages }) {
  return (
    <PageForm action={`/${lang}/search`} role="search" className="flex w-full">
      <SearchBox lang={lang} labels={{ label: t.search.label, placeholder: t.search.placeholder, suggestions: t.search.suggestions }} />
      <button type="submit" aria-label={t.search.submit} title={t.search.submit} className="flex min-h-12 w-14 shrink-0 items-center justify-center rounded-r-card border border-transparent bg-mint text-pine hover:bg-white">
        <Icon d={SEARCH} className="h-6 w-6" />
      </button>
    </PageForm>
  );
}
