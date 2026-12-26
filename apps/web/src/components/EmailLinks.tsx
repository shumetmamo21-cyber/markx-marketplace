"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useCallback, useEffect, useEffectEvent, useState, useSyncExternalStore } from "react";

import { accountHref } from "@/lib/account-parts";
import { browserApi, errorCode } from "@/lib/api/browser";
import { type EmailLinkKind, emailLink, forgetLink, keepOpened, putAway } from "@/lib/email-link";
import { type ConfirmWords, emailProblem, type ForgotWords, hintFor, type ResetWords } from "@/lib/email-sign-in";
import { type ErrorTexts, fill, type Locale } from "@/lib/i18n";
import { BUTTON_QUIET } from "@/lib/ui";

import { EmailField, Field, input, primary } from "./EmailForms";
import { Note } from "./Note";
import { ProblemNotice } from "./Resilience";
import { SignOutButton } from "./SignOutButton";
import { FORGOT_PASSWORD_ACTION, TurnstileWidget } from "./TurnstileWidget";

// Links by email (D-122), only where this server sends email: asking for one
// ("Forgot password?"), choosing a new password with it, and confirming an
// email address. Opening a link uses nothing up, since mail programs open
// links on their own to check them: only the button on its page does.

type T<Words> = ErrorTexts & { email: Words };
type Problem = { code: string; text: string };
/** A problem and the link it is about. */
type Said = Problem & { about: string };


/** "Forgot password?" by email. The API gives one answer whether or not an
 * account has the address, and so does this page. */
export function ForgotForm({ lang, t, minutes, siteKey }: { lang: Locale; t: T<ForgotWords>; minutes: number; siteKey?: string }) {
  const [busy, setBusy] = useState(false);
  const [asked, setAsked] = useState(false);
  const [problem, setProblem] = useState<Problem | null>(null);
  const [botToken, setBotToken] = useState<string | null>(null);
  const [botReset, setBotReset] = useState(0);
  const e = t.email;
  return (
    <form
      method="post"
      className="space-y-4"
      onSubmit={async (event) => {
        event.preventDefault();
        if (siteKey && !botToken) return setProblem({ code: "bot_check", text: e.botCheckForgot });
        const email = String(new FormData(event.currentTarget).get("email") ?? "");
        setBusy(true);
        setAsked(false);
        setProblem(null);
        const { error } = await browserApi.POST("/api/v1/auth/email/forgot", {
          body: { email, language: lang, ...(botToken ? { bot_token: botToken } : {}) },
        });
        // A token is good once: ask for a fresh one whatever the answer.
        if (siteKey) setBotReset((n) => n + 1);
        setBusy(false);
        if (error) return setProblem({ code: errorCode(error), text: emailProblem(t, error) });
        setAsked(true);
      }}
    >
      <EmailField label={e.email} />
      {siteKey ? <TurnstileWidget siteKey={siteKey} resetKey={botReset} onToken={setBotToken} action={FORGOT_PASSWORD_ACTION} /> : null}
      {problem ? <ProblemNotice code={problem.code} text={problem.text} retry="submit" busy={busy} className="font-semibold text-clay" /> : null}
      <button type="submit" disabled={busy} className={primary}>{busy ? e.askingLink : e.askLink}</button>
      {asked ? (
        <Note tone="good" strong role="status" className="space-y-2" data-link-asked="">
          <p className="font-semibold">{fill(e.linkAsked, { minutes })}</p>
          <p className="text-sm">{e.linkAskedNothing}</p>
        </Note>
      ) : null}
    </form>
  );
}

function onNewLink(kind: EmailLinkKind, change: () => void) {
  const opened = (event: HashChangeEvent) => {
    keepOpened(window, kind, event.newURL);
    change();
  };
  window.addEventListener("hashchange", opened);
  return () => window.removeEventListener("hashchange", opened);
}

/** The link this page was opened with: undefined until the page runs in the
 * browser (the server never sees it), null when there is none. */
