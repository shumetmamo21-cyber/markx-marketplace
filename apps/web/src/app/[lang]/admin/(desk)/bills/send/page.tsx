import { notFound } from "next/navigation";

import { SendDrafts } from "@/components/admin/SendDrafts";
import { EmptyState } from "@/components/EmptyState";
import { Icon } from "@/components/Icon";
import { Notices } from "@/components/Notices";
import { PageLink } from "@/components/PageLink";
import { found } from "@/lib/api/found";
import { serverApi } from "@/lib/api/server";
import { formatMonth } from "@/lib/bills";
import { isLocale } from "@/lib/i18n";
import { BACK } from "@/lib/icons";
import { getMessages } from "@/lib/messages";
import { getMe } from "@/lib/session";
import { staffTitled } from "@/lib/title";
import { BUTTON, CHIP, CHIP_CHOSEN, LINK } from "@/lib/ui";

export const generateMetadata = ({ params }: PageProps<"/[lang]/admin/bills/send">) => staffTitled(params, (t) => t.admin.draftsTitle);

// The drafts of one month, sent together (D-193): how many there are and what they ask for in all; staff
// leave out single ones, and one press sends the rest. MarkX sends none by itself.
export default async function SendDraftsPage({ params, searchParams }: PageProps<"/[lang]/admin/bills/send">) {
  const { lang } = await params;
  if (!isLocale(lang)) notFound();
  const t = await getMessages(lang);
  const a = t.admin;
  const me = await getMe();
  if (!me?.staff?.capabilities.includes("approve_money")) return <p role="alert" className="font-semibold text-clay">{a.notAllowed}</p>;
  const { month } = await searchParams;
  const api = await serverApi();
  const data = found(await api.GET("/api/v1/admin/bills/drafts", { params: { query: { month: typeof month === "string" && /^\d{4}-\d{2}-\d{2}$/.test(month) ? month : undefined } } }));
  const asks = data.drafts.some((one) => one.asks_santim > 0);
  return (
    <div className="max-w-3xl space-y-4">
      <p><PageLink href={`/${lang}/admin/bills?status=draft`} className={LINK}><Icon d={BACK} className="h-4 w-4" />{a.navBills}</PageLink></p>
      <h1 className="text-2xl font-extrabold">{a.draftsTitle}</h1>
      <p className="text-slate">{a.draftsLead}</p>
      {data.months.length > 1 || (data.months[0] && data.months[0] !== data.month) ? (
        <nav aria-label={a.draftsTitle} className="flex flex-wrap gap-2">
          {data.months.map((one) => (
            <PageLink key={one} href={`/${lang}/admin/bills/send?month=${one}`} aria-current={one === data.month ? "page" : undefined} className={one === data.month ? CHIP_CHOSEN : CHIP}>{formatMonth(one, lang)}</PageLink>
          ))}
        </nav>
      ) : null}
      {/* What was sent is said here: the form is gone with the last draft. */}
      <Notices>
        {data.drafts.length === 0 || !data.month ? <EmptyState title={a.draftsNone} /> : asks && !data.payment_details ? (
          <>
            <p className="font-semibold text-clay">{a.draftsNowhere}</p>
            {me.staff.capabilities.includes("manage_staff_and_settings")
              ? <p><PageLink href={`/${lang}/admin/settings#billing.markx_payment_details`} className={BUTTON}>{a.billNowhereLink}</PageLink></p>
              : <p>{a.billNowhereAsk}</p>}
          </>
        ) : (
          <SendDrafts
            key={data.month}
            month={formatMonth(data.month, lang)}
            drafts={data.drafts}
            dueDays={data.due_days}
            lang={lang}
            t={{
              admin: { draftsCount: a.draftsCount, draftsAsk: a.draftsAsk, draftsLeaveOut: a.draftsLeaveOut, draftsOwn: a.draftsOwn, draftsSend: a.draftsSend, draftsSending: a.draftsSending, draftsSent: a.draftsSent, draftsNotSent: a.draftsNotSent, draftsBefore: a.draftsBefore, draftsNothing: a.draftsNothing, draftsAll: a.draftsAll, billSendLead: a.billSendLead },
              apiErrors: t.apiErrors,
            }}
          />
        )}
      </Notices>
    </div>
  );
}
