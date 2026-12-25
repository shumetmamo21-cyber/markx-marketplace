"use client";

import { useRouter } from "next/navigation";
import { type ReactNode, useState } from "react";

import { accountHref } from "@/lib/account-parts";
import { browserApi, errorCode } from "@/lib/api/browser";
import { emailProblem, hintFor, type RecoverWords, recoveryCodeDigits, type RegisterWords, type SignInWords } from "@/lib/email-sign-in";
import type { ErrorTexts, Locale } from "@/lib/i18n";
import { rulesChanged } from "@/lib/rules-changed";
import { safeNext } from "@/lib/safe-next";

import { PageLink } from "./PageLink";
import { ProblemNotice } from "./Resilience";
import { REGISTER_ACTION, TurnstileWidget } from "./TurnstileWidget";

// Email and password, for everyone (D-119): signing in, making an account,
// and choosing a new password with a code from MarkX staff. The API sets the
// session cookie on its answer; the page then moves on and reloads its data.
// The API decides everything: these forms send what the person typed and
// show its answer in words. `method="post"`: a form sent before the page's
// scripts run (a slow phone that fills in the password by itself) then loads
// the page again, and never puts the password into its address.

// Each form gets only its own words (`signInWords` and the others).
type T<Words> = ErrorTexts & { email: Words };
type Problem = { code: string; text: string } | null;

export const input = "min-h-12 w-full rounded-card border border-line bg-white px-4 text-lg";
export const primary = "min-h-12 w-full rounded-card bg-highland px-5 py-1.5 text-lg font-bold text-white hover:bg-pine disabled:opacity-60";

export function Field({ label, hint, hintId, children }: { label: string; hint?: string; hintId?: string; children: ReactNode }) {
  return (
    <label className="block space-y-1">
      <span className="font-semibold">{label}</span>
      {children}
      {hint ? <span id={hintId} className="block text-sm text-slate">{hint}</span> : null}
    </label>
  );
}

export function EmailField({ label }: { label: string }) {
  return (
    <Field label={label}>
      <input name="email" type="email" inputMode="email" autoComplete="email" autoCapitalize="none" spellCheck={false} required maxLength={320} className={input} />
    </Field>
  );
}

function text(form: FormData, name: string): string {
  return String(form.get(name) ?? "");
}

/** "Continue with email": the main way to sign in (D-119). */
export function EmailSignInForm({ lang, t, next }: { lang: Locale; t: T<SignInWords>; next: string }) {
  const router = useRouter();
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState<Problem>(null);
  const e = t.email;
  return (
    <form
      method="post"
      className="space-y-4"
      onSubmit={async (event) => {
        event.preventDefault();
        const form = new FormData(event.currentTarget);
        setBusy(true);
        setProblem(null);
        const { error } = await browserApi.POST("/api/v1/auth/email/sign-in", {
          body: { email: text(form, "email"), password: text(form, "password") },
        });
        if (error) {
          setBusy(false);
          return setProblem({ code: errorCode(error), text: emailProblem(t, error) });
        }
        // Checked again here, so this form is safe whoever renders it (SEC-1).
        router.replace(safeNext(next, `/${lang}/orders`));
        router.refresh();
      }}
    >
      <EmailField label={e.email} />
      <Field label={e.password}>
        <input name="password" type="password" autoComplete="current-password" required maxLength={256} className={input} />
      </Field>
      {problem ? <ProblemNotice code={problem.code} text={problem.text} retry="submit" busy={busy} className="font-semibold text-clay" /> : null}
      <button type="submit" disabled={busy} className={primary}>{busy ? e.continuing : e.continue}</button>
      <p>
        <PageLink href={`/${lang}/forgot-password`} className="inline-flex min-h-12 items-center font-semibold text-pine underline">{e.forgot}</PageLink>
      </p>
    </form>
  );
}

/** A new account: name, email and password (D-119). With a Turnstile site
 * key the "are you a person" check comes first, solved for this action.
 * `emailOn`: this server sends email, so a link that confirms the address goes
 * out (D-122). Without it, `telegram` says whether this server can connect
 * Telegram, the first way to recover an account then; without both the note
 * names MarkX support instead. `rules`: the sentence with the links to MarkX's rules
 * (D-153), and `rulesSeen` the versions it shows, which go along with the form. */
