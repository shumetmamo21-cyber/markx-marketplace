import { notFound } from "next/navigation";

import { EmptyState } from "@/components/EmptyState";
import { More } from "@/components/More";
import { PageLink } from "@/components/PageLink";
import { NotAllowed } from "@/components/seller/NotAllowed";
import { allowed } from "@/lib/api/found";
import { serverApi } from "@/lib/api/server";
import { fill, isLocale } from "@/lib/i18n";
import { getMessages } from "@/lib/messages";
import { askedMore } from "@/lib/more";
import { shopTitled } from "@/lib/title";
import { CARD, LINK } from "@/lib/ui";

export const generateMetadata = ({ params }: PageProps<"/[lang]/seller/[sellerId]/wishes">) => shopTitled(params, (t) => t.seller.wishesTitle);

// What buyers asked for when a search found nothing (D-140): the words that staff
// released, and how many asked. The API says nothing else about them.
/** So many at first, and with each "more" (D-193). */
const STEP = 100;

export default async function SellerWishesPage({ params, searchParams }: PageProps<"/[lang]/seller/[sellerId]/wishes">) {
  const { lang, sellerId } = await params;
  if (!isLocale(lang)) notFound();
  const t = await getMessages(lang);
  const many = askedMore((await searchParams).more, STEP);
  const wishes = allowed(await (await serverApi()).GET("/api/v1/seller/{seller_id}/wishes", { params: { path: { seller_id: sellerId }, query: { limit: many + 1 } } }));
  const s = t.seller;
  if (!wishes) return <NotAllowed lang={lang} sellerId={sellerId} t={t} />;
  return (
    <div className="space-y-4">
      <h1 className="text-2xl font-extrabold">{s.wishesTitle}</h1>
      <p className="text-slate">{s.wishesLead}</p>
      {wishes.length === 0 ? <EmptyState title={s.wishesNone} /> : (
        <ul id="wishes" className="space-y-3" data-wishes="">
          {wishes.slice(0, many).map((wish) => (
            <li key={wish.words} className={`${CARD} flex flex-wrap items-center justify-between gap-x-4 gap-y-1 p-4`}>
              <div className="min-w-0">
                <p className="font-bold wrap-anywhere">{wish.words}</p>
                <p className="text-sm text-slate">{fill(s.wishesAsked, { count: wish.asked })}</p>
              </div>
              <PageLink href={`/${lang}/seller/${sellerId}/offers/new?q=${encodeURIComponent(wish.words)}`} className={LINK}>{s.wishesHave}</PageLink>
            </li>
          ))}
        </ul>
      )}
      <More path={`/${lang}/seller/${sellerId}/wishes`} list="wishes" shown={Math.min(wishes.length, many)} many={many} step={STEP} there={wishes.length > many} t={t} />
    </div>
  );
}
