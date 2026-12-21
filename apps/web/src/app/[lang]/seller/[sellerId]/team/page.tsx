import type { Metadata } from "next";
import { notFound } from "next/navigation";

import { InvitationLink } from "@/components/InvitationLink";
import { AddMemberForm, RemoveMemberButton } from "@/components/seller/SellerForms";
import { serverApi } from "@/lib/api/server";
import { isLocale } from "@/lib/i18n";
import { codeLabel } from "@/lib/labels";
import { getMessages } from "@/lib/messages";
import { getMe } from "@/lib/session";

export const metadata: Metadata = { robots: { index: false } };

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
  const [{ data, response }, me] = await Promise.all([
    api.GET("/api/v1/seller/{seller_id}/members", { params: { path: { seller_id: sellerId } } }),
    getMe(),
  ]);
  if (response.status === 403) return <p role="alert">{t.apiErrors.permission_denied}</p>;
  const s = t.seller;
  const text = { seller: t.seller, apiErrors: t.apiErrors };
  const shop = me?.sellers.find((mine) => mine.seller_id === sellerId);
  const waiting = shop !== undefined && shop.review_state !== "approved";
  return (
    <div className="mx-auto max-w-2xl space-y-4">
      <h1 className="text-2xl font-extrabold">{s.teamTitle}</h1>
      <p className="text-slate">{s.teamLead}</p>
      <ul className="space-y-2">
        {(data ?? []).map((member) => (
          <li key={member.id} className="space-y-2 rounded-card border border-line bg-white p-3">
            <p className="flex flex-wrap items-center justify-between gap-2">
              <span>
                <span className="block font-semibold">{member.name ?? member.phone}{member.user_id === me?.id ? ` · ${s.memberYou}` : ""}</span>
                {/* An account made with an email address may have no number yet (D-119). */}
                {member.phone ? <span className="block text-sm text-slate">{member.phone}</span> : null}
              </span>
              <span className="rounded-full border border-line px-3 py-1 text-sm font-semibold">{codeLabel(t, "sellerRole", member.role)}</span>
            </p>
            {member.can_invite ? <InvitationLink target={{ kind: "member", sellerId, memberId: member.id }} lang={lang} t={{ invitation: t.invitation, apiErrors: t.apiErrors }} /> : null}
            {member.role !== "owner" ? <RemoveMemberButton sellerId={sellerId} memberId={member.id} t={text} /> : null}
          </li>
        ))}
      </ul>
      <section className="space-y-3 rounded-card border border-line bg-white p-4">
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
