import { notFound } from "next/navigation";

import { InviteForm, RevokeInvitationForm } from "@/components/admin/StaffActions";
import { More } from "@/components/More";
import { found } from "@/lib/api/found";
import { serverApi } from "@/lib/api/server";
import { formatDateTime, isPast } from "@/lib/format";
import { fill, isLocale } from "@/lib/i18n";
import { getMessages } from "@/lib/messages";
import { askedMore } from "@/lib/more";

// Onboarding is invitation-only at launch (blueprint D.3, D-019): staff invite
// a phone number; the person who owns it may open one application.
/** So many at first, and with each "more" (D-193). */
const STEP = 200;

export default async function InvitationsPage({ params, searchParams }: PageProps<"/[lang]/admin/invitations">) {
  const { lang } = await params;
  if (!isLocale(lang)) notFound();
  const t = await getMessages(lang);
  const many = askedMore((await searchParams).more, STEP);
  const api = await serverApi();
  const { data, response } = await api.GET("/api/v1/admin/sellers/invitations", { params: { query: { limit: many + 1 } } });
  const a = t.admin;
  if (response.status === 403) return <p role="alert" className="font-semibold text-clay">{a.notAllowed}</p>;
  const text = { admin: a, apiErrors: t.apiErrors };
  const rows = found({ data, response });
  return (
    <div className="space-y-6">
      <h1 className="text-2xl font-extrabold">{a.invitationsTitle}</h1>
      <InviteForm t={text} />
      {rows.length === 0 ? <p className="text-slate">{a.noInvitations}</p> : null}
      <ul id="invitations" className="divide-y divide-line rounded-card border border-line bg-white">
        {rows.slice(0, many).map((row) => {
          const open = !row.used_at && !row.revoked_at && !isPast(row.expires_at);
          const state = row.used_at
            ? fill(a.used, { time: formatDateTime(row.used_at, lang) })
            : row.revoked_at
              ? fill(a.revoked, { time: formatDateTime(row.revoked_at, lang) })
              : fill(a.expires, { time: formatDateTime(row.expires_at, lang) });
          return (
            <li key={row.id} className="flex flex-wrap items-center justify-between gap-3 p-3">
              <div className="min-w-0 wrap-anywhere">
                <p className="font-semibold">{row.phone}</p>
                <p className="text-sm text-slate">{state}{row.note ? ` · ${row.note}` : ""}</p>
              </div>
              {open ? <RevokeInvitationForm id={row.id} t={text} /> : null}
            </li>
          );
        })}
      </ul>
      <More path={`/${lang}/admin/invitations`} list="invitations" shown={Math.min(rows.length, many)} many={many} step={STEP} there={rows.length > many} t={t} />
    </div>
  );
}
