import { notFound, redirect } from "next/navigation";

import { EmptyState } from "@/components/EmptyState";
import { FoldTitle } from "@/components/Fold";
import { NotForStaff } from "@/components/NotForStaff";
import { Notices } from "@/components/Notices";
import { OrderTabs } from "@/components/OrderTabs";
import { PageLink } from "@/components/PageLink";
import { ProductThumb } from "@/components/ProductThumb";
import { ReviewForm } from "@/components/ReviewForm";
import { Stars } from "@/components/Reviews";
import { ShopReply } from "@/components/ShopReply";
import { Mark } from "@/components/StatusBadge";
import { found } from "@/lib/api/found";
import { serverApi } from "@/lib/api/server";
import { formatDateTime } from "@/lib/format";
import { fill, isLocale } from "@/lib/i18n";
import { codeLabel } from "@/lib/labels";
import { isLite } from "@/lib/lite-server";
import { getMessages } from "@/lib/messages";
import { reviewErrors } from "@/lib/review-words";
import { getSignedIn } from "@/lib/session";
import { titled } from "@/lib/title";
import { BUTTON, CARD, HEADING, LINK } from "@/lib/ui";
import { langOf } from "@/lib/words-lang";

export const generateMetadata = ({ params }: PageProps<"/[lang]/reviews">) => titled(params, (t) => t.reviews.mine);

// The third view of the buyer's orders (blueprint C-18, D-124): what is
// waiting to be rated, and what they wrote, with what MarkX and the shop did
// with it. Forms appear only where the API says the buyer may act (D-072); it
// checks again.
export default async function MyReviewsPage({ params }: PageProps<"/[lang]/reviews">) {
  const { lang } = await params;
  if (!isLocale(lang)) notFound();
  if (!(await getSignedIn())) redirect(`/${lang}/sign-in?next=/${lang}/reviews`);
  const [t, lite] = await Promise.all([getMessages(lang), isLite()]);
  const api = await serverApi();
  const [pending, mine, onTheWay] = await Promise.all([
    api.GET("/api/v1/me/reviews/pending", { params: { query: { lang } } }),
    api.GET("/api/v1/me/reviews", { params: { query: { lang } } }),
    api.GET("/api/v1/me/orders/count", {}),
  ]);
  if (pending.response.status === 403) return <NotForStaff lang={lang} t={t} />;
  const r = t.reviews;
  const formText = { reviews: t.reviews, apiErrors: reviewErrors(t) };
  const waiting = found(pending);
  const written = found(mine);

  return (
    <div className="mx-auto max-w-3xl space-y-4">
      <h1 className="text-2xl font-extrabold">{t.orders.title}</h1>
      <OrderTabs lang={lang} here="to_review" toReceive={onTheWay.data?.to_receive} toReview={waiting.length} t={t} />

      <section aria-labelledby="pending" className="space-y-3">
        <h2 id="pending" className={HEADING}>{r.pendingTitle}</h2>
        {/* The notice that a review is saved stays after the last one is written. */}
        <Notices>
          {waiting.length === 0 ? (
            <EmptyState title={r.pendingNone}>
              <PageLink href={`/${lang}`} className={BUTTON}>{t.cart.browse}</PageLink>
            </EmptyState>
          ) : (
            <ul className="space-y-3">
              {waiting.map((item, index) => (
                <li key={item.order_item_id} className={`${CARD} px-4 pb-2 pt-4`}>
                  <div className="flex flex-wrap items-start gap-3">
                    <ProductThumb url={item.thumb_url} lite={lite} size={64} />
                    <div className="min-w-0 flex-1 basis-40">
                      <p className="font-bold"><span lang={langOf(item.title, lang)}>{item.title}</span>{item.variant_label ? ` (${item.variant_label})` : ""}</p>
                      <p className="text-sm text-slate">{fill(r.rateBy, { date: formatDateTime(item.review_until, lang) })}</p>
                      <PageLink href={`/${lang}/orders/${item.order_id}`} className={`${LINK} text-sm`}>{fill(r.order, { code: item.order_code })}</PageLink>
                    </div>
                  </div>
                  {/* The first is open: once it is sent and gone, the next one opens. */}
                  <details open={index === 0}>
                    <FoldTitle className="text-highland">{r.rate}</FoldTitle>
                    <div className="pb-2 pt-1"><ReviewForm target={{ kind: "write", orderId: item.order_id, itemId: item.order_item_id }} t={formText} /></div>
                  </details>
                </li>
              ))}
            </ul>
          )}
        </Notices>
      </section>

      <section aria-labelledby="mine" className="space-y-3">
        <h2 id="mine" className={HEADING}>{r.mine}</h2>
        {written.length === 0 ? <p className="text-slate">{r.empty}</p> : null}
        <ul className="space-y-3">
          {written.map((review) => (
            <li key={review.id} className={`${CARD} space-y-2 p-4`}>
              <div className="flex flex-wrap items-start justify-between gap-2">
                <div className="min-w-0">
                  <p className="font-bold"><span lang={langOf(review.title, lang)}>{review.title}</span>{review.variant_label ? ` (${review.variant_label})` : ""}</p>
                  {review.order_id && review.order_code ? (
                    <PageLink href={`/${lang}/orders/${review.order_id}`} className={`${LINK} text-sm`}>{fill(r.order, { code: review.order_code })}</PageLink>
                  ) : null}
                </div>
                <Mark>{codeLabel(t, "reviewStatus", review.status)}</Mark>
              </div>
              <p className="flex flex-wrap gap-x-4 text-sm">
                <span>{r.product} <Stars value={review.product_rating} t={t} /></span>
                <span>{r.seller} <Stars value={review.seller_rating} t={t} /></span>
              </p>
              {review.body ? <p className="whitespace-pre-line break-words">{review.body}</p> : null}
              {review.status === "held" ? <p className="text-sm text-slate">{r.heldNote}</p> : null}
              {review.status === "hidden" ? <p className="text-sm font-semibold text-clay">{fill(r.hiddenNote, { reason: review.moderation_reason ?? "" })}</p> : null}
              {review.seller_reply ? (
                <ShopReply label={r.reply} words={review.seller_reply} />
              ) : null}
              {review.can_edit ? (
                <details>
                  <FoldTitle className="text-highland">{r.edit}</FoldTitle>
                  <ReviewForm
                    target={{ kind: "edit", reviewId: review.id, productRating: review.product_rating, sellerRating: review.seller_rating, body: review.body }}
                    t={formText}
                  />
                </details>
              ) : null}
            </li>
          ))}
        </ul>
      </section>
    </div>
  );
}
