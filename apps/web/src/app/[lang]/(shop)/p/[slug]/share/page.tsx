import { notFound } from "next/navigation";

import { PageLink } from "@/components/PageLink";
import { SharePanel } from "@/components/SharePanel";
import { Naming } from "@/components/ShopWords";
import { serverApi } from "@/lib/api/server";
import { isLocale } from "@/lib/i18n";
import { getMessages } from "@/lib/messages";
import { productLines, publicOrigin } from "@/lib/share";
import { getInsideTelegram } from "@/lib/session";
import { titled } from "@/lib/title";
import { LINK } from "@/lib/ui";
import { langOf } from "@/lib/words-lang";

export const generateMetadata = ({ params }: PageProps<"/[lang]/p/[slug]/share">) => titled(params, (t) => t.share.title);

// Share a product (S-10; D-107): its own page, so the product page itself
// carries one link and stays within its weight (D.26).
export default async function ShareProductPage({ params }: PageProps<"/[lang]/p/[slug]/share">) {
  const { lang, slug } = await params;
  if (!isLocale(lang)) notFound();
  const origin = publicOrigin(process.env);
  const api = await serverApi();
  const [{ data: product }, { data: offers }] = await Promise.all([
    api.GET("/api/v1/catalog/products/{slug}", { params: { path: { slug }, query: { lang } } }),
    api.GET("/api/v1/catalog/products/{slug}/offers", { params: { path: { slug } } }),
  ]);
  if (!product || !origin) notFound();
  const t = await getMessages(lang);
  const bot = (await getInsideTelegram())?.bot;
  const shops = new Set((offers?.offers ?? []).map((offer) => offer.store_slug)).size;
  // Nobody can buy it inside Telegram: its link leads to the site (D-207).
  const digital = offers?.only_on_the_site || (Boolean(offers?.offers.length) && offers?.offers.every((offer) => offer.digital_delivery));
  return (
    <div className="mx-auto max-w-2xl space-y-4">
      <p><PageLink href={`/${lang}/p/${product.slug}`} lang={langOf(product.name, lang)} className={LINK}>{product.name}</PageLink></p>
      <h1 className="text-2xl font-extrabold"><Naming words={t.share.titleOf} page={lang}>{product.name}</Naming></h1>
      <SharePanel origin={origin} lang={lang} bot={digital ? null : bot} kind="product" slug={product.slug} name={product.name} lines={productLines(t, lang, offers?.lowest_price_santim ?? null, shops, product.unit)} t={t} />
    </div>
  );
}
