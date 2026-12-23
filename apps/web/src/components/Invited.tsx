"use client";

import Link from "next/link";
import { type ReactNode, useEffect, useEffectEvent, useState } from "react";

import { useActing } from "@/lib/acting";
import { browserApi, errorCode } from "@/lib/api/browser";
import type { components } from "@/lib/api/schema";
import { forgetLink } from "@/lib/email-link";
import { formatDateTime } from "@/lib/format";
import { apiErrorText, type ErrorTexts, fill, type Locale, type Messages } from "@/lib/i18n";
import { listed, seenByTheInviter } from "@/lib/invited";
import { BUTTON, BUTTON_QUIET, FIELD } from "@/lib/ui";

import { AskFirst } from "./AskFirst";
import { DoneLine } from "./DoneLine";
import { useEmailLink } from "./EmailLinks";
import { Note } from "./Note";
import { ProblemNotice } from "./Resilience";
import { SignOutButton } from "./SignOutButton";

// An invitation to a team, as the invited person sees it (F-37, D-127). The
// API decides everything: who may accept, and what the link is worth. The
// link stays in this tab through signing in or making an account, and is sent
// to the API only in the body of a call, never in an address.

type View = components["schemas"]["TeamInvitationViewOut"];
type Problem = { code: string; text: string };
type T = {
  invited: Messages["invited"];
  apiErrors: ErrorTexts["apiErrors"];
  roles: { seller_member: Messages["labels"]["sellerRole"]; staff: Messages["labels"]["staffRole"] };
  worksUntil: string;
  oneMoment: string;
  signIn: string;
  createAccount: string;
  signOut: string;
};
export type InvitedPerson = { name: string | null; phone: string | null; email: string | null; staffSession: boolean };
/** The refusals that say something of the invitation the page can show itself. */
const MOVED_ON: readonly string[] = ["invitation_ended", "already_member", "already_staff", "staff_telegram_required", "staff_sign_in_again"];

export function Invited({ lang, t, me }: { lang: Locale; t: T; me: InvitedPerson | null }) {
  const i = t.invited;
  const token = useEmailLink("invitation");
  const [seen, setSeen] = useState<{ about: string; view: View } | null>(null);
  const [problem, setProblem] = useState<(Problem & { about: string }) | null>(null);
  const [ended, setEnded] = useState<{ about: string; words: string } | null>(null);
  const [asks, setAsks] = useState(0);
  const here = `/${lang}/invitation`;
  const next = encodeURIComponent(here);
  const account = me !== null && !me.staffSession;

  const refused = (link: string, error: unknown) => {
    const code = errorCode(error);
    // Used, cancelled, declined or too old: it can never work again.
    if (code === "invitation_ended") forgetLink(window, "invitation");
    setProblem({ about: link, code, text: apiErrorText(t, code) });
  };
  const answered = useEffectEvent((link: string, data: View | undefined, error: unknown) => {
    if (data) setSeen({ about: link, view: data });
    else refused(link, error);
  });
  // Once for each link and account, and again when the person tries again.
  useEffect(() => {
    if (!token || !account) return;
    let wanted = true;
    void browserApi.POST("/api/v1/me/team-invitation/view", { body: { token } }).then(({ data, error }) => {
      if (wanted) answered(token, data, error);
    });
    return () => {
      wanted = false;
    };
  }, [token, account, asks]);

  // The words of the end stay when the link has been forgotten.
  if (ended && (!token || token === ended.about)) return <DoneLine words={ended.words} />;
  if (token === undefined) return <p>{t.oneMoment}</p>;
  if (token === null) return problem ? <ProblemNotice code={problem.code} text={problem.text} /> : <p data-no-link="">{i.noLink}</p>;
  if (!me) {
    return (
      <div className="space-y-4" data-sign-in-first="">
        <p>{i.signInFirst}</p>
        <div className="flex flex-wrap gap-3">
          <Link href={`/${lang}/sign-in?next=${next}`} className={BUTTON}>{t.signIn}</Link>
          <Link href={`/${lang}/register?next=${next}`} className={BUTTON_QUIET}>{t.createAccount}</Link>
        </div>
      </div>
    );
  }
  if (me.staffSession) {
    return (
      <div className="space-y-4" data-staff-session="">
        <p>{i.staffSession}</p>
        <SignOutButton label={t.signOut} home={here} />
      </div>
    );
  }
  if (problem && problem.about === token) {
    return (
      <ProblemNotice
        code={problem.code}
        text={problem.text}
        retry={() => {
          setProblem(null);
          setAsks((n) => n + 1);
        }}
      />
    );
  }
  if (!seen || seen.about !== token) return <p>{t.oneMoment}</p>;
  return (
    <Answer
      key={token}
      lang={lang}
      t={t}
      me={me}
      view={seen.view}
      token={token}
      here={here}
      changed={(view) => setSeen({ about: token, view })}
      over={(words) => {
        forgetLink(window, "invitation");
        setEnded({ about: token, words });
      }}
      gone={(error) => refused(token, error)}
    />
  );
}

