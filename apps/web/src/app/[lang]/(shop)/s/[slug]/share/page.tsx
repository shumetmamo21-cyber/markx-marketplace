import { notFound } from "next/navigation";

import { PageLink } from "@/components/PageLink";
import { SharePanel } from "@/components/SharePanel";
import { serverApi } from "@/lib/api/server";
import { fill, isLocale } from "@/lib/i18n";
import { getMessages } from "@/lib/messages";
import { publicOrigin, storeLines } from "@/lib/share";
import { getMe, getInsideTelegram } from "@/lib/session";
import { titled } from "@/lib/title";
import { LINK } from "@/lib/ui";

export const generateMetadata = ({ params }: PageProps<"/[lang]/s/[slug]/share">) => titled(params, (t) => t.share.title);

// Share a shop (S-10; D-107): its link, QR code and cards on their own page.
export default async function ShareStorePage({ params }: PageProps<"/[lang]/s/[slug]/share">) {
  const { lang, slug } = await params;
  if (!isLocale(lang)) notFound();
  const origin = publicOrigin(process.env);
  const api = await serverApi();
  const { data: store } = await api.GET("/api/v1/catalog/stores/{slug}", { params: { path: { slug } } });
  if (!store || !origin) notFound();
  const t = await getMessages(lang);
  const bot = (await getInsideTelegram())?.bot;
  // The shop's own people make its price list here too (D-188); nobody else sees that it is there.
  const mine = (await getMe())?.sellers.find((one) => one.store_slug === store.slug && one.status !== "closed");
  return (
    <div className="mx-auto max-w-2xl space-y-4">
      <p><PageLink href={`/${lang}/s/${store.slug}`} className={LINK}>{store.name}</PageLink></p>
      <h1 className="text-2xl font-extrabold">{fill(t.share.titleOf, { name: store.name })}</h1>
      <SharePanel origin={origin} lang={lang} bot={store.only_digital ? null : bot} kind="store" slug={store.slug} name={store.name} lines={storeLines(t, store.verification_level)} t={t} priceList={mine ? `/${lang}/seller/${mine.seller_id}/price-list` : null} />
    </div>
  );
}
