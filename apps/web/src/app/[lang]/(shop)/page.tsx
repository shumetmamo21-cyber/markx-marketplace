import { notFound } from "next/navigation";
import type { ReactNode } from "react";

import { DeliverTo } from "@/components/DeliverTo";
import { EmptyState } from "@/components/EmptyState";
import { Icon } from "@/components/Icon";
import { JustDone } from "@/components/JustDone";
import { PageLink } from "@/components/PageLink";
import { ProductList } from "@/components/ProductList";
import { ShowMore } from "@/components/ShowMore";
import { serverApi } from "@/lib/api/server";
import { MOST_OTHERS, moreAsked, OTHERS_STEP } from "@/lib/browse";
import { myPlace } from "@/lib/here";
import { hidesSomething } from "@/lib/session";
import { isLocale } from "@/lib/i18n";
import { NEXT, SHIELD, TAG, TRUCK } from "@/lib/icons";
import { getMessages } from "@/lib/messages";
import { placeName } from "@/lib/my-place";
import { asked } from "@/lib/there";
import { BUTTON_QUIET, HEADING, LINK } from "@/lib/ui";

function Group({ id, title, all, allWords, children }: { id: string; title: string; all?: string; allWords?: string; children: ReactNode }) {
  return (
    <section aria-labelledby={id} className="space-y-2">
      <div className="flex min-h-12 flex-wrap items-center justify-between gap-x-3">
        <h2 id={id} className={HEADING}>{title}</h2>
        {all ? (
          <PageLink href={all} aria-describedby={id} className={`${LINK} shrink-0 text-sm`}>
            {allWords}
            <Icon d={NEXT} className="h-4 w-4" />
          </PageLink>
        ) : null}
      </div>
      {children}
    </section>
  );
}

// Products from the first line to the last (the founder, D-179): popular, newly added,
// best prices, then all the others with "Show more"; while MarkX has few, one group
// with all of them. What stands where is the API's answer, and no product stands
// twice; the page only draws it. The categories have their own places: the menu, their
// page, and the bar at the bottom of a phone.
export default async function HomePage({ params, searchParams }: PageProps<"/[lang]">) {
  const { lang } = await params;
  if (!isLocale(lang)) notFound();
  const [t, raw, api, mine] = await Promise.all([getMessages(lang), searchParams, hidesSomething().then((own) => serverApi({ own })), myPlace()]);
  const others = moreAsked(raw.more);
  const { data: page } = await asked(mine?.zone, (zone) => api.GET("/api/v1/search/home", { params: { query: { lang, others, zone } } }));
  const h = t.home;
  const search = `/${lang}/search`;
  const rows = page ? ([
    ["popular", h.popular, `${search}?stock=1`, page.popular],
    ["newest", h.newest, `${search}?stock=1&sort=newest`, page.newest],
    ["best-prices", h.bestPrices, `${search}?stock=1&sort=price`, page.best_prices],
  ] as const).filter(([, , , cards]) => cards.length) : [];
  const list = { facts: page?.on_cards ?? [], place: mine && page?.zone_code ? placeName(mine, lang) : null, lang, t };
  const left = page ? page.others.length < page.others_total : false;

  return (
    <div className="space-y-6 md:space-y-8">
      <h1 className="sr-only">{t.brand.tagline}</h1>
      <DeliverTo place={mine} back={`/${lang}`} lang={lang} t={t} />
      <JustDone what="signed-out-everywhere" words={t.account.signedOutEverywhere} />
      <JustDone what="shop-closed" words={t.seller.closedNow} />
      {!page ? (
        // Never "no products" when the truth is that they could not be read.
        <EmptyState title={h.notLoaded} lead={h.notLoadedLead}>
          <a href={`/${lang}`} className={BUTTON_QUIET}>{t.errors.tryAgain}</a>
        </EmptyState>
      ) : !rows.length && !page.others.length ? (
        <EmptyState title={h.nothingYet} lead={h.nothingYetLead} />
      ) : (
        // Close under the search box: the first photos are what one came to see.
        <div className="-mt-4 space-y-4 md:-mt-4 md:space-y-6">
          {rows.map(([id, title, all, cards], index) => (
            <Group key={id} id={id} title={title} all={all} allWords={h.seeAll}>
              <ProductList cards={cards} {...list} eager={index ? 0 : 2} />
            </Group>
          ))}
          {page.others.length ? (
            <Group id="others" title={rows.length ? h.others : h.all}>
              <ProductList id="all-others" cards={page.others} {...list} eager={rows.length ? 0 : 2} />
              <ShowMore href={left && others < MOST_OTHERS ? `/${lang}?more=${others / OTHERS_STEP}` : null} list="all-others" shown={page.others.length} t={h} />
              {left && others >= MOST_OTHERS ? <div className="pt-4"><PageLink href={search} className={`${BUTTON_QUIET} w-full`}>{h.allProducts}</PageLink></div> : null}
            </Group>
          ) : null}
        </div>
      )}

      <section aria-labelledby="protection" className="space-y-3 rounded-card bg-mint p-4 md:p-6">
        <h2 id="protection" className={HEADING}>{h.protectionTitle}</h2>
        <ul className="grid gap-3 md:grid-cols-3 md:gap-6">
          {([[SHIELD, h.protection1], [TRUCK, h.protection2], [TAG, h.protection3]] as const).map(([icon, line]) => (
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