/** The invitation itself: who, to what, for which role; then the answer. */
function Answer({ lang, t, me, view, token, here, changed, over, gone }: {
  lang: Locale;
  t: T;
  me: InvitedPerson;
  view: View;
  token: string;
  here: string;
  changed: (view: View) => void;
  over: (words: string) => void;
  gone: (error: unknown) => void;
}) {
  const i = t.invited;
  const { busy, act } = useActing({ reads: false });
  const [asking, setAsking] = useState<boolean | null>(null);
  const [problem, setProblem] = useState<Problem | null>(null);
  // What the page says has come about here and now: then the words take the
  // place of the button for whoever listens. On a page opened again they
  // stand quietly.
  const [justNow, setJustNow] = useState(false);
  const say = (words: string, className: string) => (justNow ? <DoneLine words={words} className={className} /> : <p className={className}>{words}</p>);
  const staff = view.kind === "staff";
  const shop = view.shop_name ?? "";
  const roles: Record<string, string> = t.roles[view.kind];

  // What is refused because the invitation, or the person, is not what this
  // page says any more: it is looked at once more and shown as it is now.
  // "Ended" may only mean that the answer to an acceptance was lost.
  const failed = async (error: unknown) => {
    const code = errorCode(error);
    const refusal = { code, text: apiErrorText(t, code) };
    if (!MOVED_ON.includes(code)) {
      setProblem(refusal);
      return false;
    }
    const again = await browserApi.POST("/api/v1/me/team-invitation/view", { body: { token } });
    if (again.data) {
      // What the page shows now says it, and no problem from before stands
      // beside it; only an invitation that looks as it did says the refusal.
      setProblem(again.data.state === "open" && !again.data.cannot_accept ? refusal : null);
      setJustNow(true);
      changed(again.data);
    } else gone(again.error);
    return false;
  };
  const end = (words: string) => act(async () => {
    setProblem(null);
    const { error } = await browserApi.POST("/api/v1/me/team-invitation/decline", { body: { token } });
    if (error) return failed(error);
    over(words);
    return true;
  });
  const accept = (form?: FormData) => act(async () => {
    setProblem(null);
    const text = (name: string) => String(form?.get(name) ?? "").trim();
    const { data, error } = await browserApi.POST("/api/v1/me/team-invitation/accept", {
      body: { token, name: text("name") || null, password: staff ? String(form?.get("password") ?? "") : null, totp_code: staff ? text("code") : null },
    });
    if (error || !data) return failed(error);
    setJustNow(true);
    setAsking(null);
    changed(data);
    return true;
  });
  const notice = problem ? <ProblemNotice code={problem.code} text={problem.text} /> : null;

  if (view.state === "joined") {
    return (
      <div className="space-y-4" data-joined="">
        {say(staff ? i.joinedStaff : fill(i.joinedShop, { shop }), "font-semibold text-highland")}
        <Link href={staff ? `/${lang}/admin` : `/${lang}/seller/${view.seller_id}`} className={BUTTON}>{staff ? i.openStaff : i.openShop}</Link>
      </div>
    );
  }
  if (view.state === "made_by_you") return <p data-made-by-you="">{i.madeByYou}</p>;
  const head = (
    <>
      <p className="text-lg font-bold wrap-anywhere">
        {staff ? (view.invited_by ? fill(i.toStaff, { who: view.invited_by }) : i.toStaffBy) : view.invited_by ? fill(i.toShop, { who: view.invited_by, shop }) : fill(i.toShopBy, { shop })}
      </p>
      <p className="font-semibold">{fill(i.role, { role: roles[view.role] ?? view.role })}</p>
    </>
  );
  if (view.state === "waiting") {
    return (
      <div className="space-y-4" data-waiting="">
        {head}
        <Note tone="good" strong className="space-y-2">
          {say(i.waiting, "font-semibold text-highland")}
          <p className="text-sm">{i.waitingLead}</p>
        </Note>
        {asking ? (
          <AskFirst ask={i.takeBackAsk} yes={i.takeBackYes} no={i.declineNo} busy={busy} onYes={() => void end(i.takenBack)} onNo={() => setAsking(false)} />
        ) : (
          <button type="button" disabled={busy} autoFocus={asking === false} onClick={() => setAsking(true)} className={BUTTON_QUIET}>{i.takeBack}</button>
        )}
        {notice}
      </div>
    );
  }
  if (view.cannot_accept) {
    const why = { already_member: i.alreadyMember, already_staff: i.staffExists, staff_telegram_required: i.staffTelegram, staff_sign_in_again: i.staffAgain }[view.cannot_accept];
    return (
      <div className="space-y-4" data-cannot-accept={view.cannot_accept}>
        {head}
        {say(why, "font-semibold")}
        {view.cannot_accept.startsWith("staff_") ? <SignOutButton label={t.signOut} home={here} /> : null}
      </div>
    );
  }
  const decline = asking ? (
    <AskFirst ask={i.declineAsk} yes={i.declineYes} no={i.declineNo} busy={busy} onYes={() => void end(i.declined)} onNo={() => setAsking(false)} />
  ) : (
    <button type="button" disabled={busy} autoFocus={asking === false} onClick={() => setAsking(true)} className={BUTTON_QUIET}>{i.decline}</button>
  );
  const name = me.name ? null : (
    <label className="block space-y-1">
      <span className="block font-semibold">{i.yourName}</span>
      <input name="name" required maxLength={100} autoComplete="name" className={FIELD} />
    </label>
  );
  return (
    <div className="space-y-4" data-invited-to={view.kind}>
      {head}
      <p className="text-sm text-slate">{fill(t.worksUntil, { time: formatDateTime(view.expires_at, lang) })}</p>
      <p>{fill(i.sees, { details: listed(seenByTheInviter(me, staff, i), i.and, lang) })}</p>
      {staff ? (
        <StaffSetup t={t} token={token} busy={busy} begin={() => setProblem(null)} failed={failed} accept={accept} name={name} notice={notice} decline={decline} />
      ) : (
        <form
          method="post"
          className="space-y-4"
          onSubmit={(event) => {
            event.preventDefault();
            void accept(new FormData(event.currentTarget));
          }}
        >
          {name}
          {notice}
          {/* "Decline" opens its own question below the two; the form is only the yes. */}
          <button type="submit" disabled={busy} className={BUTTON}>{i.accept}</button>
        </form>
      )}
      {staff ? null : decline}
    </div>
  );
}

