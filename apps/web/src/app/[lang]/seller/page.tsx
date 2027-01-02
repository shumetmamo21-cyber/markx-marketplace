import { notFound, redirect } from "next/navigation";

import { OwedBills } from "@/components/OwedBills";
import { PageLink } from "@/components/PageLink";
import { ApplicationForm } from "@/components/seller/ShopForms";
import { SellerHeader } from "@/components/seller/SellerHeader";
import { found } from "@/lib/api/found";
import { serverApi } from "@/lib/api/server";
import { isLocale } from "@/lib/i18n";
import { getMessages } from "@/lib/messages";
import { publishedRules } from "@/lib/published-rules";
import { getSignedIn } from "@/lib/session";
import { openShop } from "@/lib/shops";
import { titled } from "@/lib/title";
import { CARD, LINK } from "@/lib/ui";
import { firstSigns } from "@/lib/words-lang";
import { finderWords } from "@/lib/place-words";
import { applicationSellerWords } from "@/lib/shop-form-words";

import { sellerLanding, sellerMenu } from "./[sellerId]/menu";

export const generateMetadata = ({ params }: PageProps<"/[lang]/seller">) => titled(params, (t) => t.seller.title);

// The seller dashboard opens on the orders that need an answer (I.4), or on
// the first screen this member's role may open. Someone without a shop sees
// the application form if the API says they may apply (anyone signed in
// since the founder's decision of 9 December 2026, D-118), otherwise, while
// staff keep invitations switched on, how to get an invitation.
// `sell`: what somebody looked for and nobody sells (D-169); a shop comes to its form for it.
export default async function SellerEntry({ params, searchParams }: PageProps<"/[lang]/seller">) {
  const { lang } = await params;
  if (!isLocale(lang)) notFound();
  const words = (await searchParams).sell;
  const sell = typeof words === "string" && words.trim() ? `sell=${encodeURIComponent(firstSigns(words.trim(), 100))}` : "";
  const me = await getSignedIn();
  if (!me) redirect(`/${lang}/sign-in?next=${sell ? encodeURIComponent(`/${lang}/seller?${sell}`) : `/${lang}/seller`}`);
  const t = await getMessages(lang);
  const first = openShop(me.sellers);
  // A shop still applied for has no work yet: its overview says how the
  // application stands, and what MarkX asks for.
  if (first?.status === "applied") redirect(`/${lang}/seller/${first.seller_id}`);
  if (first && sell && first.capabilities.includes("manage_offers")) redirect(`/${lang}/seller/${first.seller_id}/listings/new?${sell}`);
  // Just approved: its first steps, and not a list of orders with nothing in it (D-211).
  if (first?.capabilities.includes("edit_store") && first.capabilities.includes("handle_orders")) {
    const shop = await serverApi();
    const path = { seller_id: first.seller_id };
    const [steps, orders] = await Promise.all([
      shop.GET("/api/v1/seller/{seller_id}/first-steps", { params: { path } }),
      shop.GET("/api/v1/seller/{seller_id}/orders", { params: { path, query: { limit: 1 } } }),
    ]);
    if (steps.data?.some((step) => !step.done) && orders.data && !(orders.data as unknown[]).length) redirect(`/${lang}/seller/${first.seller_id}#first-steps`);
  }
  if (first) redirect(sellerLanding(sellerMenu(lang, first.seller_id, first, t), first.seller_id) ?? `/${lang}`);
  const api = await serverApi();
  const eligibility = found(await api.GET("/api/v1/seller/eligibility", {}));
  const owed = eligibility.owes ? found(await api.GET("/api/v1/seller/owed", {})) : null;
  const s = t.seller;
  // The terms for shops, once the founder has published them (D-153).
  const terms = (await publishedRules()).find((rule) => rule.kind === "shops" && rule.holds);
  return (
    <>
      <SellerHeader lang={lang} name={s.title} t={t} />
      <main id="main" className="mx-auto max-w-xl space-y-4 px-4 py-6 md:py-10">
        {owed ? (
          // A bill of an earlier shop comes first (D-131): which one, and how to pay.
          <>
            <h1 className="text-2xl font-extrabold">{s.owesTitle}</h1>
            <p>{s.owesLead}</p>
            <OwedBills owed={owed} lang={lang} t={t} />
            <p className="text-slate">{s.owesThen}</p>
          </>
        ) : eligibility.may_apply ? (
          <>
            <h1 className="text-2xl font-extrabold">{s.applyTitle}</h1>
            <p className="text-slate">{s.applyLead}</p>
            <PageLink href={`/${lang}/selling`} className={LINK}>{t.guide.title}</PageLink>
            <div className={`${CARD} p-4`}>
              <ApplicationForm lang={lang} who={me.id} individualEnabled={eligibility.individual_enabled} t={{ seller: applicationSellerWords(t), apiErrors: t.apiErrors, applying: { kept: t.applying.kept }, town: finderWords(t.town) }} kinds={t.labels.sellerKind} rules={terms ? { version: terms.version, read: t.rules.applyRead, accept: t.rules.applyAccept } : null} />
            </div>
          </>
        ) : (
          <>
            <h1 className="text-2xl font-extrabold">{s.title}</h1>
            <p>{s.notSeller}</p>
            <p className="text-slate">{s.notInvited}</p>
            <PageLink href={`/${lang}/selling`} className={LINK}>{t.guide.title}</PageLink>
          </>
        )}
        <PageLink href={`/${lang}`} className={LINK}>{s.exit}</PageLink>
      </main>
    </>
  );
}
