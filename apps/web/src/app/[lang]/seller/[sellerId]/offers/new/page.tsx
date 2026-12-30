import { notFound } from "next/navigation";

import { Icon } from "@/components/Icon";
import { Note } from "@/components/Note";
import { PageForm } from "@/components/PageForm";
import { PageLink } from "@/components/PageLink";
import { NotAllowed } from "@/components/seller/NotAllowed";
import { AddOfferForm } from "@/components/seller/SellerForms";
import { found } from "@/lib/api/found";
import description from "@/lib/api/openapi.json";
import { serverApi } from "@/lib/api/server";
import { flattenCategories } from "@/lib/categories";
import { isLocale } from "@/lib/i18n";
import { BACK } from "@/lib/icons";
import { listingErrors } from "@/lib/listing-errors";
import { getMessages } from "@/lib/messages";
import { shopRefuses } from "@/lib/session";
import { shopTitled } from "@/lib/title";
import { BUTTON, BUTTON_QUIET, CARD, FIELD, LINK } from "@/lib/ui";
import { langOf } from "@/lib/words-lang";
import { firstSigns } from "@/lib/words-lang";
import { goesWords } from "@/lib/place-words";

export const generateMetadata = ({ params }: PageProps<"/[lang]/seller/[sellerId]/offers/new">) => shopTitled(params, (t) => t.seller.addOfferTitle);

// The API's own default for the low-stock warning, from its description.
const DEFAULT_LOW_STOCK: number | undefined = description.components.schemas.OfferIn.properties.low_stock_threshold.default;

function one(value: string | string[] | undefined): string {
  return (Array.isArray(value) ? value[0] : value)?.trim() ?? "";
}

// Add an offer (blueprint I.5, S-05): find the product in the catalogue, pick
// the version, then condition, price, stock and delivery. The API checks the
// role, the shop's level (used goods need level 2), duplicates and limits.
export default async function NewOfferPage({ params, searchParams }: PageProps<"/[lang]/seller/[sellerId]/offers/new">) {
  const { lang, sellerId } = await params;
  if (!isLocale(lang)) notFound();
  const raw = await searchParams;
  const query = firstSigns(one(raw.q), 100);
  const slug = one(raw.product);
  const t = await getMessages(lang);
  const refused = await shopRefuses(sellerId, "manage_offers", true);
  if (refused) return <NotAllowed lang={lang} sellerId={sellerId} t={t} why={refused} />;
  const s = t.seller;
  const api = await serverApi();
  const proposes = !(await shopRefuses(sellerId, "propose_products", true));
  const base = `/${lang}/seller/${sellerId}/offers/new`;
  const picked = /^[a-z0-9]+(-[a-z0-9]+)*$/.test(slug) ? await api.GET("/api/v1/catalog/products/{slug}", { params: { path: { slug }, query: { lang } } }) : null;
  // A product that is gone leads back to the search for one.
  const product = picked && picked.response.status !== 404 ? found(picked) : null;
  const [answer, tree] = !product && query ? await Promise.all([
    api.GET("/api/v1/search", { params: { query: { q: query, lang, limit: 20 } } }),
    api.GET("/api/v1/catalog/categories", { params: { query: { lang } } }),
  ]) : [null, null];
  const matches = answer ? found(answer).results : null;
  // A product says its category as a path of codes; people read its name.
  const categories = flattenCategories(tree?.data ?? []);
  const categoryName = (path: string) => categories.find((category) => category.slug === path.split("/").at(-1))?.name;

  return (
    <div className="max-w-2xl space-y-4">
      <p><PageLink href={`/${lang}/seller/${sellerId}/offers`} className={LINK}><Icon d={BACK} className="h-4 w-4" />{s.offersTitle}</PageLink></p>
      <h1 className="text-2xl font-extrabold">{s.addOfferTitle}</h1>
      {product ? (
        <section className={`${CARD} space-y-3 p-4`}>
          <p lang={langOf(product.name, lang)} className="text-lg font-bold">{product.name}</p>
          <AddOfferForm
            lang={lang}
            sellerId={sellerId}
            variants={product.variants.filter((v) => v.is_active).map((v) => ({ id: v.id, label: v.label }))}
            product={product.name}
            said={found(await api.GET("/api/v1/seller/{seller_id}/delivery", { params: { path: { seller_id: sellerId } } }))}
            defaultLowStock={DEFAULT_LOW_STOCK}
            t={{ seller: t.seller, apiErrors: listingErrors(t), sending: goesWords(t.sending) }}
            conditions={t.condition}
          />
          <p><PageLink href={base} className={LINK}>{s.addOfferAnother}</PageLink></p>
        </section>
      ) : (
        <>
          <p className="text-slate">{s.addOfferLead}</p>
          <PageForm action={base} className="flex flex-wrap items-end gap-2">
            <label className="min-w-0 flex-1 basis-40 space-y-1">
              <span className="block text-sm font-semibold">{s.addOfferFind}</span>
              <input name="q" defaultValue={query} required maxLength={100} className={FIELD} />
            </label>
            <button type="submit" className={`${BUTTON} shrink-0`}>{s.addOfferSearch}</button>
          </PageForm>
          {proposes && matches?.length !== 0 ? (
            <p><PageLink href={`/${lang}/seller/${sellerId}/offers/propose`} className={LINK}>{s.proposeLink}</PageLink></p>
          ) : null}
          {matches ? (
            matches.length ? (
              <ul className="space-y-2">
                {matches.map((card) => (
                  <li key={card.product_id} className={`${CARD} flex flex-wrap items-center justify-between gap-2 p-4`}>
                    <span className="min-w-0">
                      <span lang={langOf(card.name, lang)} className="block font-semibold">{card.name}</span>
                      <span className="block text-sm text-slate">{[card.brand, categoryName(card.category_path)].filter(Boolean).join(" · ")}</span>
                    </span>
                    <PageLink href={`${base}?product=${card.slug}`} className={BUTTON_QUIET}>{s.addOfferPick}</PageLink>
                  </li>
                ))}
              </ul>
            ) : (
              // Never a dead end: what the catalogue does not have is suggested, or listed as the shop's own.
              <Note className="space-y-3">
                <p className="font-semibold">{s.addOfferNone}</p>
                <div className="flex flex-wrap gap-2">
                  {proposes ? <PageLink href={`/${lang}/seller/${sellerId}/offers/propose`} className={BUTTON_QUIET}>{s.suggestProduct}</PageLink> : null}
                  <PageLink href={`/${lang}/seller/${sellerId}/listings/new`} className={BUTTON_QUIET}>{t.listings.new}</PageLink>
                </div>
              </Note>
            )
          ) : null}
        </>
      )}
    </div>
  );
}
