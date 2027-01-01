import { notFound } from "next/navigation";

import { NotAllowed } from "@/components/seller/NotAllowed";
import { SignTaken } from "@/components/seller/SignTaken";
import { StoreForm } from "@/components/seller/SellerForms";
import { StoreLogo } from "@/components/seller/StoreLogo";
import { SharePanel } from "@/components/SharePanel";
import { allowed } from "@/lib/api/found";
import { serverApi } from "@/lib/api/server";
import { isLocale } from "@/lib/i18n";
import { getMessages } from "@/lib/messages";
import { STORE_ERRORS, withErrors } from "@/lib/page-errors";
import { getMe, getInsideTelegram, shopRefuses } from "@/lib/session";
import { publicOrigin, storeLines } from "@/lib/share";
import { storeWords } from "@/lib/store-words";
import { shopTitled } from "@/lib/title";
import { CARD } from "@/lib/ui";

export const generateMetadata = ({ params }: PageProps<"/[lang]/seller/[sellerId]/store">) => shopTitled(params, (t) => t.seller.storeTitle);

// What buyers see on the shop's page (blueprint I.5): name, link, about,
// hours, areas, returns, Telegram. The API decides what may still change
// (the link is fixed once the shop is approved, store_slug_locked).
export default async function SellerStorePage({ params }: PageProps<"/[lang]/seller/[sellerId]/store">) {
  const { lang, sellerId } = await params;
  if (!isLocale(lang)) notFound();
  const t = withErrors(await getMessages(lang), STORE_ERRORS);
  const refused = await shopRefuses(sellerId, "edit_store");
  if (refused) return <NotAllowed lang={lang} sellerId={sellerId} t={t} why={refused} />;
  const api = await serverApi();
  const data = allowed(await api.GET("/api/v1/seller/{seller_id}/store", { params: { path: { seller_id: sellerId } } }));
  if (!data) return <NotAllowed lang={lang} sellerId={sellerId} t={t} />;
  const status = (await getMe())?.sellers.find((mine) => mine.seller_id === sellerId)?.status;
  // Share cards and the QR code (S-10): only once buyers can open the shop's
  // page, so a printed code never leads nowhere.
  const origin = publicOrigin(process.env);
  const shown = origin ? (await api.GET("/api/v1/catalog/stores/{slug}", { params: { path: { slug: data.slug } } })).data : undefined;
  const bot = (await getInsideTelegram())?.bot;
  const words = storeWords(t);
  return (
    <div className="max-w-2xl space-y-4">
      <h1 className="text-2xl font-extrabold">{t.seller.storeTitle}</h1>
      <StoreLogo sellerId={sellerId} storeName={data.name} logoUrl={data.logo_url} t={{ seller: words, store: { logoAlt: t.store.logoAlt }, apiErrors: t.apiErrors }} />
      {origin && shown ? <SignTaken sellerId={sellerId}><SharePanel origin={origin} lang={lang} bot={shown.only_digital ? null : bot} kind="store" slug={shown.slug} name={shown.name} lines={storeLines(t, shown.verification_level)} t={t} heading={t.seller.shareTitle} priceList={`/${lang}/seller/${sellerId}/price-list`} /></SignTaken> : null}
      <section className={`${CARD} p-4`}>
        <StoreForm sellerId={sellerId} store={data} fixed={status !== "applied"} t={{ seller: words, apiErrors: t.apiErrors }} />
      </section>
    </div>
  );
}
