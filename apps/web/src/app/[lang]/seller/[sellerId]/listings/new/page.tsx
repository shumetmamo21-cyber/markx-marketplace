import { notFound } from "next/navigation";

import { Icon } from "@/components/Icon";
import { PageLink } from "@/components/PageLink";
import { ListingForm } from "@/components/seller/ListingForm";
import { NotAllowed } from "@/components/seller/NotAllowed";
import { pasteWords } from "@/lib/posts";
import { Naming } from "@/components/ShopWords";
import { found } from "@/lib/api/found";
import { serverApi } from "@/lib/api/server";
import { flattenCategories } from "@/lib/categories";
import { isLocale } from "@/lib/i18n";
import { BACK } from "@/lib/icons";
import { listingErrors } from "@/lib/listing-errors";
import { startLike, startNamed } from "@/lib/listing";
import { getMessages } from "@/lib/messages";
import { listingRules } from "@/lib/rules";
import { shopRefuses } from "@/lib/session";
import { shopTitled } from "@/lib/title";
import { LINK } from "@/lib/ui";
import { listingDigitalWords } from "@/lib/offer-words";
import { goesWords } from "@/lib/place-words";

export const generateMetadata = ({ params }: PageProps<"/[lang]/seller/[sellerId]/listings/new">) => shopTitled(params, (t) => t.listings.new);

// List anything legal from a phone (D-114): the list of things never sold
// is part of the form, before the button.
export default async function NewListingPage({ params, searchParams }: PageProps<"/[lang]/seller/[sellerId]/listings/new">) {
  const { lang, sellerId } = await params;
  const { like: asked, sell } = await searchParams;
  if (!isLocale(lang)) notFound();
  const t = await getMessages(lang);
  const refused = await shopRefuses(sellerId, "manage_offers", true);
  if (refused) return <NotAllowed lang={lang} sellerId={sellerId} t={t} why={refused} />;
  const api = await serverApi();
  // Another like one of the shop's own (D-147); without it when that one is not there.
  const like = typeof asked === "string" && /^[0-9a-f-]{36}$/.test(asked) ? asked : null;
  const [tree, rules, sends, model] = await Promise.all([
    api.GET("/api/v1/catalog/categories", { params: { query: { lang } } }),
    api.GET("/api/v1/help", {}),
    api.GET("/api/v1/seller/{seller_id}/delivery", { params: { path: { seller_id: sellerId } } }),
    like ? api.GET("/api/v1/seller/{seller_id}/listings/{product_id}", { params: { path: { seller_id: sellerId, product_id: like }, query: { lang } } }) : null,
  ]);
  const listing = model?.data;
  const l = listingRules(t.listings, rules.data);
  return (
    <div className="max-w-2xl space-y-4">
      <p><PageLink href={`/${lang}/seller/${sellerId}/listings`} className={LINK}><Icon d={BACK} className="h-4 w-4" />{l.title}</PageLink></p>
      <h1 className="text-2xl font-extrabold">{l.new}</h1>
      <p className="text-slate">{listing ? <Naming words={l.likeLead} at="title" page={lang}>{listing.title}</Naming> : l.newLead}</p>
      {/* The first step says it, and led past it (D-212). */}
      {listing || !t.posts.many ? null : <p data-to-posts="">{t.posts.many} <PageLink href={`/${lang}/seller/${sellerId}/posts`} className={LINK}>{t.posts.title}</PageLink></p>}
      <ListingForm
        key={listing?.product_id ?? "new"}
        lang={lang}
        sellerId={sellerId}
        like={listing?.product_id ?? null}
        start={listing ? startLike(listing, lang) : typeof sell === "string" ? startNamed(sell) : undefined}
        said={found(sends)}
        photosAtMost={rules.data?.photos_at_most}
        categories={flattenCategories(found(tree)).map((c) => ({ id: c.id, label: c.label }))}
        t={{ listings: l, banned: t.banned, condition: t.condition, sizes: t.sizes, posts: pasteWords(t.posts), apiErrors: listingErrors(t), digital: listingDigitalWords(t.digital), units: t.units, sending: goesWords(t.sending) }}
      />
    </div>
  );
}