export function useEmailLink(kind: EmailLinkKind): string | null | undefined {
  const listen = useCallback((change: () => void) => onNewLink(kind, change), [kind]);
  const token = useSyncExternalStore<string | null | undefined>(listen, () => emailLink(window, kind), () => undefined);
  // Every time the page is drawn, not only the first: signing out here makes
  // Next.js write the address the page was opened with back, link and all. And
  // one moment later, since it follows changes of the address only from then on.
  useEffect(() => {
    if (!token) return;
    const timer = setTimeout(() => putAway(window, kind), 0);
    return () => clearTimeout(timer);
  });
  return token;
}

/** What was said about the link the page has now. A refused link is forgotten,
 * and its refusal stays; another link opened in the same tab (only the part
 * after the "#" changes, so the page is not loaded again) starts afresh. */
function saidNow(said: Said | null, token: string | null | undefined): Problem | null {
  return said && (!token || token === said.about) ? said : null;
}

/** A new password with the link from the email. First the page shows whose
 * account the link opens: someone may have sent the link to their own account
 * to another person. That uses nothing up. The person is signed in afterwards,
 * as after a code from MarkX support. */
export function ResetPasswordForm({ lang, t, minLength }: { lang: Locale; t: T<ResetWords>; minLength: number }) {
  const router = useRouter();
  const token = useEmailLink("reset");
  const [busy, setBusy] = useState(false);
  const [said, setSaid] = useState<Said | null>(null);
  const [owner, setOwner] = useState<{ about: string; email: string } | null>(null);
  const [checks, setChecks] = useState(0);
  const [saved, setSaved] = useState(false);
  const e = t.email;
  const hint = hintFor(e, minLength);
  const problem = saidNow(said, token);

  const refused = (link: string, error: unknown) => {
    const code = errorCode(error);
    // Used, replaced or expired: it can never work again.
    if (code === "email_link_invalid") forgetLink(window, "reset");
    setSaid({ about: link, code, text: emailProblem(t, error) });
  };
  const checked = useEffectEvent((link: string, email: string | undefined, error: unknown) => {
    if (email) setOwner({ about: link, email });
    else refused(link, error);
  });
  // Once for each link, and again when the person presses "try again".
  useEffect(() => {
    if (!token) return;
    let wanted = true;
    void browserApi.POST("/api/v1/auth/email/reset/check", { body: { token } }).then(({ data, error }) => {
      if (wanted) checked(token, data?.email, error);
    });
    return () => {
      wanted = false;
    };
  }, [token, checks]);

  // Shown while the account page loads.
  if (saved) return <p role="status" className="font-semibold text-highland">{e.resetDone}</p>;
  if (problem?.code === "email_link_invalid" || token === null) {
    return (
      <div className="space-y-4" data-no-link={problem ? undefined : ""}>
        {problem ? <ProblemNotice code={problem.code} text={problem.text} /> : <p>{e.resetNoLink}</p>}
        <Link href={`/${lang}/forgot-password`} className={BUTTON_QUIET}>{e.askNewLink}</Link>
      </div>
    );
  }
  if (!token || owner?.about !== token) {
    return problem && token ? (
      <ProblemNotice
        code={problem.code}
        text={problem.text}
        retry={() => {
          setSaid(null);
          setChecks((n) => n + 1);
        }}
      />
    ) : (
      <p>{e.askingLink}</p>
    );
  }
  return (
    <form
      method="post"
      className="space-y-4"
      onSubmit={async (event) => {
        event.preventDefault();
        const password = String(new FormData(event.currentTarget).get("new_password") ?? "");
        setBusy(true);
        setSaid(null);
        const { error } = await browserApi.POST("/api/v1/auth/email/reset", { body: { token, new_password: password } });
        if (error) {
          setBusy(false);
          return refused(token, error);
        }
        setSaved(true);
        forgetLink(window, "reset");
        router.replace(`${accountHref(lang, "security")}#sign-in-ways`);
        router.refresh();
      }}
    >
      <p className="break-words">{fill(e.resetFor, { email: owner.email })}</p>
      <p className="text-slate">{e.resetLead}</p>
      <Field label={e.newPassword} hint={hint} hintId="reset-password-hint">
        <input name="new_password" type="password" autoComplete="new-password" required maxLength={256} aria-describedby={hint ? "reset-password-hint" : undefined} className={input} />
      </Field>
      {problem ? <ProblemNotice code={problem.code} text={problem.text} retry="submit" busy={busy} className="font-semibold text-clay" /> : null}
      <button type="submit" disabled={busy} className={primary}>{busy ? e.settingPassword : e.setPassword}</button>
    </form>
  );
}

