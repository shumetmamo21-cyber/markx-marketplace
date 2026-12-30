"use client";

import { useEffect, useRef, useState } from "react";

import { useActing } from "@/lib/acting";
import { browserApi, errorCode, isConnectionProblem } from "@/lib/api/browser";
import type { components } from "@/lib/api/schema";
import { type AskWords, takeStep } from "@/lib/ask-again";
import { formatDateTime } from "@/lib/format";
import { apiErrorText, type ErrorTexts, fill, type Locale, type Messages } from "@/lib/i18n";
import { safeTeamLink } from "@/lib/invited";
import { putBack, valuesOf } from "@/lib/typed-kept";
import { BUTTON, BUTTON_DANGER, BUTTON_QUIET, CARD, FIELD } from "@/lib/ui";

import { proveStaff } from "./admin/prove-staff";
import { AskAgain, useAskAgain } from "./AskAgain";
import { DoneLine } from "./DoneLine";
import { Note } from "./Note";
import { ProblemNotice } from "./Resilience";
import { Mark } from "./StatusBadge";

// Inviting someone to a team (F-37, D-127), for a shop's team page and for
// MarkX's staff page. No phone number is typed. The page offers only what the
// API says would not be refused: the roles that can be given today, a link
// only while a place is free. A new link is shown here once, from the API's
// answer. When somebody has accepted, whoever made the link sees who, and
// confirms with one tap; nobody is added before that. Everyone else who
// manages the team only sees that somebody did. Letting somebody in is an
// important step, so making a link and confirming ask once more who does it
// (D-190); ending a link asks for nothing.

type Invitation = components["schemas"]["TeamInvitationOut"];
type Team = { kind: "shop"; sellerId: string } | { kind: "staff" };
type T = Pick<Messages, "invite"> & ErrorTexts & { link: Pick<Messages["invitation"], "expires" | "copy" | "copied" | "copyFailed"> };

function make(team: Team, role: string, name: string | null, lang: Locale) {
  const query = { lang };
  return team.kind === "shop"
    ? browserApi.POST("/api/v1/seller/{seller_id}/invitations", { params: { path: { seller_id: team.sellerId }, query }, body: { role: role as components["schemas"]["TeamInvitationIn"]["role"], name } })
    : browserApi.POST("/api/v1/admin/staff/invitations", { params: { query }, body: { role: role as components["schemas"]["StaffRole"], name } });
}

function confirm(team: Team, id: string) {
  return team.kind === "shop"
    ? browserApi.POST("/api/v1/seller/{seller_id}/invitations/{invitation_id}/confirm", { params: { path: { seller_id: team.sellerId, invitation_id: id } } })
    : browserApi.POST("/api/v1/admin/staff/invitations/{invitation_id}/confirm", { params: { path: { invitation_id: id } } });
}

function cancel(team: Team, id: string) {
  return team.kind === "shop"
    ? browserApi.DELETE("/api/v1/seller/{seller_id}/invitations/{invitation_id}", { params: { path: { seller_id: team.sellerId, invitation_id: id } } })
    : browserApi.DELETE("/api/v1/admin/staff/invitations/{invitation_id}", { params: { path: { invitation_id: id } } });
}

/** What is typed for a new link. */
const FIELDS = ["role", "name"] as const;

