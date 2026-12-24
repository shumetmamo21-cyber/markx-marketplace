import { notFound } from "next/navigation";

import { EmptyState } from "@/components/EmptyState";
import { PageLink } from "@/components/PageLink";
import { Stars } from "@/components/Reviews";
import { NotAllowed } from "@/components/seller/NotAllowed";
import { SellerReplyForm } from "@/components/SellerReplyForm";
import { ShopReply } from "@/components/ShopReply";
import { Mark } from "@/components/StatusBadge";
import { allowed } from "@/lib/api/found";
import { serverApi } from "@/lib/api/server";
import { formatDateTime } from "@/lib/format";
import { isLocale } from "@/lib/i18n";
import { codeLabel } from "@/lib/labels";
import { getMessages } from "@/lib/messages";
import { shopTitled } from "@/lib/title";
import { CARD, LINK } from "@/lib/ui";
import { langOf } from "@/lib/words-lang";

export const generateMetadata = ({ params }: PageProps<"/[lang]/seller/[sellerId]/reviews">) => shopTitled(params, (t) => t.seller.reviewsTitle);

const PER_PAGE = 20;

// The shop's reviews (blueprint S-16): published ones and ones MarkX hid,
// newest first, without the buyer's name or order. A reply form appears where
// the API says the shop may reply (D-072); the shop can never remove one.
export default async function SellerReviewsPage({ params, searchParams }: PageProps<"/[lang]/seller/[sellerId]/reviews">) {
  const { lang, sellerId } = await params;
  if (!isLocale(lang)) notFound();
  const raw = (await searchParams).before;
  const before = (Array.isArray(raw) ? raw[0] : raw) ?? "";
  const t = await getMessages(lang);
  const api = await serverApi();
  const reviews = allowed(await api.GET("/api/v1/seller/{seller_id}/reviews", {
    params: { path: { seller_id: sellerId }, query: { lang, limit: PER_PAGE, before: /^[0-9a-f-]{36}$/.test(before) ? before : undefined } },
  }));
  const s = t.seller;
  if (!reviews) return <NotAllowed lang={lang} sellerId={sellerId} t={t} />;
  const replyText = { seller: t.seller, apiErrors: t.apiErrors };
  return (
    <div className="space-y-4">
      <h1 className="text-2xl font-extrabold">{s.reviewsTitle}</h1>
      <p className="text-slate">{s.reviewsLead}</p>
      {reviews.length === 0 ? <EmptyState title={s.reviewsNone} /> : null}
      <ul className="space-y-3">
        {reviews.map((review) => (
          <li key={review.id} className={`${CARD} space-y-2 p-4`}>
            <div className="flex flex-wrap items-start justify-between gap-2">
              <div className="min-w-0">
                <p className="font-bold"><span lang={langOf(review.title, lang)}>{review.title}</span>{review.variant_label ? ` (${review.variant_label})` : ""}</p>
                <p className="text-sm text-slate">{formatDateTime(review.created_at, lang)}</p>
              </div>
              <Mark>{codeLabel(t, "reviewStatus", review.status)}</Mark>
            </div>
            <p className="flex flex-wrap gap-x-4 text-sm">
              <span>{t.reviews.product} <Stars value={review.product_rating} t={t} /></span>
              <span>{t.reviews.seller} <Stars value={review.seller_rating} t={t} /></span>
            </p>
            {review.body ? <p className="whitespace-pre-line break-words">{review.body}</p> : null}
            {review.can_reply ? (
              <SellerReplyForm sellerId={sellerId} reviewId={review.id} current={review.seller_reply} t={replyText} />
            ) : review.seller_reply ? (
              <ShopReply label={s.replyLabel} words={review.seller_reply} />
            ) : (
              <p className="text-sm text-slate">{s.replyHint}</p>
            )}
          </li>
        ))}
      </ul>
      {reviews.length === PER_PAGE ? (
        <p><PageLink href={`/${lang}/seller/${sellerId}/reviews?before=${reviews[reviews.length - 1]?.id}`} className={LINK}>{s.olderReviews}</PageLink></p>
      ) : null}
    </div>
  );
}
