import { serverApi } from "@/lib/api/server";
import { formatDateTime } from "@/lib/format";
import { fill, type Locale, type Messages } from "@/lib/i18n";

import { ApproveRemoval, CheckRemoval, StopRemoval } from "./ReportForms";

// Owners who take a Telegram account off their account for good (F-24, D-135),
// for staff who handle cases: who asks, how far it is, and the two steps where no
// email can call it back. The Telegram account itself is never shown.
export async function TelegramRemovals({ lang, t }: { lang: Locale; t: Messages }) {
  const a = t.admin;
  const { data } = await (await serverApi()).GET("/api/v1/admin/telegram-removals", {});
  const text = { admin: a, apiErrors: t.apiErrors };
  const at = (time: string | null) => (time ? formatDateTime(time, lang) : "");
  return (
    <section aria-labelledby="removals" className="space-y-3 border-t border-line pt-4">
      <h2 id="removals" className="text-xl font-extrabold">{a.removalsTitle}</h2>
      <p className="text-sm text-slate">{a.removalsLead}</p>
      {!data ? <p role="alert" className="font-semibold text-clay">{t.apiErrors.unknown}</p> : data.length === 0 ? <p>{a.removalsNone}</p> : null}
      <ul className="space-y-3">
        {(data ?? []).map((one) => (
          <li key={one.id} className="space-y-3 rounded-card border border-line bg-white p-4" data-removal={one.status}>
            <div className="space-y-1">
              <p className="font-bold wrap-anywhere">{one.name ?? a.dataNoName} · {one.email}</p>
              <p className="text-sm text-slate">{fill(a.removalAsked, { date: at(one.asked_at) })}</p>
              {one.phone_end ? <p className="text-sm">{fill(a.removalPhone, { end: one.phone_end })}</p> : null}
              <p className="font-semibold">{one.status === "waiting" ? fill(a.removalWaits, { date: at(one.cuts_at) }) : a.removalWaitsStaff}</p>
              {one.waits_for_email ? <p className="text-sm">{a.removalNoEmail}</p> : null}
              {one.checked_at ? <p className="text-sm">{fill(a.removalChecked, { name: one.checked_by ?? a.dataNoName, date: at(one.checked_at), code: one.checked_order ?? "" })}</p> : null}
            </div>
            {one.password_is_newer ? <p className="font-semibold text-clay">{a.removalPasswordNew}</p> : null}
            {one.status === "waiting_for_staff" && !one.checked_at ? (
              one.has_orders ? <CheckRemoval removalId={one.id} t={text} /> : <p className="font-semibold">{a.removalNoOrders}</p>
            ) : null}
            {one.status === "waiting_for_staff" && one.checked_at ? (
              one.checked_by_you ? <p>{a.removalCheckedYou}</p> : <ApproveRemoval removalId={one.id} t={text} />
            ) : null}
            <div className="border-t border-line pt-3"><StopRemoval removalId={one.id} name={one.name ?? one.email ?? a.dataNoName} t={text} /></div>
          </li>
        ))}
      </ul>
    </section>
  );
}
