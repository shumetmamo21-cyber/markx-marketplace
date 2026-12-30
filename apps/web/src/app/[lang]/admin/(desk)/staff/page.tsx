import { notFound } from "next/navigation";

import { AuthenticatorLink } from "@/components/admin/AuthenticatorLink";
import { StaffActiveForm, StaffRoleForm } from "@/components/admin/StaffAccounts";
import { InvitationLink } from "@/components/InvitationLink";
import { NotLoaded } from "@/components/NotLoaded";
import { TeamInvitations } from "@/components/TeamInvitations";
import { found } from "@/lib/api/found";
import { serverApi } from "@/lib/api/server";
import { askWords } from "@/lib/ask-again";
import { formatDateTime, isPast } from "@/lib/format";
import { fill, isLocale } from "@/lib/i18n";
import { codeLabel } from "@/lib/labels";
import { getMessages } from "@/lib/messages";
import { getMe } from "@/lib/session";
import { lostWords } from "@/lib/staff-key-words";
import { STAFF_ROLES } from "@/lib/staff-roles";
import { staffAccountWords, teamErrors } from "@/lib/team-words";

// Staff accounts (blueprint D.18 AD-06, C.4; D-065): the super administrator
// invites people, changes roles and switches people off. Nobody becomes staff
// by a typed phone number (F-37, D-127): the person accepts a link with their
// own account, and chooses their own password and authenticator; then the
// super administrator who made the link confirms. The API refuses changing
// your own role or switching yourself off, and never lets MarkX lose its last
// super administrator; this page shows those refusals in words. For a staff
// account made from a number before that and never signed in to, a link of the
// old kind may still be made (`can_invite`; F-36, D-121).
export default async function StaffPage({ params }: PageProps<"/[lang]/admin/staff">) {
  const { lang } = await params;
  if (!isLocale(lang)) notFound();
  const t = await getMessages(lang);
  const api = await serverApi();
  const [{ data, response }, open, me] = await Promise.all([api.GET("/api/v1/admin/staff", {}), api.GET("/api/v1/admin/staff/invitations", {}), getMe()]);
  const a = t.admin;
  if (response.status === 403) return <p role="alert" className="font-semibold text-clay">{a.notAllowed}</p>;
  const apiErrors = teamErrors(t);
  const text = { admin: staffAccountWords(a), apiErrors };
  const keys = lostWords(t);
  const roles = t.labels.staffRole;
  const asks = askWords(t, "staff");
  const rows = found({ data, response });
  return (
    <div className="space-y-6">
      <h1 className="text-2xl font-extrabold">{a.staffTitle}</h1>
      {/* A list that could not be read is never shown as "none". */}
      {open.data ? (
        <TeamInvitations
          asks={asks}
          me={me?.id ?? ""}
          team={{ kind: "staff" }}
          roles={[...STAFF_ROLES]}
          places={null}
          cannot={null}
          needsName={!me?.name}
          invitations={open.data}
          roleWords={roles}
          roleLabel={a.staffRole}
          lang={lang}
          t={{ invite: t.invite, apiErrors, link: t.invitation }}
        />
      ) : <NotLoaded t={t} />}
      <p className="text-sm text-slate">{a.sessionsEnd}</p>
      <ul className="space-y-3">
        {rows.map((member) => (
          <li key={member.id} className="space-y-3 rounded-card border border-line bg-white p-4">
            <div>
              <p className="font-bold">{member.name ?? "—"} <span className="font-normal text-slate">· {fill(a.phoneEnds, { last4: member.phone_last4 })}</span></p>
              <p className="text-sm text-slate">
                {codeLabel(t, "staffRole", member.role)} · {member.is_active ? a.active : a.inactive}
                {member.locked_until && !isPast(member.locked_until) ? ` · ${fill(a.lockedUntil, { time: formatDateTime(member.locked_until, lang) })}` : ""}
              </p>
            </div>
            {member.can_invite ? <InvitationLink target={{ kind: "staff", staffId: member.id }} asks={asks} lang={lang} t={{ invitation: t.invitation, apiErrors }} /> : null}
            <div className="grid gap-4 md:grid-cols-2">
              <StaffRoleForm staffId={member.id} role={member.role} asks={asks} t={text} roleLabels={roles} />
              <StaffActiveForm staffId={member.id} active={member.is_active} asks={asks} t={text} />
            </div>
            {/* Somebody who lost the authenticator (D-151); one's own is changed on "My sign-in". */}
            {member.is_active && member.user_id !== me?.id && !member.can_invite ? (
              <AuthenticatorLink staffId={member.id} name={member.name ?? "—"} last4={member.phone_last4} asks={asks} lang={lang} t={keys} />
            ) : null}
          </li>
        ))}
      </ul>
    </div>
  );
}
