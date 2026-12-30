"use client";

import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";

import { accountHref } from "@/lib/account-parts";
import { useActing } from "@/lib/acting";
import { browserApi, errorCode, isConnectionProblem } from "@/lib/api/browser";
import { type AskWords, takeStep } from "@/lib/ask-again";
import type { components } from "@/lib/api/schema";
import { apiErrorText, fill, type Locale } from "@/lib/i18n";
import { codeLabel } from "@/lib/labels";
import type { TeamListTexts } from "@/lib/team-words";
import { tellNextPage } from "@/lib/next-page";
import { BUTTON_DANGER, BUTTON_QUIET, CARD } from "@/lib/ui";

import { AskAgain, useAskAgain } from "../AskAgain";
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
 * first, and their account says that it is done. The owner never leaves.
 * Taking somebody off asks for nothing; putting them back lets somebody in, and asks once more who
 * does it (D-190): `asks`, and `signIn`, the way to a new sign-in that leads back here. */
export function TeamList({ sellerId, shop, members, myId, asks, signIn, lang, t }: { asks: AskWords; signIn: string; sellerId: string; shop: string; members: Member[]; myId: string; lang: Locale; t: TeamListTexts }) {
  const s = t.seller;
  const router = useRouter();
  const { busy, act } = useActing();
  // Null until it is asked for the first time.
  const [leaving, setLeaving] = useState<boolean | null>(null);
  const [last, setLast] = useState<{ member: Member; back: boolean } | null>(null);
  const [failed, setFailed] = useState<{ member: Member; back: boolean; code: string } | null>(null);
  const path = { seller_id: sellerId };
  const ask = useAskAgain();
  const step = `back:${sellerId}`;
  useEffect(() => {
    // Whoever had to sign in again to put somebody back finds them here once more.
    const kept = takeStep(myId, step);
    // eslint-disable-next-line react-hooks/set-state-in-effect -- the phone's own storage, read once
    if (kept?.id) setLast({ member: { id: kept.id, name: kept.name || null } as Member, back: false });
  }, [myId, step]);
  const called = (member: Member) => member.name ?? member.phone ?? "";

  const change = (member: Member, back: boolean): Promise<void> => act(async () => {
    setFailed(null);
    const one = { params: { path: { ...path, member_id: member.id } } };
    const answer = back
      ? await ask.run(() => browserApi.POST("/api/v1/seller/{seller_id}/members/{member_id}/restore", one), { again: () => void change(member, true) })
      : await browserApi.DELETE("/api/v1/seller/{seller_id}/members/{member_id}", one);
    if (!answer) return false;
    const { error } = answer;
    const code = error ? errorCode(error) : "";
    const me = member.user_id === myId;
    // Out already: the answer to the first tap was lost on the way. Whoever
    // has left the team themselves finds the shop closed to them.
    const out = !back && code === (me ? "seller_not_found" : "member_not_found");
    if (code && !out) setFailed({ member, back, code });
    else if (me) {
      tellNextPage("left-shop", shop);
      router.push(accountHref(lang, "menu"));
    } else setLast({ member, back });
    // Also after a refusal: the team is not as this page says any more.
    return !isConnectionProblem(code);
  });
  const problem = (quiet = false) => failed ? <ProblemNotice code={failed.code} text={apiErrorText(t, failed.code)} retry={() => void change(failed.member, failed.back)} busy={busy} quiet={quiet} /> : null;

  return (
    <>
      {last ? (
        <Note tone="good" className="flex flex-wrap items-center justify-between gap-3" data-team-changed="">
          <DoneLine words={fill(last.back ? s.memberIsBack : s.memberRemoved, { name: called(last.member) })} />
          {last.back ? null : (
            <button type="button" disabled={busy} onClick={() => void change(last.member, true)} className={BUTTON_QUIET}>{s.memberBack}</button>
          )}
          {last.back ? null : <AskAgain ask={ask} words={asks} own back={signIn} keep={{ who: myId, step, values: () => ({ id: last.member.id, name: called(last.member) }) }} busy={busy} />}
          {failed?.back ? problem() : null}
        </Note>
      ) : null}
      {/* About somebody who is not in the list any more; read out where it stood first. */}
      {failed && !failed.back && !members.some((member) => member.id === failed.member.id) ? problem(true) : null}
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
            {member.can_invite ? <InvitationLink target={{ kind: "member", sellerId, memberId: member.id }} asks={asks} signIn={signIn} lang={lang} t={t} /> : null}
            {member.role === "owner" ? null : member.user_id !== myId ? (
              <button type="button" disabled={busy} onClick={() => void change(member, false)} className={BUTTON_DANGER}>{s.memberRemove}</button>
            ) : leaving ? (
              <AskFirst ask={fill(s.leaveAsk, { shop })} yes={s.leaveYes} no={s.leaveNo} busy={busy} onYes={() => void change(member, false)} onNo={() => setLeaving(false)} />
            ) : (
              <button type="button" disabled={busy} autoFocus={leaving === false} onClick={() => setLeaving(true)} className={BUTTON_DANGER}>{s.leave}</button>
            )}
            {failed && !failed.back && failed.member.id === member.id ? problem() : null}
          </li>
        ))}
      </ul>
    </>
  );
}