/** A future member of staff chooses their own password and authenticator
 * while accepting (blueprint C.5): whoever invited them never sees either.
 * The secret comes from the API's answer, stands here once, and is kept
 * nowhere on the phone. */
function StaffSetup({ t, token, busy, begin, failed, accept, name, notice, decline }: {
  t: T;
  token: string;
  busy: boolean;
  /** The words about the last thing tried end when the next one begins. */
  begin: () => void;
  failed: (error: unknown) => Promise<boolean>;
  accept: (form: FormData) => Promise<void>;
  name: ReactNode;
  notice: ReactNode;
  decline: ReactNode;
}) {
  const i = t.invited;
  const { busy: setting, act } = useActing({ reads: false });
  const [secret, setSecret] = useState<components["schemas"]["StaffSetupOut"] | null>(null);
  const setUp = () => act(async () => {
    begin();
    const { data, error } = await browserApi.POST("/api/v1/me/team-invitation/staff-setup", { body: { token } });
    if (error || !data) return failed(error);
    setSecret(data);
    return true;
  });
  // Two pages in one: each with a key of its own, or the button that stood
  // here would live on as "Decline", and keep the keyboard's place.
  if (!secret) {
    return (
      <div key="start" className="space-y-4">
        <p>{i.setupLead}</p>
        {notice}
        <button type="button" disabled={busy || setting} onClick={() => void setUp()} className={BUTTON}>{i.setupStart}</button>
        {decline}
      </div>
    );
  }
  return (
    <div key="secret" className="space-y-4" data-staff-setup="">
      <Note tone="ask" strong as="section" role="status" className="space-y-2">
        <h2 className="font-bold">{i.secretTitle}</h2>
        <p className="text-sm">{i.secretLead}</p>
        <p><code className="break-all text-lg font-bold">{secret.totp_secret}</code></p>
        <p className="text-sm">{i.secretUri}</p>
        <div className="flex flex-wrap gap-2">
          <a href={secret.provisioning_uri} className={BUTTON_QUIET}>{i.secretOpen}</a>
          <button type="button" disabled={busy || setting} onClick={() => void setUp()} className={BUTTON_QUIET}>{i.setupAgain}</button>
        </div>
      </Note>
      <form
        method="post"
        className="space-y-4"
        onSubmit={(event) => {
          event.preventDefault();
          void accept(new FormData(event.currentTarget));
        }}
      >
        {name}
        <label className="block space-y-1">
          <span className="block font-semibold">{i.password}</span>
          <input name="password" type="password" autoComplete="new-password" required minLength={12} maxLength={200} className={FIELD} />
        </label>
        <label className="block space-y-1">
          <span className="block font-semibold">{i.code}</span>
          <input name="code" inputMode="numeric" autoComplete="one-time-code" required pattern="[0-9]{6}" maxLength={6} className={`${FIELD} max-w-40`} />
        </label>
        {notice}
        <button type="submit" disabled={busy || setting} className={BUTTON}>{i.accept}</button>
      </form>
      {decline}
    </div>
  );
}
