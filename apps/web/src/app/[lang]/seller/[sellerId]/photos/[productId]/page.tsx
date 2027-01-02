import { notFound } from "next/navigation";

import { Icon } from "@/components/Icon";
import { Notices } from "@/components/Notices";
import { PageLink } from "@/components/PageLink";
import { PhotoUpload } from "@/components/PhotoUpload";
import { NotAllowed } from "@/components/seller/NotAllowed";
import { Naming } from "@/components/ShopWords";
import { Mark } from "@/components/StatusBadge";
import { WithdrawPhotoButton } from "@/components/WithdrawPhotoButton";
import { allowed } from "@/lib/api/found";
import { serverApi } from "@/lib/api/server";
import { formatDateTime } from "@/lib/format";
import { fill, isLocale } from "@/lib/i18n";
import { BACK } from "@/lib/icons";
import { codeLabel } from "@/lib/labels";
import { getMessages } from "@/lib/messages";
import { STORE_ERRORS, withErrors } from "@/lib/page-errors";
import { shopRefuses } from "@/lib/session";
import { shopTitled } from "@/lib/title";
import { CARD, HEADING, LINK } from "@/lib/ui";

export const generateMetadata = ({ params }: PageProps<"/[lang]/seller/[sellerId]/photos/[productId]">) => shopTitled(params, (t) => t.seller.photosLink);

// The shop's own photos of one product it sells (blueprint D.5, S-06): every
// photo in every state, an upload, and a way to take one down. The API
// decides who may add, how many, and of what (D-062).
export default async function SellerPhotosPage({ params }: PageProps<"/[lang]/seller/[sellerId]/photos/[productId]">) {
  const { lang, sellerId, productId } = await params;
  if (!isLocale(lang) || !/^[0-9a-f-]{36}$/.test(productId)) notFound();
  const t = await getMessages(lang);
  const api = await serverApi();
  const [photos, offers] = await Promise.all([
    api.GET("/api/v1/seller/{seller_id}/products/{product_id}/photos", { params: { path: { seller_id: sellerId, product_id: productId } } }),
    api.GET("/api/v1/seller/{seller_id}/offers", { params: { path: { seller_id: sellerId }, query: { lang } } }),
  ]);
  const s = t.seller;
  const list = allowed(photos);
  const own = allowed(offers);
  if (!list || !own) return <NotAllowed lang={lang} sellerId={sellerId} t={t} />;
  const name = own.find((offer) => offer.product_id === productId)?.product_name ?? "";
  // A shop that is not active may take a photo down, and adds none.
  const adds = !(await shopRefuses(sellerId, "manage_offers", true));
  // The words of its two forms, and the refusals that they can meet: no others, or this page is too heavy (D-084).
  const { photoWithdraw, photoWithdrawAsk, photoWithdrawYes, photoWithdrawNo, photoWithdrawn } = s;
  const text = { seller: { photoWithdraw, photoWithdrawAsk, photoWithdrawYes, photoWithdrawNo, photoWithdrawn }, apiErrors: withErrors(t, STORE_ERRORS).apiErrors };
  return (
    <div className="space-y-4">
      <p><PageLink href={`/${lang}/seller/${sellerId}/offers`} className={LINK}><Icon d={BACK} className="h-4 w-4" />{s.photoBack}</PageLink></p>
      <h1 className="text-2xl font-extrabold"><Naming words={s.photosTitle} at="product" page={lang}>{name}</Naming></h1>
      <Notices head={<p className="text-slate">{s.photosLead}</p>}>
        {list.length === 0 ? <p>{s.photosNone}</p> : null}
        <ul className="grid gap-3 sm:grid-cols-2">
          {list.map((photo) => (
            <li key={photo.id} className={`${CARD} space-y-2 p-4`}>
              {photo.thumb_url ? (
                <a href={photo.main_url ?? photo.thumb_url} className="flex h-40 items-center justify-center overflow-hidden rounded-card bg-mint">
                  {/* eslint-disable-next-line @next/next/no-img-element -- a thumbnail within 320 px and 30 KB (D-062) */}
                  <img src={photo.thumb_url} alt={fill(s.photoAlt, { product: name })} loading="lazy" className="h-full w-full object-contain" />
                </a>
              ) : null}
              <p className="flex flex-wrap items-center justify-between gap-2 text-sm">
                <Mark>{codeLabel(t, "imageStatus", photo.status)}</Mark>
                <span className="text-slate">{formatDateTime(photo.created_at, lang)}</span>
              </p>
              {photo.status === "removed" && photo.removed_reason ? <p className="text-sm text-clay">{fill(s.photoRemoved, { reason: photo.removed_reason })}</p> : null}
              {photo.status === "failed" && photo.failure_reason ? <p className="text-sm text-clay">{fill(s.photoFailed, { reason: photo.failure_reason })}</p> : null}
              {photo.status !== "removed" ? <WithdrawPhotoButton sellerId={sellerId} imageId={photo.id} asks={!adds} t={text} /> : null}
            </li>
          ))}
        </ul>
        <section aria-labelledby="add-photo" className={`${CARD} space-y-2 p-4`}>
          <h2 id="add-photo" className={HEADING}>{s.photoAdd}</h2>
          {/* Its last words go once another photo has been taken down (`key`). */}
          {!adds ? <p>{s.photosOnlyDown}</p> : <PhotoUpload key={list.filter((photo) => photo.status === "removed").length} path={`/api/v1/seller/${sellerId}/products/${productId}/photos`} label={s.photoChoose} send={s.photoUpload} sent={s.photoReceived} t={text} />}
        </section>
      </Notices>
    </div>
  );
}
