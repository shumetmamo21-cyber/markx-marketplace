import type { Locale, Messages } from "@/lib/i18n";

import { SearchBox } from "./SearchBox";

// A plain form: search works before any script loads (blueprint F.1); the
// box adds suggestions once it does. On the dark green header (D-118) the
// button is white, so it stands out from the bar.
export function SearchForm({ lang, t, query = "", onDark = false }: { lang: Locale; t: Messages; query?: string; onDark?: boolean }) {
  return (
    <form action={`/${lang}/search`} method="get" role="search" className="flex w-full gap-2">
      <SearchBox lang={lang} query={query} labels={{ label: t.search.label, placeholder: t.search.placeholder, suggestions: t.search.suggestions }} />
      <button
        type="submit"
        className={onDark ? "min-h-12 shrink-0 rounded-card bg-white px-4 font-bold text-pine hover:bg-mint" : "min-h-12 shrink-0 rounded-card bg-highland px-4 font-bold text-white hover:bg-pine"}
      >
        {t.search.submit}
      </button>
    </form>
  );
}
