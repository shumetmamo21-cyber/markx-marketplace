import { Suspense } from "react";

import type { Locale, Messages } from "@/lib/i18n";

import { LanguageSwitch } from "../LanguageSwitch";
import { PageLink } from "../PageLink";
import { Wordmark } from "../Wordmark";

/** The bar over the seller centre (D-124): the storefront's dark green one,
 * with the name of the shop, which leads to its overview from every screen
 * (or of the page, before there is a shop). */
export function SellerHeader({ lang, name, home, t }: { lang: Locale; name: string; home?: string; t: Messages }) {
  const place = "min-w-0 flex-1 basis-16 border-l border-white/40 pl-3 font-semibold";
  return (
    <header className="on-dark top-bar bg-pine text-white">
      <a href="#main" className="sr-only focus:not-sr-only focus:absolute focus:left-4 focus:top-2 focus:z-30 focus:bg-white focus:p-2 focus:text-ink">
        {t.nav.skip}
      </a>
      <div className="mx-auto flex max-w-6xl flex-wrap items-center gap-x-2 px-2 py-1 md:px-4 md:py-2">
        <PageLink href={`/${lang}`} className="inline-flex min-h-12 shrink-0 items-center rounded-card px-2">
          <Wordmark label={t.brand.tagline} white />
        </PageLink>
        {home ? (
          <PageLink href={home} className={`${place} flex min-h-12 items-center hover:underline`}><span className="line-clamp-2 wrap-anywhere">{name}</span></PageLink>
        ) : (
          <p className={`${place} wrap-anywhere`}>{name}</p>
        )}
        <Suspense fallback={null}>
          <LanguageSwitch lang={lang} label={t.nav.language} title={t.nav.languageLabel} onDark />
        </Suspense>
      </div>
      <div className="tibeb" aria-hidden="true" />
    </header>
  );
}
