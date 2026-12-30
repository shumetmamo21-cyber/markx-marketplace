"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";

import { browserApi, errorCode } from "@/lib/api/browser";
import type { components } from "@/lib/api/schema";
import { formatCount, formatPrice } from "@/lib/format";
import { apiErrorText, type ErrorTexts, fill, type Locale, type Messages } from "@/lib/i18n";
import { BUTTON, BUTTON_QUIET, CARD, LINK } from "@/lib/ui";

import { useSay } from "../Notices";
import { PageLink } from "../PageLink";

type Draft = components["schemas"]["DraftOut"];
type Words = ErrorTexts & { admin: Pick<Messages["admin"], "draftsCount" | "draftsAsk" | "draftsLeaveOut" | "draftsOwn" | "draftsSend" | "draftsSending" | "draftsSent" | "draftsNotSent" | "draftsBefore" | "draftsNothing" | "draftsAll" | "billSendLead"> };

/** The API sends so many at a time (`SEND_AT_ONCE` in billing/router.py): no shop is held for long, and
 * whoever loses the network has sent whole bills and no half one. */
const AT_ONCE = 25;

/** The drafts of one month (D-193): each is chosen until it is left out, and one press sends those that are
 * chosen. With each goes what the page says that it asks for: one that asks for something else by now
 * stays a draft, and the page says so. */
export function SendDrafts({ month, drafts, dueDays, lang, t }: { month: string; drafts: Draft[]; dueDays: number; lang: Locale; t: Words }) {
  const a = t.admin;
  const router = useRouter();
  const say = useSay();
  const [out, setOut] = useState<ReadonlySet<string>>(new Set());
  const [sent, setSent] = useState<number | null>(null);
  const [refused, setRefused] = useState<Record<string, string>>({});
  const [stopped, setStopped] = useState("");
  const chosen = drafts.filter((one) => !one.own && !out.has(one.id));
  const total = (some: Draft[]) => some.reduce((sum, one) => sum + one.asks_santim, 0);
  const busy = sent !== null;
  const flip = (id: string) => setOut((before) => {
    const next = new Set(before);
    if (!next.delete(id)) next.add(id);
    return next;
  });
  const send = async () => {
    setStopped("");
    setRefused({});
    setSent(0);
    const not: Record<string, string> = {};
    let done = 0, before = 0;
    for (let from = 0; from < chosen.length; from += AT_ONCE) {
      const some = chosen.slice(from, from + AT_ONCE);
      const { data, error } = await browserApi.POST("/api/v1/admin/bills/send", { body: { bills: some.map(({ id, asks_santim }) => ({ id, asks_santim })) } });
      if (!data) {
        setStopped(errorCode(error));
        break;
      }
      done += data.sent;
      for (const one of data.refused) {
        // It is sent: somebody else was quicker, or the answer to the press before was lost.
        if (one.code === "bill_not_draft") before += 1;
        else not[one.id] = one.code;
      }
      setSent(done);
    }
    setRefused(not);
    setSent(null);
    // Said above: the list is another one now, or gone.
    const said = [done ? fill(a.draftsSent, { count: formatCount(done) }) : "", before ? fill(a.draftsBefore, { count: formatCount(before) }) : ""].filter(Boolean);
    if (said.length) say?.(said.join(" "));
    router.refresh();
  };
  return (
    <form
      method="post"
      className="space-y-4"
      onSubmit={(event) => {
        event.preventDefault();
        void send();
      }}
    >
      <div className={`${CARD} space-y-2 p-4`} data-drafts="">
        <p aria-live="polite" className="text-lg font-bold" data-drafts-count="">{fill(a.draftsCount, { count: formatCount(chosen.length), all: formatCount(drafts.length), month })}</p>
        <p aria-live="polite" className="price text-lg font-bold" data-drafts-ask="">{fill(a.draftsAsk, { amount: formatPrice(total(chosen), lang) })}</p>
        <p className="text-sm">{fill(a.billSendLead, { days: dueDays })}</p>
        <button type="submit" disabled={busy || chosen.length === 0} className={BUTTON}>{busy ? fill(a.draftsSending, { sent: formatCount(sent), count: formatCount(chosen.length) }) : fill(a.draftsSend, { count: formatCount(chosen.length) })}</button>
        {stopped ? <p role="alert" className="font-semibold text-clay">{apiErrorText(t, stopped)}</p> : null}
        {Object.keys(refused).length ? <p role="alert" className="font-semibold text-clay">{fill(a.draftsNotSent, { count: formatCount(Object.keys(refused).length) })}</p> : null}
      </div>
      <p className="text-sm text-slate">{a.draftsLeaveOut}</p>
      <ul className="divide-y divide-line rounded-card border border-line bg-white">
        {drafts.map((one) => (
          <li key={one.id} className="flex flex-wrap items-center gap-x-3 p-3">
            <label className="flex min-h-12 min-w-0 flex-1 basis-48 items-center gap-3">
              <input type="checkbox" disabled={busy || one.own} checked={!one.own && !out.has(one.id)} onChange={() => flip(one.id)} className="h-5 w-5 shrink-0" />
              <span className="min-w-0 font-semibold wrap-anywhere">{one.shop_name}</span>
            </label>
            <span className="price font-semibold">{one.asks_santim ? formatPrice(one.asks_santim, lang) : a.draftsNothing}</span>
            <PageLink href={`/${lang}/admin/bills/${one.id}`} className={LINK}>{one.number}</PageLink>
            {one.own ? <span className="basis-full text-sm text-slate">{a.draftsOwn}</span> : null}
            {refused[one.id] ? <span className="basis-full text-sm font-semibold text-clay">{apiErrorText(t, refused[one.id]!)}</span> : null}
          </li>
        ))}
      </ul>
      {out.size ? <button type="button" disabled={busy} onClick={() => setOut(new Set())} className={BUTTON_QUIET}>{a.draftsAll}</button> : null}
    </form>
  );
}
