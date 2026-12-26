import { headers } from "next/headers";
import { notFound, redirect } from "next/navigation";

import { EmptyState } from "@/components/EmptyState";
import { OpeningScreen } from "@/components/OpeningScreen";
import { NotLoaded } from "@/components/NotLoaded";
import { OwedBills } from "@/components/OwedBills";
import { PageLink } from "@/components/PageLink";
import { RecoveryWarning } from "@/components/RecoveryWarning";
import { AskForRules } from "@/components/seller/AskForRules";
import { OldDrafts } from "@/components/seller/OldDrafts";
import { SellerHeader } from "@/components/seller/SellerHeader";
import { SellerNav } from "@/components/seller/SellerNav";
import { tried } from "@/lib/api/found";
import { serverApi } from "@/lib/api/server";
import { fill, isLocale } from "@/lib/i18n";
import { getMessages } from "@/lib/messages";
import { getSignedIn } from "@/lib/session";
import { SHOP_PLACE_HEADER, shopNext } from "@/lib/shop-next";
import { openShop } from "@/lib/shops";
import { BUTTON, BUTTON_QUIET, HEADING } from "@/lib/ui";

import { sellerMenu } from "./menu";

// The seller centre's own frame (blueprint I.4, D-124): the shop's dark green
// bar with the name of the shop, its screens beside the page from a tablet on
// and at the bottom of a phone. Whether this person may act for this shop is
// the API's decision on every call (require_seller); this check only spares a
// non-member a screen of refusals.
export default async function SellerLayout({ children, params }: LayoutProps<"/[lang]/seller/[sellerId]">) {
  const { lang, sellerId } = await params;
  if (!isLocale(lang)) notFound();
  const me = await getSignedIn();
  // The button of an email or of a message in Telegram leads on to its order (D-166).
  if (!me) redirect(`/${lang}/sign-in?next=${encodeURIComponent(shopNext((await headers()).get(SHOP_PLACE_HEADER), lang))}`);
  const t = await getMessages(lang);
  const membership = me.sellers.find((s) => s.seller_id === sellerId);
  if (!membership) {
    return (
      <>
        <SellerHeader lang={lang} name={t.seller.title} t={t} />
        <main id="main" className="mx-auto max-w-md px-4 py-10">
          <h1 className="sr-only">{t.seller.title}</h1>
          <EmptyState title={t.seller.notMember}>
            <PageLink href={`/${lang}/seller`} className={BUTTON}>{t.seller.title}</PageLink>
          </EmptyState>
        </main>
      </>
    );
  }
  if (membership.status === "closed") {
    // The API opens nothing of it any more. An application MarkX refused says
    // why (D-083); either way its owner may open another shop (D-118).
    const refused = membership.review_state === "rejected";
    // Its bills stay (D-131): what is still to pay stands here, where the
    // message about a bill leads.
    const { data } = await tried((await serverApi()).GET("/api/v1/seller/owed", {}));
    const bills = (data?.bills ?? []).filter((bill) => bill.seller_id === sellerId);
    return (
      <>
        <SellerHeader lang={lang} name={membership.trade_name} t={t} />
        <main id="main" className="mx-auto max-w-md px-4 py-10">
          <EmptyState as="h1" title={refused ? t.notifications.seller_application_rejected : t.apiErrors.seller_closed} lead={refused && membership.review_note ? fill(t.seller.reviewNote, { note: membership.review_note }) : undefined}>
            {openShop(me.sellers) ? null : <PageLink href={`/${lang}/seller`} className={BUTTON}>{t.account.becomeSeller}</PageLink>}
            <PageLink href={`/${lang}/help`} className={BUTTON_QUIET}>{t.menu.help}</PageLink>
          </EmptyState>
          {!data ? <NotLoaded t={t} /> : bills.length ? (
            <div className="space-y-3">
              <h2 className={HEADING}>{t.seller.owesClosed}</h2>
              <OwedBills owed={{ ...data, bills }} lang={lang} t={{ seller: t.seller }} />
            </div>
          ) : null}
        </main>
      </>
    );
  }
  const items = sellerMenu(lang, sellerId, membership, t);
  const asked = membership.role === "owner" ? await AskForRules({ sellerId, selling: membership.status === "active", lang, t }) : null;
  return (
    <div className="flex min-h-dvh flex-col">
      <SellerHeader lang={lang} name={membership.trade_name} home={`/${lang}/seller/${sellerId}`} t={t} />
      <RecoveryWarning pending={me.recovery_pending} lang={lang} t={t.account} />
      <div className="mx-auto w-full max-w-6xl flex-1 px-4 md:grid md:grid-cols-[12rem_minmax(0,1fr)] md:gap-6 lg:grid-cols-[14rem_minmax(0,1fr)] lg:gap-8">
        <SellerNav items={items} label={t.seller.title} more={t.seller.navMore} place="side" />
        <main id="main" className="min-w-0 pt-4 pb-24 md:py-6">
          {asked}
          {children}
        </main>
      </div>
      <SellerNav items={items} label={t.seller.title} more={t.seller.navMore} place="bar" />
      <OpeningScreen label={t.nav.opening} place="seller" />
      <OldDrafts />
    </div>
  );
}
