import { notFound } from "next/navigation";

import { Invited } from "@/components/Invited";
import { shownAs } from "@/lib/email-sign-in";
import { fill, isLocale } from "@/lib/i18n";
import { getMessages } from "@/lib/messages";
import { getMe } from "@/lib/session";
import { teamErrors } from "@/lib/team-words";
import { titled } from "@/lib/title";

export async function generateMetadata({ params }: PageProps<"/[lang]/invitation">) {
  return { ...(await titled(params, (t) => t.invited.title)), robots: { index: false } };
}

// Where an invitation to a team leads (F-37, D-127). Nobody joins a team by a
// typed phone number: the person opens the link they were given, signs in to
// their own account or makes one, sees who invites them and for which role,
// and accepts or declines. Nothing is added until whoever invited them
// confirms. The link stands after the "#", which never reaches a server with
// the page.
export default async function InvitationPage({ params }: PageProps<"/[lang]/invitation">) {
  const { lang } = await params;
  if (!isLocale(lang)) notFound();
  const t = await getMessages(lang);
  const me = await getMe();
  return (
    <div className="mx-auto max-w-md space-y-5">
      <h1 className="text-2xl font-extrabold">{t.invited.title}</h1>
      <section aria-label={t.invited.title} className="space-y-4 rounded-card border border-line bg-white p-5">
        {me ? <p className="break-words text-sm text-slate">{fill(t.auth.signedInAs, { who: shownAs(me) })}</p> : null}
        <Invited
          lang={lang}
          t={{ invited: t.invited, apiErrors: teamErrors(t), roles: { seller_member: t.labels.sellerRole, staff: t.labels.staffRole }, worksUntil: t.invitation.expires, oneMoment: t.email.askingLink, signIn: t.email.signInInstead, createAccount: t.email.createAccount, signOut: t.auth.signOut }}
          me={me ? { name: me.name, phone: me.phone, email: me.email_confirmed ? (me.email ?? null) : null, staffSession: me.staff !== null } : null}
        />
      </section>
    </div>
  );
}