export function RegisterForm({ lang, t, next, minLength, siteKey, telegram, emailOn, rules, rulesSeen }: { lang: Locale; t: T<RegisterWords>; next: string; minLength: number; siteKey?: string; telegram: boolean; emailOn: boolean; rules: ReactNode; rulesSeen: Record<string, number> }) {
  const router = useRouter();
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState<Problem>(null);
  const [botToken, setBotToken] = useState<string | null>(null);
  const [botReset, setBotReset] = useState(0);
  const e = t.email;
  const hint = hintFor(e, minLength);
  return (
    <form
      method="post"
      className="space-y-4"
      onSubmit={async (event) => {
        event.preventDefault();
        if (siteKey && !botToken) return setProblem({ code: "bot_check", text: e.botCheck });
        const form = new FormData(event.currentTarget);
        setBusy(true);
        setProblem(null);
        const { error } = await browserApi.POST("/api/v1/auth/email/register", {
          body: {
            name: text(form, "name").trim(),
            email: text(form, "email"),
            password: text(form, "password"),
            language: lang,
            rules_seen: rulesSeen,
            ...(botToken ? { bot_token: botToken } : {}),
          },
        });
        // A token is good once: ask for a fresh one whatever the answer.
        if (siteKey) setBotReset((n) => n + 1);
        if (error) {
          setBusy(false);
          if (rulesChanged(errorCode(error))) router.refresh(); // what was typed stays (D-155)
          return setProblem({ code: errorCode(error), text: emailProblem(t, error) });
        }
        router.replace(safeNext(next, `/${lang}/account`));
        router.refresh();
      }}
    >
      <Field label={e.name}>
        <input name="name" autoComplete="name" required maxLength={100} className={input} />
      </Field>
      <EmailField label={e.email} />
      <Field label={e.password} hint={hint} hintId="password-hint">
        <input name="password" type="password" autoComplete="new-password" required maxLength={256} aria-describedby={hint ? "password-hint" : undefined} className={input} />
      </Field>
      {siteKey ? <TurnstileWidget siteKey={siteKey} resetKey={botReset} onToken={setBotToken} action={REGISTER_ACTION} /> : null}
      {rules}
      {problem ? <ProblemNotice code={problem.code} text={problem.text} retry="submit" busy={busy} className="font-semibold text-clay" /> : null}
      <button type="submit" disabled={busy} className={primary}>{busy ? e.creating : e.create}</button>
      {emailOn ? <p className="text-sm text-slate">{e.confirmNote}</p> : <p className="text-sm text-slate">{telegram ? e.notConfirmedNote : e.notConfirmedNoteNoTelegram}</p>}
    </form>
  );
}

/** "Forgot password" through MarkX staff (D-119): the email address, the
 * code staff gave, and a new password. The person is signed in afterwards. */
export function RecoverForm({ lang, t, minLength }: { lang: Locale; t: T<RecoverWords>; minLength: number }) {
  const router = useRouter();
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState<Problem>(null);
  const e = t.email;
  const hint = hintFor(e, minLength);
  return (
    <form
      method="post"
      className="space-y-4"
      onSubmit={async (event) => {
        event.preventDefault();
        const form = new FormData(event.currentTarget);
        setBusy(true);
        setProblem(null);
        const { error } = await browserApi.POST("/api/v1/auth/email/recover", {
          body: { email: text(form, "email"), code: recoveryCodeDigits(text(form, "code")), new_password: text(form, "new_password") },
        });
        if (error) {
          setBusy(false);
          return setProblem({ code: errorCode(error), text: emailProblem(t, error) });
        }
        router.replace(`${accountHref(lang, "security")}#sign-in-ways`);
        router.refresh();
      }}
    >
      <EmailField label={e.email} />
      <Field label={e.code} hint={e.codeHint} hintId="code-hint">
        <input name="code" inputMode="numeric" autoComplete="one-time-code" required maxLength={32} aria-describedby="code-hint" className={`${input} tracking-[0.2em]`} />
      </Field>
      <Field label={e.newPassword} hint={hint} hintId="new-password-hint">
        <input name="new_password" type="password" autoComplete="new-password" required maxLength={256} aria-describedby={hint ? "new-password-hint" : undefined} className={input} />
      </Field>
      {problem ? <ProblemNotice code={problem.code} text={problem.text} retry="submit" busy={busy} className="font-semibold text-clay" /> : null}
      <button type="submit" disabled={busy} className={primary}>{busy ? e.settingPassword : e.setPassword}</button>
    </form>
  );
}
