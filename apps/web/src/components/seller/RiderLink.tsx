"use client";

import { useState } from "react";

import { useActing } from "@/lib/acting";
import { browserApi, errorCode } from "@/lib/api/browser";
import type { components } from "@/lib/api/schema";
import { formatDateTime } from "@/lib/format";
import { apiErrorText, fill, type Locale } from "@/lib/i18n";
import { passOn, type PassOnWords, safeRiderLink } from "@/lib/rider-words";
import { BUTTON, BUTTON_DANGER, BUTTON_QUIET, LINK } from "@/lib/ui";

import { AskFirst } from "../AskFirst";
import { CopyOnce } from "../CopyOnce";
import { FoldTitle } from "../Fold";
import { Note } from "../Note";
import { ProblemNotice } from "../Resilience";

export type Link = components["schemas"]["RiderLinkOut"];

/** One press passes the link on, with what the phone itself offers for sharing; beside it the
 * three apps by name, for a browser that offers nothing. The words name no buyer. */
export function PassOn({ link, phone, t }: { link: Link; phone: string | null; t: PassOnWords }) {
  const r = t.riderLink;
  const url = safeRiderLink(link.url);
  const [open, setOpen] = useState(false);
  if (!url || !link.words) return null;
  const words = link.words;
  const ways = passOn(words, url, phone);
  return (
    <div className="space-y-2">
      <button
        type="button"
        className={`${BUTTON} w-full`}
        onClick={() => {
          if (typeof navigator.share !== "function") return setOpen(true);
          // Closed again without sending: nothing is wrong. Anything else: the ways by name.
          navigator.share({ text: words, url }).catch((error: unknown) => { if (!(error instanceof Error && error.name === "AbortError")) setOpen(true); });
        }}
      >
        {r.send}
      </button>
      <details open={open} onToggle={(event) => setOpen(event.currentTarget.open)}>
        <FoldTitle>{r.otherWays}</FoldTitle>
        <div className="flex flex-wrap items-start gap-2">
          <a href={ways.telegram} className={BUTTON_QUIET}>{r.byTelegram}</a>
          <a href={ways.whatsapp} className={BUTTON_QUIET}>{r.byWhatsapp}</a>
          <a href={ways.sms} className={BUTTON_QUIET}>{r.bySms}</a>
          <CopyOnce value={`${words}\n${url}`} label={r.copy} t={r} />
        </div>
      </details>
      <p className="text-sm text-slate">{r.onlyRider}</p>
    </div>
  );
}

/** While a parcel is on its way: the link for its rider, on the shop's page of the order
 * (S-15, D-161). The shop can end it, and make another one, at any time. */
export function RiderLink({ lang, sellerId, partId, link, phone, t }: { lang: Locale; sellerId: string; partId: string; link: Link; phone: string | null; t: PassOnWords }) {
  const r = t.riderLink;
  const { busy, act } = useActing();
  const [ask, setAsk] = useState<"new" | "end" | null>(null);
  const [problem, setProblem] = useState<{ code: string; of: "new" | "end" } | null>(null);
  const path = { params: { path: { seller_id: sellerId, seller_order_id: partId } } } as const;
  const does = (what: "new" | "end") => act(async () => {
    setProblem(null);
    const { error } = await (what === "new" ? browserApi.POST("/api/v1/seller/{seller_id}/orders/{seller_order_id}/rider-link", path) : browserApi.DELETE("/api/v1/seller/{seller_id}/orders/{seller_order_id}/rider-link", path));
    setAsk(null);
    if (error) setProblem({ code: errorCode(error), of: what });
    return !error;
  });
  const works = link.state === "open";
  return (
    <Note tone="ask" as="section" className="space-y-3" aria-labelledby="rider-link" data-rider-link={link.state}>
      <h2 id="rider-link" className="font-bold">{r.title}</h2>
      {works ? (
        <>
          <p>{r.lead}</p>
          <PassOn link={link} phone={phone} t={t} />
          <p className="text-sm font-semibold" data-opened={link.opened_at ? "yes" : "no"}>{link.opened_at ? fill(r.opened, { time: formatDateTime(link.opened_at, lang) }) : r.notOpened}</p>
          {link.expires_at ? <p className="text-sm text-slate">{fill(r.until, { time: formatDateTime(link.expires_at, lang) })}</p> : null}
          {ask ? <AskFirst ask={ask === "new" ? r.newAsk : r.endAsk} yes={ask === "new" ? r.make : r.end} no={r.keep} busy={busy} onYes={() => void does(ask)} onNo={() => setAsk(null)} /> : (
            <div className="flex flex-wrap gap-2">
              <button type="button" disabled={busy} onClick={() => setAsk("new")} className={LINK}>{r.make}</button>
              <button type="button" disabled={busy} onClick={() => setAsk("end")} className={BUTTON_DANGER}>{r.end}</button>
            </div>
          )}
        </>
      ) : (
        <>
          <p>{link.state === "none" ? r.none : r.ended}</p>
          <button type="button" disabled={busy} onClick={() => void does("new")} className={BUTTON}>{r.make}</button>
        </>
      )}
      {problem ? <ProblemNotice code={problem.code} text={apiErrorText(t, problem.code)} retry={() => void does(problem.of)} busy={busy} /> : null}
    </Note>
  );
}
