"use client";

import { useState } from "react";

import { useActing } from "@/lib/acting";
import { browserApi, errorCode } from "@/lib/api/browser";
import type { AskWords } from "@/lib/ask-again";
import type { components } from "@/lib/api/schema";
import { formatDateTime } from "@/lib/format";
import { apiErrorText, fill, type Locale } from "@/lib/i18n";
import { type LostTexts, safeAuthenticatorLink } from "@/lib/staff-key-words";
import { BUTTON, BUTTON_QUIET, CHOICE } from "@/lib/ui";

import { AskAgain, useAskAgain } from "../AskAgain";
import { AskFirst } from "../AskFirst";
import { CopyOnce } from "../CopyOnce";
import { Note } from "../Note";
import { ProblemNotice } from "../Resilience";
import { proveStaff } from "./prove-staff";

type Lost = components["schemas"]["StaffLostIn"]["lost"];

/** Beside another member of staff (D-151, D-158): a link with which they come back, because
 * they lost the authenticator, the password or both. Whoever makes it says what was lost,
 * reads whom it is for and confirms; it is shown here once and kept nowhere. */
export function AuthenticatorLink({ staffId, name, last4, asks, lang, t }: { staffId: string; name: string; last4: string; asks: AskWords; lang: Locale; t: LostTexts }) {
  const k = t.staffKeys;
  const { busy, act } = useActing({ reads: false });
  const ask = useAskAgain({ prove: proveStaff });
  /** null: nothing was asked yet; "no": the button has the keyboard again. */
  const [step, setStep] = useState<null | "choose" | "ask" | "no">(null);
  const [lost, setLost] = useState<Lost | null>(null);
  const [spoken, setSpoken] = useState(false);
  const [made, setMade] = useState<{ link: string; until: string } | null>(null);
  const [problem, setProblem] = useState<{ code: string; text: string } | null>(null);
  const make = (): Promise<void> => act(async () => {
    if (!lost) return false;
    setProblem(null);
    const answer = await ask.run(() => browserApi.POST("/api/v1/admin/staff/{staff_id}/authenticator-link", { params: { path: { staff_id: staffId }, query: { lang } }, body: { lost, spoken: lost === "both" && spoken } }), { again: () => void make() });
    // It asks for the staff password first (D-190): the question stays.
    if (!answer) return false;
    const { data, error } = answer;
    if (!data && ask.field.current) {
      // What was typed was not the password: it is asked for again.
      setProblem({ code: errorCode(error), text: apiErrorText(t, errorCode(error)) });
      return false;
    }
    setStep(null);
    const link = safeAuthenticatorLink(data?.link, window.location.origin);
    if (data && link) setMade({ link, until: data.expires_at });
    else setProblem({ code: errorCode(error), text: apiErrorText(t, errorCode(error)) });
    return Boolean(link);
  });
  const was = lost ? fill(k.wasLost, { what: { authenticator: k.lostAuthenticator, password: k.lostPassword, both: k.lostBoth }[lost] }) : "";
  return (
    <div className="space-y-3" data-lost="">
      {made ? (
        <Note tone="ask" strong as="section" role="status" aria-atomic="false" className="space-y-2">
          <h3 className="font-bold wrap-anywhere">{fill(k.linkFor, { name })}</h3>
          <Note className="break-all text-sm" data-authenticator-link="">{made.link}</Note>
          <p className="text-sm font-semibold">{was}</p>
          <p className="text-sm">{k.linkLead}</p>
          <p className="text-sm text-slate">{fill(k.linkUntil, { time: formatDateTime(made.until, lang) })}</p>
          <CopyOnce value={made.link} label={k.copyLink} t={{ copied: k.copied, copyFailed: k.copyLinkFailed }} />
        </Note>
      ) : step === "choose" ? (
        <form className="space-y-3 rounded-card border border-line p-3" onSubmit={(event) => { event.preventDefault(); setStep("ask"); }}>
          <fieldset className="min-w-0 space-y-2">
            <legend className="pb-1 font-semibold wrap-anywhere">{fill(k.whatLost, { name })}</legend>
            {([["authenticator", k.lostAuthenticator], ["password", k.lostPassword], ["both", k.lostBoth]] as const).map(([value, label], at) => (
              <label key={value} className={CHOICE}>
                <input type="radio" name={`lost-${staffId}`} value={value} required autoFocus={at === 0} checked={lost === value} onChange={() => { setLost(value); setSpoken(false); }} className="h-5 w-5 shrink-0" />
                <span className="min-w-0 wrap-anywhere">{label}</span>
              </label>
            ))}
          </fieldset>
          {lost === "both" ? (
            <label className={CHOICE}>
              <input type="checkbox" name="spoken" required checked={spoken} onChange={(event) => setSpoken(event.target.checked)} className="h-5 w-5 shrink-0" />
              <span className="min-w-0 wrap-anywhere">{fill(k.spoken, { name })}</span>
            </label>
          ) : null}
          <div className="flex flex-wrap gap-2">
            <button type="submit" disabled={!lost || (lost === "both" && !spoken)} className={`${BUTTON} max-w-full wrap-anywhere`}>{k.goOn}</button>
            <button type="button" onClick={() => setStep("no")} className={`${BUTTON_QUIET} max-w-full wrap-anywhere`}>{k.lostNo}</button>
          </div>
        </form>
      ) : step === "ask" ? (
        <AskFirst ask={`${was} ${fill(last4 ? k.lostAsk : k.lostAskName, { name, last4 })}`} yes={k.lostYes} no={k.lostNo} busy={busy} onYes={() => void make()} onNo={() => setStep("no")} />
      ) : (
        <button type="button" disabled={busy} autoFocus={step === "no"} onClick={() => { setProblem(null); setLost(null); setSpoken(false); setStep("choose"); }} className={`${BUTTON_QUIET} max-w-full wrap-anywhere`}>{k.lost}</button>
      )}
      {step === "ask" ? <AskAgain ask={ask} words={asks} own busy={busy} /> : null}
      {problem ? <ProblemNotice code={problem.code} text={problem.text} /> : null}
    </div>
  );
}
