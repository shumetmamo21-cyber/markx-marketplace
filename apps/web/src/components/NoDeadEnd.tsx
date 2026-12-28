import type { SearchResult } from "@/lib/api/types";
import type { Locale, Messages } from "@/lib/i18n";
import { BUTTON_QUIET, CARD, HEADING, RESULTS_GRID } from "@/lib/ui";

import { PageLink } from "./PageLink";
import { ProductList } from "./ProductList";
import { ProductRequestForm } from "./ProductRequestForm";

/** Where a search or a category has nothing (D-169), the page leads on: to goods that are near,
 * to asking MarkX for it, and for a shop to selling it. `words`: what was looked for. */
export function NoDeadEnd({ words, result, place, lang, t }: { words: string; result: SearchResult; place?: string | null; lang: Locale; t: Messages }) {
  const s = t.search;
  const list = { facts: result.on_cards ?? [], place, lang, t, columns: RESULTS_GRID };
  const near = result.near ?? [];
  return (
    <div className="space-y-6">
      {result.did_you_mean.length ? (
        <section aria-labelledby="dym" className="space-y-3">
          <h2 id="dym" className={HEADING}>{s.didYouMean}</h2>
          <ProductList cards={result.did_you_mean} {...list} />
        </section>
      ) : null}
      {near.length ? (
        <section aria-labelledby="near" className="space-y-3">
          <h2 id="near" className={HEADING}>{result.near_is_elsewhere ? s.elsewhere : s.near}</h2>
          <ProductList cards={near} {...list} />
        </section>
      ) : null}
      <AskOrSell words={words} lang={lang} t={t} />
    </div>
  );
}

export function AskOrSell({ words, lang, t }: { words: string; lang: Locale; t: Messages }) {
  const s = t.search;
  return (
    <div className="mx-auto max-w-lg space-y-4">
      <section aria-labelledby="request" className={`space-y-3 p-4 ${CARD}`}>
        <h2 id="request" className={HEADING}>{s.requestTitle}</h2>
        <p className="text-slate">{s.requestBody}</p>
        <ProductRequestForm query={words} t={s} />
      </section>
      <section aria-labelledby="sell" className={`flex flex-wrap items-center justify-between gap-3 p-4 ${CARD}`}>
        <h2 id="sell" className="font-bold">{s.sellTitle}</h2>
        <PageLink href={`/${lang}/seller?sell=${encodeURIComponent(words)}`} className={BUTTON_QUIET}>{s.sellHere}</PageLink>
      </section>
    </div>
  );
}
