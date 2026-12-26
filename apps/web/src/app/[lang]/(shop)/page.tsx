import { notFound } from "next/navigation";
import type { ReactNode } from "react";

import { CategoryPicture, Drawing } from "@/components/Drawing";
import { EmptyState } from "@/components/EmptyState";
import { Icon } from "@/components/Icon";
import { JustDone } from "@/components/JustDone";
import { PageLink } from "@/components/PageLink";
import { ProductList } from "@/components/ProductList";
import { serverApi } from "@/lib/api/server";
import { PHONE_SHELF } from "@/lib/browse";
import { BANNER_DRAWING } from "@/lib/drawings";
import { isLocale } from "@/lib/i18n";
import { NEXT, SHIELD, TAG, TRUCK } from "@/lib/icons";
import { isLite } from "@/lib/lite-server";
import { getMessages } from "@/lib/messages";
import { BUTTON, BUTTON_QUIET, HEADING, LINK } from "@/lib/ui";

function Shelf({ id, title, all, allWords, children }: { id: string; title: string; all: string; allWords: string; children: ReactNode }) {
  return (
    <section aria-labelledby={id} className="space-y-2">
      <div className="flex flex-wrap items-center justify-between gap-x-3">
        <h2 id={id} className={HEADING}>{title}</h2>
        <PageLink href={all} aria-describedby={id} className={`${LINK} shrink-0 text-sm`}>
          {allWords}
          <Icon d={NEXT} className="h-4 w-4" />
        </PageLink>
      </div>
      {children}
    </section>
  );
}

// Products first, not words (the founder, D-123): a still banner, the broad
// categories with their pictures, then the products: popular, newly added
// and the best prices, all in stock. What each row holds is the API's
// answer; the page only draws it. While MarkX has only a few products each
// stands in one row (D-169), and a row without any is not drawn.
export default async function HomePage({ params }: PageProps<"/[lang]">) {
  const { lang } = await params;
  if (!isLocale(lang)) notFound();
  const [t, lite] = await Promise.all([getMessages(lang), isLite()]);
  const api = await serverApi();
  const [categories, found] = await Promise.all([
    api.GET("/api/v1/catalog/categories", { params: { query: { lang, goods_first: true } } }),
    api.GET("/api/v1/search/shelves", { params: { query: { lang, once: true } } }),
  ]);
  // The broad categories only (D-114): each category's own page lists the
  // ones inside it (Electronics, then Phones). They are not fetched ahead
  // either: ten categories fetched on every visit would cost a phone about
  // 20 KB (the page-weight check, D-084), for a page one tap away.
  const shortcuts = categories.data ?? [];
  const shelves = found.data;
  const facts = shelves?.on_cards ?? [];
  const list = { facts, lang, t, lite };

  return (
    <div className="space-y-5 md:space-y-8">
      <JustDone what="signed-out-everywhere" words={t.account.signedOutEverywhere} />
      <section className="flex items-center justify-between gap-2 overflow-hidden rounded-card bg-mint pl-4 pr-2 md:pl-10 md:pr-12">
        <div className="min-w-0 space-y-2 py-3 md:space-y-3 md:py-8">
          <h1 className="text-lg font-extrabold wrap-anywhere md:text-3xl">{t.home.heading}</h1>
          <p className="max-w-prose text-slate max-md:hidden">{t.home.lead}</p>
          <PageLink href={`/${lang}/search`} className={`${BUTTON} max-md:px-4 max-md:text-sm min-[20rem]:whitespace-nowrap`}>{t.home.shopAll}</PageLink>
        </div>
        <Drawing shapes={BANNER_DRAWING} viewBox="0 0 200 150" className="h-18 shrink-0 max-[20rem]:hidden md:h-48" />
      </section>

      {shortcuts.length ? (
        <Shelf id="categories" title={t.home.categories} all={`/${lang}/categories`} allWords={t.home.seeAll}>
          <ul className="rail md:grid md:grid-cols-6 xl:grid-cols-12">
            {shortcuts.map((category) => (
              <li key={category.id} className="w-20 md:w-auto">
                <PageLink href={`/${lang}/c/${category.slug}`} className="flex flex-col items-center gap-1 rounded-card text-center text-xs font-semibold hover:underline">
                  <CategoryPicture slugs={[category.slug]} className="h-16 w-16 md:h-20 md:w-20" />
                  <span className="line-clamp-3">{category.name}</span>
                </PageLink>
              </li>
            ))}
          </ul>
        </Shelf>
      ) : null}

      {!shelves ? (
        // Never "no products" when the truth is that they could not be read.
        <EmptyState title={t.home.notLoaded} lead={t.home.notLoadedLead}>
          <a href={`/${lang}`} className={BUTTON_QUIET}>{t.errors.tryAgain}</a>
        </EmptyState>
      ) : shelves.popular.length === 0 ? (
        <EmptyState title={t.home.nothingYet} lead={t.home.nothingYetLead} />
      ) : (
        <>
          <Shelf id="popular" title={t.home.popular} all={`/${lang}/search?stock=1`} allWords={t.home.seeAll}>
            <ProductList cards={shelves.popular} {...list} eager={2} phone={PHONE_SHELF} />
          </Shelf>
          {shelves.newest.length ? (
            <Shelf id="newest" title={t.home.newest} all={`/${lang}/search?stock=1&sort=newest`} allWords={t.home.seeAll}>
              <ProductList cards={shelves.newest} {...list} row />
            </Shelf>
          ) : null}
          {shelves.best_prices.length ? (
            <Shelf id="best-prices" title={t.home.bestPrices} all={`/${lang}/search?stock=1&sort=price`} allWords={t.home.seeAll}>
              <ProductList cards={shelves.best_prices} {...list} phone={PHONE_SHELF} />
            </Shelf>
          ) : null}
        </>
      )}

      <section aria-labelledby="protection" className="space-y-3 rounded-card bg-mint p-4 md:p-6">
        <h2 id="protection" className={HEADING}>{t.home.protectionTitle}</h2>
        <ul className="grid gap-3 md:grid-cols-3 md:gap-6">
          {([[SHIELD, t.home.protection1], [TRUCK, t.home.protection2], [TAG, t.home.protection3]] as const).map(([icon, line]) => (
            <li key={line} className="flex items-start gap-3 text-sm">
              <Icon d={icon} className="h-6 w-6 text-highland" />
              <span>{line}</span>
            </li>
          ))}
        </ul>
      </section>
    </div>
  );
}
