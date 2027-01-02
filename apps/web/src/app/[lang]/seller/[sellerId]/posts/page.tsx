import { notFound } from "next/navigation";

import { atMostAtFirst } from "@/components/NewBuyers";
import { Note } from "@/components/Note";
import { PageLink } from "@/components/PageLink";
import { NotAllowed } from "@/components/seller/NotAllowed";
import { PostDrafts } from "@/components/seller/PostDrafts";
import { allowed, found } from "@/lib/api/found";
import { serverApi } from "@/lib/api/server";
import { flattenCategories } from "@/lib/categories";
import { fill, isLocale } from "@/lib/i18n";
import { listingErrors } from "@/lib/listing-errors";
import { getMessages } from "@/lib/messages";
import { formatPrice } from "@/lib/price";
import { goesWords } from "@/lib/place-words";
import { shopTitled } from "@/lib/title";
import { BUTTON_QUIET, CARD, HEADING, LINK } from "@/lib/ui";

export const generateMetadata = ({ params }: PageProps<"/[lang]/seller/[sellerId]/posts">) => shopTitled(params, (t) => t.posts.title);

// A shop's own posts become its goods (D-210): how they get here, and all drafts.
export default async function PostsPage({ params }: PageProps<"/[lang]/seller/[sellerId]/posts">) {
  const { lang, sellerId } = await params;
  if (!isLocale(lang)) notFound();
  const t = await getMessages(lang);
  const api = await serverApi();
  const path = { seller_id: sellerId };
  const [drafts, tree, sends, most] = await Promise.all([
    api.GET("/api/v1/seller/{seller_id}/posts", { params: { path } }),
    api.GET("/api/v1/catalog/categories", { params: { query: { lang } } }),
    api.GET("/api/v1/seller/{seller_id}/delivery", { params: { path } }),
    atMostAtFirst(),
  ]);
  const start = allowed(drafts);
  if (!start) return <NotAllowed lang={lang} sellerId={sellerId} t={t} />;
  const p = t.posts;
  // Thirty go up at once, and nobody would read it on the page of one of them (D-212).
  const dear = most === null ? [] : start.drafts.filter((one) => (one.price_santim ?? 0) >= most.most);
  const never = dear.filter((one) => (one.price_santim ?? 0) >= most!.more);
  const above = [[dear.filter((one) => !never.includes(one)), p.dear], [never, p.dearNever]] as const;
  return (
    <div className="max-w-2xl space-y-4">
      <h1 className="text-2xl font-extrabold">{p.title}</h1>
      <p className="text-slate">{p.lead}</p>
      {dear.length ? (
        <Note data-above-new-buyers="" className="space-y-2">
          {above.map(([which, words]) => which.length ? <p key={words}>{fill(words, { amount: formatPrice(most!.most, lang), more: formatPrice(most!.more, lang), titles: which.map((one) => one.title).join(" · ") })}</p> : null)}
        </Note>
      ) : null}
      {start.counts.all ? <PostDrafts lang={lang} sellerId={sellerId} start={start} categories={flattenCategories(found(tree)).map((c) => ({ id: c.id, label: c.label }))} said={found(sends)} t={{ posts: p, condition: t.condition, sizes: t.sizes, apiErrors: listingErrors(t), sending: goesWords(t.sending), units: t.units, soldBy: t.listings.soldBy }} /> : null}
      <section aria-labelledby="how" className={`${CARD} space-y-3 p-4`}>
        <h2 id="how" className={HEADING}>{p.howTitle}</h2>
        {start.bot ? (
          <>
            <ol className="list-decimal space-y-1 pl-5">
              <li>{p.how1}</li>
              <li>{fill(p.how2, { bot: start.bot })}</li>
              <li>{p.how3}</li>
            </ol>
            <a href={`https://t.me/${start.bot}`} target="_blank" rel="noopener noreferrer" className={BUTTON_QUIET}>{p.toBot}</a>
          </>
        ) : <p>{p.noBot}</p>}
        <p><PageLink href={`/${lang}/seller/${sellerId}/listings/new`} className={LINK}>{p.paste}</PageLink></p>
      </section>
    </div>
  );
}
