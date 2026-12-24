"use client";

import { useState } from "react";

import { useActing } from "@/lib/acting";
import { browserApi, errorCode } from "@/lib/api/browser";
import { formatDateTime } from "@/lib/format";
import { apiErrorText, fill, type Locale } from "@/lib/i18n";
import { type LostTexts, safeAuthenticatorLink } from "@/lib/staff-key-words";
import { BUTTON_QUIET } from "@/lib/ui";

import { AskFirst } from "../AskFirst";
import { CopyOnce } from "../CopyOnce";
import { Note } from "../Note";
import { ProblemNotice } from "../Resilience";

/** Beside another member of staff (D-151): a link with which they set up a new authenticator,
 * because they lost theirs. Whoever makes it reads whom it is for and confirms; it is shown
 * here once and kept nowhere. */
export function AuthenticatorLink({ staffId, name, last4, lang, t }: { staffId: string; name: string; last4: string; lang: Locale; t: LostTexts }) {
  const k = t.staffKeys;
  const { busy, act } = useActing({ reads: false });
  const [asking, setAsking] = useState<boolean | null>(null);
  const [made, setMade] = useState<{ link: string; until: string } | null>(null);
  const [problem, setProblem] = useState<{ code: string; text: string } | null>(null);
  const make = () => act(async () => {
    setProblem(null);
    const { data, error } = await browserApi.POST("/api/v1/admin/staff/{staff_id}/authenticator-link", { params: { path: { staff_id: staffId }, query: { lang } } });
    setAsking(null);
    const link = safeAuthenticatorLink(data?.link, window.location.origin);
    if (data && link) setMade({ link, until: data.expires_at });
    else setProblem({ code: errorCode(error), text: apiErrorText(t, errorCode(error)) });
    return Boolean(link);
  });
  return (
    <div className="space-y-3" data-lost="">
      {made ? (
        <Note tone="ask" strong as="section" role="status" aria-atomic="false" className="space-y-2">
          <h3 className="font-bold wrap-anywhere">{fill(k.linkFor, { name })}</h3>
          <Note className="break-all text-sm" data-authenticator-link="">{made.link}</Note>
          <p className="text-sm">{k.linkLead}</p>
          <p className="text-sm text-slate">{fill(k.linkUntil, { time: formatDateTime(made.until, lang) })}</p>
          <CopyOnce value={made.link} label={k.copyLink} t={{ copied: k.copied, copyFailed: k.copyLinkFailed }} />
        </Note>
      ) : asking ? (
        <AskFirst ask={fill(last4 ? k.lostAsk : k.lostAskName, { name, last4 })} yes={k.lostYes} no={k.lostNo} busy={busy} onYes={() => void make()} onNo={() => setAsking(false)} />
      ) : (
        <button type="button" disabled={busy} autoFocus={asking === false} onClick={() => { setProblem(null); setAsking(true); }} className={`${BUTTON_QUIET} max-w-full wrap-anywhere`}>{k.lost}</button>
      )}
      {problem ? <ProblemNotice code={problem.code} text={problem.text} /> : null}
    </div>
  );
}
