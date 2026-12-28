import { notFound } from "next/navigation";

import { whereItStands } from "@/components/ShopDelivery";
import { NotAllowed } from "@/components/seller/NotAllowed";
import { ShopPhoneForm } from "@/components/seller/SellerForms";
import { LegalForm } from "@/components/seller/ShopForms";
import { allowed } from "@/lib/api/found";
import { serverApi } from "@/lib/api/server";
import { isLocale } from "@/lib/i18n";
import { getMessages } from "@/lib/messages";
import { getMe } from "@/lib/session";
import { legalSellerWords } from "@/lib/shop-form-words";
import { mayChangeApplication } from "@/lib/shops";
import { shopTitled } from "@/lib/title";
import { CARD } from "@/lib/ui";
import { finderWords } from "@/lib/place-words";

export const generateMetadata = ({ params }: PageProps<"/[lang]/seller/[sellerId]/legal">) => shopTitled(params, (t) => t.seller.legalTitle);

// The owner's legal details (blueprint C.3: the owner only). Once sent for
// checking they are locked, all but the shop's phone, and are then read here
// instead of standing in fields the API would refuse (application_locked).
export default async function SellerLegalPage({ params }: PageProps<"/[lang]/seller/[sellerId]/legal">) {
  const { lang, sellerId } = await params;
  if (!isLocale(lang)) notFound();
  const t = await getMessages(lang);
  const api = await serverApi();
  const data = allowed(await api.GET("/api/v1/seller/{seller_id}/legal", { params: { path: { seller_id: sellerId } } }));
  if (!data) return <NotAllowed lang={lang} sellerId={sellerId} t={t} />;
  const s = t.seller;
  const text = { seller: legalSellerWords(t), apiErrors: t.apiErrors, applying: { kept: t.applying.kept }, town: finderWords(t.town) };
  const shop = (await getMe())?.sellers.find((mine) => mine.seller_id === sellerId);
  const open = shop !== undefined && mayChangeApplication(shop.review_state);
  const pin = data.shop_latitude !== null && data.shop_longitude !== null ? `${data.shop_latitude}, ${data.shop_longitude}` : null;
  const checked = [
    [s.legalName, data.legal_name], [s.tradeName, data.trade_name], [s.tin, data.tin], [s.licence, data.licence_number], [s.shopTown, whereItStands(data.town, lang, t)], [s.shopAddress, data.shop_address], [s.locationPin, pin],
  ].filter((row): row is [string, string] => Boolean(row[1]));
  return (
    <div className="max-w-2xl space-y-4">
      <h1 className="text-2xl font-extrabold">{s.legalTitle}</h1>
      <p className="text-slate">{s.legalLead}</p>
      {open ? (
        <section className={`${CARD} p-4`}>
          <LegalForm lang={lang} sellerId={sellerId} legal={data} t={text} />
        </section>
      ) : (
        <>
          <section className={`${CARD} space-y-3 p-4`}>
            <dl className="space-y-3">
              {checked.map(([name, value]) => (
                <div key={name}>
                  <dt className="text-sm text-slate">{name}</dt>
                  <dd className="whitespace-pre-line font-semibold wrap-anywhere">{value}</dd>
                </div>
              ))}
            </dl>
            <p className="text-sm text-slate">{t.apiErrors.application_locked}</p>
          </section>
          <section className={`${CARD} p-4`}>
            <ShopPhoneForm sellerId={sellerId} phone={data.contact_phone} t={text} />
          </section>
        </>
      )}
    </div>
  );
}
