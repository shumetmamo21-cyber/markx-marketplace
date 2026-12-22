import { notFound } from "next/navigation";

import { CategoryChooser } from "@/components/admin/CategoryChooser";
import { Icon } from "@/components/Icon";
import { PageLink } from "@/components/PageLink";
import { ProductForm } from "@/components/ProductForm";
import { NotAllowed } from "@/components/seller/NotAllowed";
import { found } from "@/lib/api/found";
import { serverApi } from "@/lib/api/server";
import { flattenCategories } from "@/lib/categories";
import { isLocale } from "@/lib/i18n";
import { BACK } from "@/lib/icons";
import { getMessages } from "@/lib/messages";
import { shopRefuses } from "@/lib/session";
import { shopTitled } from "@/lib/title";
import { LINK } from "@/lib/ui";

export const generateMetadata = ({ params }: PageProps<"/[lang]/seller/[sellerId]/offers/propose">) => shopTitled(params, (t) => t.seller.proposeTitle);

// A shop proposes a product missing from the catalogue (blueprint S-05): the
// same form staff use, sent as a proposal that nobody sees until catalogue
// staff approve it or merge it into an existing product.
export default async function ProposeProductPage({ params, searchParams }: PageProps<"/[lang]/seller/[sellerId]/offers/propose">) {
  const { lang, sellerId } = await params;
  if (!isLocale(lang)) notFound();
  const raw = (await searchParams).category;
  const slug = (Array.isArray(raw) ? raw[0] : raw) ?? "";
  const t = await getMessages(lang);
  const refused = await shopRefuses(sellerId, "propose_products", true);
  if (refused) return <NotAllowed lang={lang} sellerId={sellerId} t={t} why={refused} />;
  const api = await serverApi();
  const [tree, brands, category] = await Promise.all([
    api.GET("/api/v1/catalog/categories", { params: { query: { lang } } }),
    api.GET("/api/v1/catalog/brands", {}),
    /^[a-z0-9]+(-[a-z0-9]+)*$/.test(slug) ? api.GET("/api/v1/catalog/categories/{slug}", { params: { path: { slug }, query: { lang } } }) : Promise.resolve(null),
  ]);
  const c = t.catalogue;
  // A category that is gone leads back to the choice of one.
  const chosen = category && category.response.status !== 404 ? found(category) : null;
  return (
    <div className="max-w-2xl space-y-4">
      <p><PageLink href={`/${lang}/seller/${sellerId}/offers/new`} className={LINK}><Icon d={BACK} className="h-4 w-4" />{t.seller.addOfferTitle}</PageLink></p>
      <h1 className="text-2xl font-extrabold">{t.seller.proposeTitle}</h1>
      <p className="text-slate">{t.seller.proposeLead}</p>
      {chosen ? (
        <>
          <p className="font-semibold">{c.category}: {chosen.name}</p>
          <ProductForm lang={lang} mode={{ kind: "seller", sellerId }} category={chosen} brands={found(brands)} t={{ catalogue: t.catalogue, apiErrors: t.apiErrors }} />
        </>
      ) : (
        <CategoryChooser categories={flattenCategories(found(tree))} label={c.category} button={c.continue} lead={c.chooseCategoryLead} />
      )}
    </div>
  );
}