export function TeamInvitations({ asks, me, signIn, team, roles, places, cannot, needsName, invitations, roleWords, roleLabel, lang, t }: {
  /** What is said when it asks once more who does it. */
  asks: AskWords;
  /** Whose page it is, and the address for a new sign-in that leads back here. */
  me: string;
  signIn?: string;
  team: Team;
  /** The roles that can be given today, as the API says. */
  roles: string[];
  /** For a shop: how many places its plan has, and how many are free. */
  places: { free: number; seats: number } | null;
  /** Why no link can be made now, in words. */
  cannot: string | null;
  /** The reader's account has no name yet: the person they invite sees who invites them. */
  needsName: boolean;
  invitations: Invitation[];
  roleWords: Record<string, string>;
  roleLabel: string;
  lang: Locale;
  t: T;
}) {
  const i = t.invite;
  const { busy, act } = useActing();
  const ask = useAskAgain(team.kind === "staff" ? { prove: proveStaff } : {});
  const form = useRef<HTMLFormElement>(null);
  const step = team.kind === "shop" ? `invite:${team.sellerId}` : "invite";
  useEffect(() => {
    // Back from a new sign-in (D-190).
    const typed = takeStep(me, step);
    if (typed && form.current) putBack(form.current, typed, FIELDS);
  }, [me, step]);
  const [made, setMade] = useState<{ id: string; link: string; expiresAt: string } | null>(null);
  const [copy, setCopy] = useState<"none" | "copied" | "failed">("none");
  const [problem, setProblem] = useState<{ at: string; code: string; text: string } | null>(null);
  const [done, setDone] = useState<string | null>(null);
  const word = (role: string) => roleWords[role] ?? role;
  const whoIs = (one: Invitation) => one.accepted_by?.name ?? one.accepted_by?.phone ?? one.accepted_by?.email ?? i.unnamed;

  /** `lets`: it lets somebody in, and may ask first who does it. Ending a link never waits for that. */
  const go = (at: string, run: () => Promise<{ error?: unknown }>, words?: string, lets = true): Promise<void> => act(async () => {
    setProblem(null);
    setDone(null);
    const answer = lets ? await ask.run(run, { at, again: () => void go(at, run, words) }) : await run();
    if (!answer) return false;
    const { error } = answer;
    if (error) {
      const code = errorCode(error);
      setProblem({ at, code, text: apiErrorText(t, code) });
      // What MarkX refuses is not as this page says any more: somebody was
      // faster, or the answer to an earlier tap was lost. It is read again.
      return !isConnectionProblem(code);
    }
    if (words) setDone(words);
    // A link that was ended or confirmed leads nowhere any more.
    setMade((now) => (now?.id === at ? null : now));
    return true;
  });
  const newLink = (role: string, name: string | null) => go("make", async () => {
    setMade(null);
    setCopy("none");
    const { data, error } = await make(team, role, name, lang);
    const link = safeTeamLink(data?.link, window.location.origin);
    if (data && link) setMade({ id: data.invitation.id, link, expiresAt: data.invitation.expires_at });
    return { error };
  });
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
  const notice = (at: string, quiet = false) => problem?.at === at ? <ProblemNotice code={problem.code} text={problem.text} busy={busy} quiet={quiet} /> : null;
  // About an invitation that is not in the list any more, or a link that
  // cannot be made any more: it stands above, unless the page says the same.
  // It was read out where it stood first.
  const above = problem && (problem.at === "make" ? cannot !== null && cannot !== problem.text : !invitations.some((one) => one.id === problem.at)) ? notice(problem.at, true) : null;

  const open = invitations.length ? (
    <div className="space-y-2">
      <h3 className="font-bold">{i.open}</h3>
      <ul className="space-y-3">
        {invitations.map((one) => {
          const who = whoIs(one);
          // For whoever made the link and nobody else, as the API answers too.
          const person = one.mine ? one.accepted_by : null;
          // Nothing but a name stands for them, and anyone can type a name.
          const unproven = person !== null && !person.phone_last4 && !person.email;
          const whoId = `accepted-${one.id}`;
          // Under the name, what says that it is really them.
          const details = [person?.name ? person.phone : null, person?.phone ? null : person?.phone_last4 ? `…${person.phone_last4}` : null, person?.name || person?.phone ? person?.email : null].filter(Boolean);
          const end = () => void go(one.id, () => cancel(team, one.id), i.ended, false);
          return (
            <li key={one.id} className="space-y-2 rounded-card border border-line p-3" data-invitation-state={one.status}>
              <p className="flex flex-wrap items-center justify-between gap-2">
                <Mark>{word(one.role)}</Mark>
                <span className="text-sm text-slate">{one.mine ? i.madeByYou : one.invited_by ? fill(i.madeBy, { name: one.invited_by }) : i.madeByOther}</span>
              </p>
              {person ? (
                <>
                  <p id={whoId} className="font-semibold wrap-anywhere">{fill(i.accepted, { who })}</p>
                  {details.map((detail) => <p key={detail} className="text-sm text-slate wrap-anywhere">{detail}</p>)}
                  {unproven ? <Note tone="problem" className="text-sm font-semibold" data-unproven="">{i.unproven}</Note> : <p className="text-sm">{i.doubt}</p>}
                </>
              ) : one.status === "accepted" ? (
                <p className="font-semibold wrap-anywhere" data-accepted-other="">{fill(i.acceptedOther, { maker: one.invited_by ?? i.unnamedMaker })}</p>
              ) : <p>{i.pending}</p>}
              <p className="text-sm text-slate">{fill(t.link.expires, { time: formatDateTime(one.expires_at, lang) })}</p>
              <div className="flex flex-wrap gap-2">
                {/* Both say of whom, for whoever goes by ear. */}
                {person ? (
                  <button type="button" disabled={busy} aria-describedby={whoId} className={BUTTON} data-confirm="" onClick={() => void go(one.id, () => confirm(team, one.id), fill(team.kind === "shop" ? i.inTeam : i.inStaff, { who }))}>{i.confirm}</button>
                ) : null}
                <button type="button" disabled={busy} aria-describedby={person ? whoId : undefined} className={person ? BUTTON_QUIET : BUTTON_DANGER} data-end="" onClick={end}>{person ? i.notThem : i.cancel}</button>
              </div>
              <AskAgain ask={ask} at={one.id} words={asks} own back={signIn} busy={busy} />
              {notice(one.id)}
            </li>
          );
        })}
      </ul>
    </div>
  ) : null;
  // Somebody has accepted and waits for whoever reads this: that comes first.
  const waits = invitations.some((one) => one.mine && one.accepted_by);
  // The link just made, until somebody has used it.
  const fresh = made && !invitations.some((one) => one.id === made.id && one.status === "accepted") ? made : null;

  return (
    <section aria-labelledby="invite-title" className={`${CARD} space-y-4 p-4`} data-invitations="">
      <h2 id="invite-title" className="text-lg font-extrabold">{i.title}</h2>
      {done ? <DoneLine words={done} /> : null}
      {above}
      {waits ? open : null}
      <p className="text-slate">{team.kind === "shop" ? i.shopLead : i.staffLead}</p>
      {cannot ? <p className="font-semibold" data-cannot-invite="">{cannot}</p> : (
        <form
          ref={form}
          // It may ask for a password (D-190): never into the address.
          method="post"
          className="space-y-3"
          onSubmit={(event) => {
            event.preventDefault();
            const form = new FormData(event.currentTarget);
            void newLink(String(form.get("role") ?? ""), String(form.get("name") ?? "").trim() || null);
          }}
        >
          {roles.length === 1 ? (
            <>
              <input type="hidden" name="role" value={roles[0]} />
              <p className="font-semibold">{fill(i.roleIs, { role: word(roles[0] ?? "") })}</p>
            </>
          ) : (
            <label className="block space-y-1">
              <span className="block font-semibold">{roleLabel}</span>
              <select name="role" defaultValue={roles.includes("support") ? "support" : roles[0]} className={FIELD}>
                {roles.map((role) => <option key={role} value={role}>{word(role)}</option>)}
              </select>
            </label>
          )}
          {needsName ? (
            <label className="block space-y-1">
              <span className="block font-semibold">{i.yourName}</span>
              <input name="name" required maxLength={100} autoComplete="name" className={FIELD} />
            </label>
          ) : null}
          {places ? <p className="text-sm text-slate" data-places="">{fill(i.places, { free: places.free, seats: places.seats })}</p> : null}
          <AskAgain ask={ask} at="make" words={asks} back={signIn} keep={{ who: me, step, values: () => (form.current ? valuesOf(form.current, FIELDS) : {}) }} />
          {ask.at === "make" && ask.needs === "sign_in" ? null : <button type="submit" disabled={busy} className={BUTTON}>{i.make}</button>}
          {notice("make")}
        </form>
      )}
      {fresh ? (
        // Not atomic: "Copied." alone is read out, not the whole link again.
        <Note tone="ask" strong as="section" role="status" aria-atomic="false" className="space-y-2">
          <h3 className="font-bold">{i.madeTitle}</h3>
          <Note className="break-all text-sm" data-team-link="">{fresh.link}</Note>
          <p className="text-sm">{i.madeLead}</p>
          <p className="text-sm text-slate">{fill(t.link.expires, { time: formatDateTime(fresh.expiresAt, lang) })}</p>
          <button type="button" className={BUTTON_QUIET} onClick={() => void copyLink(fresh.link)}>{t.link.copy}</button>
          {copy === "copied" ? <p className="text-sm font-semibold text-highland">{t.link.copied}</p> : null}
          {copy === "failed" ? <p className="text-sm font-semibold">{t.link.copyFailed}</p> : null}
        </Note>
      ) : null}
      {waits ? null : open}
    </section>
  );
}
