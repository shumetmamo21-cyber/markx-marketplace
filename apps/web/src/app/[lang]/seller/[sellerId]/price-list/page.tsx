import { notFound } from "next/navigation";

import { EmptyState } from "@/components/EmptyState";
import { NeedsScript } from "@/components/NeedsScript";
import { Note } from "@/components/Note";
import { PageForm } from "@/components/PageForm";
import { PageLink } from "@/components/PageLink";
import { NotAllowed } from "@/components/seller/NotAllowed";
import { PassOnList } from "@/components/seller/PassOnList";
import { allowed } from "@/lib/api/found";
import { serverApi } from "@/lib/api/server";
import { one } from "@/lib/browse";
import { fill, isLocale } from "@/lib/i18n";
import { getMessages } from "@/lib/messages";
import { listErrors, moreWords, type Way, wayBack, wayToOpen } from "@/lib/price-list";
import { getMe, isInside } from "@/lib/session";
import { shopTitled } from "@/lib/title";
import { BUTTON, BUTTON_QUIET, CARD, FIELD, HEADING, LINK } from "@/lib/ui";
import { langOf } from "@/lib/words-lang";

export const generateMetadata = ({ params }: PageProps<"/[lang]/seller/[sellerId]/price-list">) => shopTitled(params, (t) => t.seller.priceListTitle);

// The price list for the shop's own Telegram channel (S-10, D-188), made by the API, which makes the
// bot's as well. Whoever may see the shop's products may have it. It is there at once: in the
// language of the page, of all products; another one is a page of its own, also without a script.
export default async function SellerPriceListPage({ params, searchParams }: PageProps<"/[lang]/seller/[sellerId]/price-list">) {
  const { lang, sellerId } = await params;
  if (!isLocale(lang)) notFound();
  const t = await getMessages(lang);
  const asked = await searchParams;
  const listLang = isLocale(one(asked.list)) ? (one(asked.list) as "am" | "en") : lang;
  const category = one(asked.category).slice(0, 80) || undefined;
  const list = allowed(await (await serverApi()).GET("/api/v1/seller/{seller_id}/price-list", { params: { path: { seller_id: sellerId }, query: { lang, list_lang: listLang, category } } }));
  if (!list) return <NotAllowed lang={lang} sellerId={sellerId} t={t} />;
  const s = t.seller;
  const may = (await getMe())?.sellers.find((mine) => mine.seller_id === sellerId)?.capabilities ?? [];
  const open = (way: Way | null) => (way && (way.needs === null || may.includes(way.needs)) ? way : null);
  const more = moreWords(list, t);
  const toOpen = open(wayToOpen(list.reason, lang, sellerId, t));
  return (
    <div className="max-w-2xl space-y-4">
      <h1 className="text-2xl font-extrabold">{s.priceListTitle}</h1>
      {list.text ? <p className="text-slate">{s.priceListLead}</p> : null}
      {list.groups.length ? (
        <PageForm key={`${listLang}/${category ?? ""}`} action={`/${lang}/seller/${sellerId}/price-list`} className={`${CARD} grid gap-3 p-4 sm:grid-cols-2`}>
          <label className="block space-y-1">
            <span className="block text-sm font-semibold">{s.priceListLanguage}</span>
            <select name="list" defaultValue={listLang} className={FIELD}>
              <option value="am" lang="am">{t.menu.amharic}</option>
              <option value="en" lang="en">{t.menu.english}</option>
            </select>
          </label>
          <label className="block space-y-1">
            <span className="block text-sm font-semibold">{s.priceListGoods}</span>
            <select name="category" defaultValue={list.groups.some((group) => group.slug === category) ? category : ""} className={FIELD}>
              <option value="">{s.priceListAll}</option>
              {list.groups.map((group) => <option key={group.slug} value={group.slug}>{fill(s.priceListGroup, { name: group.name, count: group.count })}</option>)}
            </select>
          </label>
          <button type="submit" className={`${BUTTON_QUIET} sm:col-span-2 sm:justify-self-start`}>{s.priceListMake}</button>
        </PageForm>
      ) : null}
      {list.text ? (
        <section aria-labelledby="the-list" className="space-y-3">
          <h2 id="the-list" className={HEADING}>{s.priceListHere}</h2>
          <div lang={listLang} data-price-list="" className="rounded-card border border-highland bg-white p-4 whitespace-pre-wrap wrap-anywhere">{list.text}</div>
          <NeedsScript words={s.priceListNoScript} />
          <PassOnList
            text={list.text}
            forTelegram={list.text_for_telegram ?? null}
            noDigital={list.digital_not_in_telegram}
            chat={(await isInside()) ? { sellerId, list_lang: listLang, category: category ?? null } : null}
            t={{ telegramApp: t.telegramApp, apiErrors: listErrors(t), share: t.share.telegram, priceListCopy: s.priceListCopy, priceListCopied: s.priceListCopied, priceListCopyFailed: s.priceListCopyFailed }}
          />
          <p className="text-sm text-slate">{s.priceListShareHint}</p>
          {more ? <Note>{more}</Note> : null}
          <p className="text-sm">{s.priceListOpens}</p>
          {list.bot ? (
            <div className="text-sm">
              <p>{s.priceListBot}</p>
              <a href={`https://t.me/${list.bot}`} target="_blank" rel="noopener noreferrer" className={LINK}>{s.priceListOpenBot}</a>
            </div>
          ) : null}
        </section>
      ) : (
        <EmptyState title={list.words ?? ""}>
          {toOpen ? <PageLink href={toOpen.href} className={BUTTON}>{toOpen.label}</PageLink> : null}
        </EmptyState>
      )}
      {list.left_out.length ? (
        <section aria-labelledby="left-out" className="space-y-3">
          <h2 id="left-out" className={HEADING}>{fill(s.priceListLeft, { count: list.left_out.length })}</h2>
          <p className="text-slate">{s.priceListLeftLead}</p>
          <ul className="space-y-3" data-left-out="">
            {list.left_out.map((product) => {
              const way = open(wayBack(product, lang, sellerId, t));
              return (
                <li key={product.offer_id} className={`${CARD} space-y-1 p-4`}>
                  <p className="font-bold wrap-anywhere"><span lang={langOf(product.name, lang)}>{product.name}</span>{product.details ? ` (${product.details})` : ""}</p>
                  <p className="text-sm">{product.words}</p>
                  {way ? <PageLink href={way.href} className={LINK}>{way.label}</PageLink> : null}
                </li>
              );
            })}
          </ul>
        </section>
      ) : null}
    </div>
  );
}
