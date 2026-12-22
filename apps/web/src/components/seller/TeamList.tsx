"use client";

import { useState } from "react";

import { useActing } from "@/lib/acting";
import { browserApi, errorCode } from "@/lib/api/browser";
import type { components } from "@/lib/api/schema";
import { apiErrorText, fill, type Locale, type Messages } from "@/lib/i18n";
import { codeLabel } from "@/lib/labels";
import { BUTTON_DANGER, BUTTON_QUIET, CARD } from "@/lib/ui";

import { DoneLine } from "../DoneLine";
import { InvitationLink } from "../InvitationLink";
import { Note } from "../Note";
import { ProblemNotice } from "../Resilience";
import { Mark } from "../StatusBadge";

type Member = components["schemas"]["MemberOut"];
type Role = components["schemas"]["MemberIn"]["role"];

/** The people of a shop's team. One tap removes someone, as it always did;
 * who that was is then said above the list, with the way back (D-124), so a
 * tap on the wrong person is undone by the next one. Nobody removes
 * themselves: they would be out of this page, and of the way back with it. */
export function TeamList({ sellerId, members, myId, lang, t }: { sellerId: string; members: Member[]; myId: string; lang: Locale; t: Pick<Messages, "seller" | "apiErrors" | "invitation" | "labels"> }) {
  const s = t.seller;
  const { busy, act } = useActing();
  const [last, setLast] = useState<{ member: Member; back: boolean } | null>(null);
  const [failed, setFailed] = useState<{ member: Member; back: boolean; code: string } | null>(null);
  const path = { seller_id: sellerId };
  const called = (member: Member) => member.name ?? member.phone ?? "";

  const change = (member: Member, back: boolean) => act(async () => {
    setFailed(null);
    const { error } = back
      ? await browserApi.POST("/api/v1/seller/{seller_id}/members", { params: { path }, body: { phone: member.phone ?? "", role: member.role as Role } })
      : await browserApi.DELETE("/api/v1/seller/{seller_id}/members/{member_id}", { params: { path: { ...path, member_id: member.id } } });
    if (error) setFailed({ member, back, code: errorCode(error) });
    else setLast({ member, back });
    return !error;
  });
  const problem = failed ? <ProblemNotice code={failed.code} text={apiErrorText(t, failed.code)} retry={() => void change(failed.member, failed.back)} busy={busy} /> : null;

  return (
    <>
      {last ? (
        <Note tone="good" className="flex flex-wrap items-center justify-between gap-3" data-team-changed="">
          <DoneLine words={fill(last.back ? s.memberIsBack : s.memberRemoved, { name: called(last.member) })} />
          {last.back || !last.member.phone ? null : (
            <button type="button" disabled={busy} onClick={() => void change(last.member, true)} className={BUTTON_QUIET}>{s.memberBack}</button>
          )}
          {failed?.back ? problem : null}
        </Note>
      ) : null}
      <ul className="space-y-2">
        {members.map((member) => (
          <li key={member.id} className={`${CARD} space-y-2 p-4`}>
            <p className="flex flex-wrap items-center justify-between gap-2">
              <span className="min-w-0 wrap-anywhere">
                <span className="block font-semibold">{called(member)}{member.user_id === myId ? ` · ${s.memberYou}` : ""}</span>
                {/* An account made with an email address may have no number yet (D-119);
                    one without a name is already called by its number. */}
                {member.name && member.phone ? <span className="block text-sm text-slate">{member.phone}</span> : null}
              </span>
              <Mark>{codeLabel(t, "sellerRole", member.role)}</Mark>
            </p>
            {member.can_invite ? <InvitationLink target={{ kind: "member", sellerId, memberId: member.id }} lang={lang} t={t} /> : null}
            {member.role === "owner" || member.user_id === myId ? null : <button type="button" disabled={busy} onClick={() => void change(member, false)} className={BUTTON_DANGER}>{s.memberRemove}</button>}
            {failed && !failed.back && failed.member.id === member.id ? problem : null}
          </li>
        ))}
      </ul>
    </>
  );
}
