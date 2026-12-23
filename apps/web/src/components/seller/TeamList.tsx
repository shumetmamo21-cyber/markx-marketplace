"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";

import { accountHref } from "@/lib/account-parts";
import { useActing } from "@/lib/acting";
import { browserApi, errorCode } from "@/lib/api/browser";
import type { components } from "@/lib/api/schema";
import { apiErrorText, fill, type Locale, type Messages } from "@/lib/i18n";
import { codeLabel } from "@/lib/labels";
import { tellNextPage } from "@/lib/next-page";
import { BUTTON_DANGER, BUTTON_QUIET, CARD } from "@/lib/ui";

import { AskFirst } from "../AskFirst";
import { DoneLine } from "../DoneLine";
import { InvitationLink } from "../InvitationLink";
import { Note } from "../Note";
import { ProblemNotice } from "../Resilience";
import { Mark } from "../StatusBadge";

type Member = components["schemas"]["MemberOut"];

/** The people of a shop's team. One tap removes someone, as it always did;
 * who that was is then said above the list, with the way back (D-124), so a
 * tap on the wrong person is undone by the next one: the API puts the same
 * person back, for a few minutes and only for whoever removed them (D-127);
 * no number is typed again. Whoever leaves the team
 * themselves is out of this page, and of the way back with it: they are asked
 * first, and their account says that it is done. The owner never leaves. */
export function TeamList({ sellerId, shop, members, myId, lang, t }: { sellerId: string; shop: string; members: Member[]; myId: string; lang: Locale; t: Pick<Messages, "seller" | "apiErrors" | "invitation" | "labels"> }) {
  const s = t.seller;
  const router = useRouter();
  const { busy, act } = useActing();
  // Null until it is asked for the first time.
  const [leaving, setLeaving] = useState<boolean | null>(null);
  const [last, setLast] = useState<{ member: Member; back: boolean } | null>(null);
  const [failed, setFailed] = useState<{ member: Member; back: boolean; code: string } | null>(null);
  const path = { seller_id: sellerId };
  const called = (member: Member) => member.name ?? member.phone ?? "";

  const change = (member: Member, back: boolean) => act(async () => {
    setFailed(null);
    const one = { params: { path: { ...path, member_id: member.id } } };
    const { error } = back
      ? await browserApi.POST("/api/v1/seller/{seller_id}/members/{member_id}/restore", one)
      : await browserApi.DELETE("/api/v1/seller/{seller_id}/members/{member_id}", one);
    if (error) setFailed({ member, back, code: errorCode(error) });
    else if (member.user_id === myId) {
      tellNextPage("left-shop", shop);
      router.push(accountHref(lang, "menu"));
    } else setLast({ member, back });
    return !error;
  });
  const problem = failed ? <ProblemNotice code={failed.code} text={apiErrorText(t, failed.code)} retry={() => void change(failed.member, failed.back)} busy={busy} /> : null;

  return (
    <>
      {last ? (
        <Note tone="good" className="flex flex-wrap items-center justify-between gap-3" data-team-changed="">
          <DoneLine words={fill(last.back ? s.memberIsBack : s.memberRemoved, { name: called(last.member) })} />
          {last.back ? null : (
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
            {member.role === "owner" ? null : member.user_id !== myId ? (
              <button type="button" disabled={busy} onClick={() => void change(member, false)} className={BUTTON_DANGER}>{s.memberRemove}</button>
            ) : leaving ? (
              <AskFirst ask={fill(s.leaveAsk, { shop })} yes={s.leaveYes} no={s.leaveNo} busy={busy} onYes={() => void change(member, false)} onNo={() => setLeaving(false)} />
            ) : (
              <button type="button" disabled={busy} autoFocus={leaving === false} onClick={() => setLeaving(true)} className={BUTTON_DANGER}>{s.leave}</button>
            )}
            {failed && !failed.back && failed.member.id === member.id ? problem : null}
          </li>
        ))}
      </ul>
    </>
  );
}
