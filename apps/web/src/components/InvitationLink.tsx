"use client";

import { useState } from "react";

import { browserApi, errorCode } from "@/lib/api/browser";
import type { AskWords } from "@/lib/ask-again";
import { formatDateTime } from "@/lib/format";
import { apiErrorText, type ErrorTexts, fill, type Locale, type Messages } from "@/lib/i18n";
import { safeInvitationLink } from "@/lib/invitation-link";
import { BUTTON_QUIET } from "@/lib/ui";

import { proveStaff } from "./admin/prove-staff";
import { AskAgain, useAskAgain } from "./AskAgain";
import { Note } from "./Note";
import { ProblemNotice } from "./Resilience";

// "Make an invitation link" (F-36, D-121), for a team member or a member of
// staff who was added by phone number and has never signed in. The API
// decides who may make one and for whom; it is shown here once, from the
// API's answer, and never stored or sent anywhere else.

type T = Pick<Messages, "invitation"> & ErrorTexts;

export type InvitationTarget =
  | { kind: "member"; sellerId: string; memberId: string }
  | { kind: "staff"; staffId: string };

function request(target: InvitationTarget) {
  if (target.kind === "member") {
    return browserApi.POST("/api/v1/seller/{seller_id}/members/{member_id}/invitation", {
      params: { path: { seller_id: target.sellerId, member_id: target.memberId } },
    });
  }
  return browserApi.POST("/api/v1/admin/staff/{staff_id}/invitation", { params: { path: { staff_id: target.staffId } } });
}

/** `asks` and `signIn`: it lets somebody in, so it asks once more who makes it (D-190). */
export function InvitationLink({ target, asks, signIn, lang, t }: { target: InvitationTarget; asks: AskWords; signIn?: string; lang: Locale; t: T }) {
  const i = t.invitation;
  const [busy, setBusy] = useState(false);
  const ask = useAskAgain(target.kind === "staff" ? { prove: proveStaff } : {});
  const [problem, setProblem] = useState<{ code: string; text: string } | null>(null);
  const [made, setMade] = useState<{ link: string; expiresAt: string } | null>(null);
  const [copy, setCopy] = useState<"none" | "copied" | "failed">("none");
  const make = async (): Promise<void> => {
    setBusy(true);
    setProblem(null);
    setMade(null);
    setCopy("none");
    const answer = await ask.run(() => request(target), { again: () => void make() });
    setBusy(false);
    if (!answer) return;
    const { data, error } = answer;
    const link = safeInvitationLink(data?.link);
    if (data && link) setMade({ link, expiresAt: data.expires_at });
    else setProblem({ code: errorCode(error), text: apiErrorText(t, errorCode(error)) });
  };
  // Some browsers (inside another app, for example) have no clipboard or
  // refuse it: the page then says so, and the link stays there to select.
  const copyLink = async (link: string) => {
    try {
      await navigator.clipboard.writeText(link);
      setCopy("copied");
    } catch {
      setCopy("failed");
    }
  };
  return (
    <div className="space-y-2" data-invitation="">
      <p className="text-sm text-slate">{i.hint}</p>
      <button type="button" disabled={busy} onClick={() => void make()} className={BUTTON_QUIET}>
        {i.make}
      </button>
      <AskAgain ask={ask} words={asks} own back={signIn} busy={busy} />
      {problem ? <ProblemNotice code={problem.code} text={problem.text} retry={() => void make()} busy={busy} /> : null}
      {made ? (
        // Not atomic: "Copied." alone is read out, not the whole link again.
        <Note tone="ask" strong as="section" role="status" aria-atomic="false" className="space-y-2">
          <h3 className="font-bold">{i.title}</h3>
          <Note className="break-all text-sm" data-invitation-link="">{made.link}</Note>
          <p className="text-sm">{i.lead}</p>
          <p className="text-sm text-slate">{fill(i.expires, { time: formatDateTime(made.expiresAt, lang) })}</p>
          <button
            type="button"
            className={BUTTON_QUIET}
            onClick={() => void copyLink(made.link)}
          >
            {i.copy}
          </button>
          {copy === "copied" ? <p className="text-sm font-semibold text-highland">{i.copied}</p> : null}
          {copy === "failed" ? <p className="text-sm font-semibold">{i.copyFailed}</p> : null}
        </Note>
      ) : null}
    </div>
  );
}
