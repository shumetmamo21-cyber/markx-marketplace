import { notFound } from "next/navigation";

import { NotAllowed } from "@/components/seller/NotAllowed";
import { AddMemberForm } from "@/components/seller/SellerForms";
import { TeamList } from "@/components/seller/TeamList";
import { allowed } from "@/lib/api/found";
import { serverApi } from "@/lib/api/server";
import { isLocale } from "@/lib/i18n";
import { getMessages } from "@/lib/messages";
import { getMe } from "@/lib/session";
import { shopTitled } from "@/lib/title";
import { CARD } from "@/lib/ui";

export const generateMetadata = ({ params }: PageProps<"/[lang]/seller/[sellerId]/team">) => shopTitled(params, (t) => t.seller.teamTitle);

// The shop's team (blueprint C.2, C.3). The API decides which roles may be
// given today (role_not_available), seats, and who may be removed (never the
// owner); the page lists the roles the API's schema knows and says its answer.
// A phone number never connects Telegram to an existing account (F-36, D-121):
// for someone added by number who has never signed in, the API says an
// invitation link may be made (`can_invite`), and the page offers it. A shop
// adds people once MarkX has approved it (P-121-12): until then the page says
// so instead of showing a form the API would refuse.
export default async function SellerTeamPage({ params }: PageProps<"/[lang]/seller/[sellerId]/team">) {
  const { lang, sellerId } = await params;
  if (!isLocale(lang)) notFound();
  const t = await getMessages(lang);
  const api = await serverApi();
  const [answer, me] = await Promise.all([
    api.GET("/api/v1/seller/{seller_id}/members", { params: { path: { seller_id: sellerId } } }),
    getMe(),
  ]);
  const members = allowed(answer);
  if (!members) return <NotAllowed lang={lang} sellerId={sellerId} t={t} />;
  const s = t.seller;
  const text = { seller: t.seller, apiErrors: t.apiErrors };
  const shop = me?.sellers.find((mine) => mine.seller_id === sellerId);
  const waiting = shop !== undefined && shop.review_state !== "approved";
  return (
    <div className="max-w-2xl space-y-4">
      <h1 className="text-2xl font-extrabold">{s.teamTitle}</h1>
      <p className="text-slate">{s.teamLead}</p>
      <TeamList sellerId={sellerId} shop={shop?.trade_name ?? ""} members={members} myId={me?.id ?? ""} lang={lang} t={{ ...text, invitation: t.invitation, labels: t.labels }} />
      <section className={`${CARD} space-y-3 p-4`}>
        {waiting ? <p data-team-after-approval="">{t.apiErrors.member_needs_approved_shop}</p> : (
          <>
            <p className="text-sm text-slate">{s.memberEmailNote}</p>
            <AddMemberForm sellerId={sellerId} t={text} roles={t.labels.sellerRole} />
          </>
        )}
      </section>
    </div>
  );
}
