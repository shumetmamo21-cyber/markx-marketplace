import { notFound } from "next/navigation";

import { NotAllowed } from "@/components/seller/NotAllowed";
import { TeamList } from "@/components/seller/TeamList";
import { TeamInvitations } from "@/components/TeamInvitations";
import { allowed } from "@/lib/api/found";
import { serverApi } from "@/lib/api/server";
import { askWords } from "@/lib/ask-again";
import { apiErrorText, isLocale } from "@/lib/i18n";
import { getMessages } from "@/lib/messages";
import { getMe } from "@/lib/session";
import { teamErrors, teamListWords } from "@/lib/team-words";
import { shopTitled } from "@/lib/title";

export const generateMetadata = ({ params }: PageProps<"/[lang]/seller/[sellerId]/team">) => shopTitled(params, (t) => t.seller.teamTitle);

// The shop's team (blueprint C.2, C.3). Nobody joins it by a typed phone
// number (F-37, D-127): the owner or a manager makes a link for a role, the
// person accepts it with their own account, and whoever made it confirms. The
// API says what it would refuse (a shop not approved yet, an individual
// seller, no free place) and which roles can be given today, and the page
// offers nothing else. For someone added by a typed number before that who
// has never signed in, an invitation link of the old kind may still be made
// (`can_invite`; F-36, D-121). Who may be removed is the API's rule too (never
// the owner).
export default async function SellerTeamPage({ params }: PageProps<"/[lang]/seller/[sellerId]/team">) {
  const { lang, sellerId } = await params;
  if (!isLocale(lang)) notFound();
  const t = await getMessages(lang);
  const api = await serverApi();
  const path = { params: { path: { seller_id: sellerId } } };
  const [answer, places, me] = await Promise.all([
    api.GET("/api/v1/seller/{seller_id}/members", path),
    api.GET("/api/v1/seller/{seller_id}/invitations", path),
    getMe(),
  ]);
  const members = allowed(answer);
  const room = allowed(places);
  if (!members || !room) return <NotAllowed lang={lang} sellerId={sellerId} t={t} />;
  const s = t.seller;
  const apiErrors = teamErrors(t);
  // Whoever lets somebody in shows once more who they are, in the page or by a new sign-in that
  // leads back to this part of it (D-190).
  const asks = askWords(t, "team");
  const signIn = (part: string) => `/${lang}/sign-in?next=${encodeURIComponent(`/${lang}/seller/${sellerId}/team${part}`)}`;
  const shop = me?.sellers.find((mine) => mine.seller_id === sellerId);
  return (
    <div className="max-w-2xl space-y-4">
      <h1 className="text-2xl font-extrabold">{s.teamTitle}</h1>
      <TeamList sellerId={sellerId} shop={shop?.trade_name ?? ""} members={members} myId={me?.id ?? ""} asks={asks} signIn={signIn("")} lang={lang} t={{ seller: teamListWords(s), apiErrors, invitation: t.invitation, labels: { sellerRole: t.labels.sellerRole } }} />
      <TeamInvitations
        asks={asks}
        me={me?.id ?? ""}
        signIn={signIn("#invite-title")}
        team={{ kind: "shop", sellerId }}
        roles={room.roles}
        places={{ free: room.places_free, seats: room.seats }}
        cannot={room.reason ? apiErrorText(t, room.reason) : null}
        needsName={!me?.name}
        invitations={room.invitations}
        roleWords={t.labels.sellerRole}
        roleLabel={t.admin.staffRole}
        lang={lang}
        t={{ invite: t.invite, apiErrors, link: t.invitation }}
      />
    </div>
  );
}