/** Confirming the account's email address with the link from the email. The
 * link works only for someone signed in to the account that has the address
 * (P-122-7): `account` is the one signed in to, null when nobody is. The link
 * waits in this tab meanwhile, also through signing out and in. `recovers`: a
 * link by email now works when this account's password is forgotten. */
export function ConfirmEmail({ lang, t, account, signOut }: { lang: Locale; t: T<ConfirmWords>; account: { address: string | null; confirmed: boolean; recovers: boolean } | null; signOut: string }) {
  const router = useRouter();
  const token = useEmailLink("confirm");
  const [busy, setBusy] = useState(false);
  const [said, setSaid] = useState<Said | null>(null);
  const [done, setDone] = useState<{ recovers: boolean } | null>(null);
  const e = t.email;
  const problem = saidNow(said, token);
  const here = `/${lang}/confirm-email`;
  const signIn = `/${lang}/sign-in?next=${encodeURIComponent(here)}`;
  if (done || (token === null && account?.confirmed)) {
    return (
      <div className="space-y-4" data-email-confirmed="">
        <p role="status" className="text-lg font-bold text-highland">{e.confirmDone}</p>
        {(done ?? account)?.recovers ? <p>{e.confirmDoneLead}</p> : null}
        <Link href={`${accountHref(lang, "security")}#sign-in-ways`} className={BUTTON_QUIET}>{e.toAccount}</Link>
      </div>
    );
  }
  if (token === undefined) return <p>{e.askingLink}</p>; // for a moment, until the page runs
  if (token === null) {
    return (
      <div className="space-y-4" data-no-link="">
        <p>{e.confirmNoLink}</p>
        <Link href={`${accountHref(lang, "security")}#sign-in-ways`} className={BUTTON_QUIET}>{e.toAccount}</Link>
      </div>
    );
  }
  if (!account) {
    return (
      <div className="space-y-4" data-sign-in-first="">
        <p>{e.confirmSignIn}</p>
        <Link href={signIn} className={`${primary} inline-flex items-center justify-center`}>{e.signInInstead}</Link>
      </div>
    );
  }
  if (!account.address) {
    return (
      <div className="space-y-4" data-other-account="">
        <p>{e.confirmNoAddress}</p>
        <SignOutButton label={signOut} home={here} />
      </div>
    );
  }
  return (
    <div className="space-y-4">
      <p className="break-words">{fill(e.confirmLead, { email: account.address })}</p>
      {problem ? <ProblemNotice code={problem.code} text={problem.text} /> : null}
      <button
        type="button"
        disabled={busy}
        className={primary}
        onClick={async () => {
          setBusy(true);
          setSaid(null);
          const { data, error } = await browserApi.POST("/api/v1/me/email/confirm", { body: { token } });
          setBusy(false);
          if (error) return setSaid({ about: token, code: errorCode(error), text: emailProblem(t, error) });
          setDone({ recovers: data.email_recovery });
          forgetLink(window, "confirm");
          router.refresh();
        }}
      >
        {busy ? e.confirming : e.confirm}
      </button>
      {/* It may be another account's, or this is a staff session: signing out
          keeps the link and leads back here. */}
      {problem?.code === "email_link_invalid" || problem?.code === "customer_session_required" ? (
        <div className="flex flex-wrap items-start gap-3">
          {problem.code === "email_link_invalid" ? <Link href={`${accountHref(lang, "security")}#sign-in-ways`} className={BUTTON_QUIET}>{e.askNewLink}</Link> : null}
          <SignOutButton label={signOut} home={here} />
        </div>
      ) : null}
      {problem?.code === "not_authenticated" ? <Link href={signIn} className={BUTTON_QUIET}>{e.signInInstead}</Link> : null}
    </div>
  );
}
