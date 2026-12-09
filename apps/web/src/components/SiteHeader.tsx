import Link from "next/link";
import { Suspense } from "react";

import { fill, type Locale, type Messages } from "@/lib/i18n";
import type { MenuCategory } from "@/lib/side-menu";

import { LanguageSwitch } from "./LanguageSwitch";
import { SearchForm } from "./SearchForm";
import { SideMenu } from "./SideMenu";
import { Wordmark } from "./Wordmark";

// Who the header is for: no one signed in, or someone signed in, who may
// also sell (then the menu offers "Your shop" in place of "Become a seller").
// `who`: the phone number, or for an email account without one, the address (D-119).
export type HeaderPerson = { who: string; hasShop: boolean } | null;

const BAR_LINK = "inline-flex min-h-12 items-center rounded-card px-3 font-semibold hover:bg-white/10";

// The shop's header (D-118): a dark green bar, the menu button on the left
// and MarkX's own mark in white beside it.
export function SiteHeader({ lang, t, query, person = null, categories = [] }: {
  lang: Locale;
  t: Messages;
  query?: string;
  person?: HeaderPerson;
  categories?: MenuCategory[];
}) {
  const signedIn = person !== null;
  return (
    <header className="on-dark sticky top-0 z-20 bg-pine text-white">
      <a href="#main" className="sr-only focus:not-sr-only focus:absolute focus:left-4 focus:top-2 focus:z-30 focus:bg-white focus:p-2 focus:text-ink">
        {t.nav.skip}
      </a>
      <div className="mx-auto flex max-w-6xl flex-col gap-2 px-3 py-2 md:flex-row md:items-center md:gap-3 md:px-4">
        <div className="flex items-center justify-between gap-2">
          <div className="flex min-w-0 items-center gap-1">
            <SideMenu
              lang={lang}
              categories={categories}
              person={{ signedIn, hasShop: person?.hasShop ?? false }}
              signedInAs={person ? fill(t.auth.signedInAs, { who: person.who }) : null}
              t={t.menu}
            />
            {/* Named by its own words ("MarkX", the tagline), not by a label that
                differs from them (axe: label-content-name-mismatch, D-100). */}
            <Link href={`/${lang}`} className="rounded-md px-1">
              <Wordmark label={t.brand.tagline} white />
            </Link>
          </div>
          <div className="flex items-center gap-2 md:hidden">
            <Suspense fallback={null}>
              <LanguageSwitch lang={lang} label={t.nav.language} title={t.nav.languageLabel} onDark />
            </Suspense>
          </div>
        </div>
        <div className="flex-1">
          <SearchForm lang={lang} t={t} query={query} onDark />
        </div>
        <nav aria-label={t.nav.account} className="hidden items-center gap-1 md:flex">
          <Link href={`/${lang}/cart`} className={BAR_LINK}>
            {t.nav.cart}
          </Link>
          {signedIn ? (
            <Link href={`/${lang}/orders`} className={BAR_LINK}>
              {t.nav.orders}
            </Link>
          ) : null}
          <Link href={`/${lang}/account`} className={BAR_LINK}>
            {signedIn ? t.nav.account : t.nav.signIn}
          </Link>
          <Suspense fallback={null}>
            <LanguageSwitch lang={lang} label={t.nav.language} title={t.nav.languageLabel} onDark />
          </Suspense>
        </nav>
      </div>
      <div className="tibeb" aria-hidden="true" />
    </header>
  );
}
