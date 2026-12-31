import { Suspense } from "react";

import { accountHref } from "@/lib/account-parts";
import { BRAND } from "@/lib/brand";
import { fill, type Locale, type Messages } from "@/lib/i18n";
import { CART, PERSON, RECEIPT } from "@/lib/icons";
import type { MenuCategory } from "@/lib/side-menu";

import { CartBadge } from "./CartBadge";
import { Icon } from "./Icon";
import { LanguageSwitch } from "./LanguageSwitch";
import { PageLink } from "./PageLink";
import { SearchForm } from "./SearchForm";
import { SideMenu } from "./SideMenu";
import { sizeOf, Wordmark } from "./Wordmark";

// Who the header is for: no one signed in, or someone signed in, who may
// also sell (then the menu offers "Your shop", the seller centre of `shopId`,
// in place of "Become a seller"). `who`: the phone number, or for an email
// account without one, the address (D-119).
export type HeaderPerson = { who: string; shopId: string | null } | null;

const ICON_LINK = "relative min-h-12 min-w-12 flex-col items-center justify-center rounded-card hover:bg-white/10 wide:px-2";
// The words under an icon: on a phone only a screen reader has them.
const ICON_WORDS = "sr-only wide:not-sr-only wide:text-xs wide:font-semibold";

// The shop's header (D-118, D-123): a dark green bar with the three lines,
// MarkX's own mark in white, a large search box, and the account and the
// cart with the number of items in it. On a phone the search box has the
// second line to itself, and so on a phone that asks for the computer version
// (`wide` in globals.css is a wide screen, and not that).
export function SiteHeader({ lang, t, person = null, categories = [], cartItems = 0 }: {
  lang: Locale;
  t: Messages;
  person?: HeaderPerson;
  categories?: MenuCategory[];
  cartItems?: number;
}) {
  const signedIn = person !== null;
  return (
    <header className="on-dark top-bar bg-pine text-white">
      <a href="#main" className="sr-only focus:not-sr-only focus:absolute focus:left-4 focus:top-2 focus:z-30 focus:bg-white focus:p-2 focus:text-ink">
        {t.nav.skip}
      </a>
      <div className="mx-auto flex max-w-6xl flex-wrap items-center px-1 pb-2 pt-1 min-[360px]:px-2 wide:flex-nowrap wide:gap-3 wide:px-4 wide:py-2">
        <SideMenu
          lang={lang}
          categories={categories}
          person={{ signedIn, hasShop: Boolean(person?.shopId) }}
          shopHref={person?.shopId ? `/${lang}/seller/${person.shopId}` : null}
          signedInAs={person ? fill(t.auth.signedInAs, { who: person.who }) : null}
          t={t.menu}
        />
        {/* Named by its own words ("MarkX", the tagline), not by a label that
            differs from them (axe: label-content-name-mismatch, D-100). */}
        <PageLink href={`/${lang}`} className="mr-auto inline-flex min-h-12 items-center rounded-card px-1 wide:mr-0">
          <Wordmark label={t.brand.tagline} white />
        </PageLink>
        <div className="order-last basis-full px-1 wide:order-none wide:flex-1 wide:basis-auto">
          <SearchForm lang={lang} t={t} />
        </div>
        <Suspense fallback={null}>
          <LanguageSwitch lang={lang} label={t.nav.language} title={t.nav.languageLabel} onDark />
        </Suspense>
        <nav aria-label={t.nav.you} className="flex items-center wide:gap-1">
          {signedIn ? (
            <PageLink href={`/${lang}/orders`} className={`hidden wide:inline-flex ${ICON_LINK}`}>
              <Icon d={RECEIPT} className="h-6 w-6" />
              <span className={ICON_WORDS}>{t.nav.orders}</span>
            </PageLink>
          ) : null}
          <PageLink href={accountHref(lang, "menu")} className={`${sizeOf(BRAND).account} ${ICON_LINK}`}>
            <Icon d={PERSON} className="h-6 w-6" />
            <span className={ICON_WORDS}>{signedIn ? t.nav.account : t.nav.signIn}</span>
          </PageLink>
          <PageLink href={`/${lang}/cart`} className={`inline-flex ${ICON_LINK}`}>
            <Icon d={CART} className="h-6 w-6" />
            <span className={ICON_WORDS}>{t.nav.cart}</span>
            <CartBadge counted={{ items: cartItems }} words={{ one: t.nav.cartItem, many: t.nav.cartItems }} />
          </PageLink>
        </nav>
      </div>
    </header>
  );
}
