"use client";

import { useState } from "react";

import { browserApi, errorCode } from "@/lib/api/browser";
import { formatDateTime } from "@/lib/format";
import { apiErrorText, fill, type Locale, type Messages } from "@/lib/i18n";
import { safeInvitationLink } from "@/lib/invitation-link";

import { ProblemNotice } from "./Resilience";

// "Make an invitation link" (F-36, D-121), for a team member or a member of
// staff who was added by phone number and has never signed in. The API
// decides who may make one and for whom; it is shown here once, from the
// API's answer, and never stored or sent anywhere else.

type T = Pick<Messages, "invitation" | "apiErrors">;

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

export function InvitationLink({ target, lang, t }: { target: InvitationTarget; lang: Locale; t: T }) {
  const i = t.invitation;
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState<{ code: string; text: string } | null>(null);
  const [made, setMade] = useState<{ link: string; expiresAt: string } | null>(null);
  const [copy, setCopy] = useState<"none" | "copied" | "failed">("none");
  const make = async () => {
    setBusy(true);
    setProblem(null);
    setMade(null);
    setCopy("none");
    const { data, error } = await request(target);
    setBusy(false);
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
      <button type="button" disabled={busy} onClick={() => void make()} className="min-h-12 rounded-card border border-highland bg-white px-4 font-semibold text-ink disabled:opacity-60">
        {i.make}
      </button>
      {problem ? <ProblemNotice code={problem.code} text={problem.text} retry={() => void make()} busy={busy} /> : null}
      {made ? (
        // Not atomic: "Copied." alone is read out, not the whole link again.
        <section role="status" aria-atomic="false" className="space-y-2 rounded-card border-2 border-highland bg-white p-3">
          <h3 className="font-bold">{i.title}</h3>
          <p className="break-all rounded-card border border-line bg-mint p-3 text-sm" data-invitation-link="">{made.link}</p>
          <p className="text-sm">{i.lead}</p>
          <p className="text-sm text-slate">{fill(i.expires, { time: formatDateTime(made.expiresAt, lang) })}</p>
          <button
            type="button"
            className="min-h-12 rounded-card border border-highland bg-white px-4 font-semibold text-ink"
            onClick={() => void copyLink(made.link)}
          >
            {i.copy}
          </button>
          {copy === "copied" ? <p className="text-sm font-semibold text-highland">{i.copied}</p> : null}
          {copy === "failed" ? <p className="text-sm font-semibold">{i.copyFailed}</p> : null}
        </section>
      ) : null}
    </div>
  );
}
