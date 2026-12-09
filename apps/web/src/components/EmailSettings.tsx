"use client";

import { useRouter } from "next/navigation";
import { type ReactNode, useState } from "react";

import { browserApi, errorCode } from "@/lib/api/browser";
import { emailProblem, hintFor } from "@/lib/email-sign-in";
import type { Messages } from "@/lib/i18n";

import { ProblemNotice } from "./Resilience";

// "How you sign in" on the account page (D-119): someone who signs in with
// Telegram adds an email address and a password to the same account; someone
// with a password changes it. The API decides whether the current password
// is needed (not just after a sign-in with Telegram, P-119-11) and refuses an
// address another account has.

type T = Pick<Messages, "email" | "apiErrors">;

const input = "min-h-12 w-full rounded-card border border-line bg-white px-3";
const button = "min-h-12 rounded-card bg-highland px-5 font-bold text-white disabled:opacity-60";

function SettingsForm({ t, label, done, onSubmit, children }: { t: T; label: string; done: string; onSubmit: (form: FormData) => Promise<{ error?: unknown }>; children: ReactNode }) {
  const router = useRouter();
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<{ ok: boolean; text: string; code: string } | null>(null);
  return (
    <form
      className="space-y-3"
      onSubmit={async (event) => {
        event.preventDefault();
        const element = event.currentTarget;
        setBusy(true);
        setMessage(null);
        const { error } = await onSubmit(new FormData(element));
        setBusy(false);
        if (error) return setMessage({ ok: false, text: emailProblem(t, error), code: errorCode(error) });
        element.reset();
        setMessage({ ok: true, text: done, code: "" });
        router.refresh();
      }}
    >
      {children}
      <button type="submit" disabled={busy} className={button}>{label}</button>
      {message?.ok ? <p role="status" className="font-semibold text-highland">{message.text}</p> : null}
      {message && !message.ok ? <ProblemNotice code={message.code} text={message.text} retry="submit" busy={busy} /> : null}
    </form>
  );
}

function Field({ label, hint, hintId, children }: { label: string; hint?: string; hintId?: string; children: ReactNode }) {
  return (
    <label className="block space-y-1">
      <span className="block text-sm font-semibold">{label}</span>
      {children}
      {hint ? <span id={hintId} className="block text-sm text-slate">{hint}</span> : null}
    </label>
  );
}

function value(form: FormData, name: string): string {
  return String(form.get(name) ?? "");
}

export function AddEmailForm({ t, minLength }: { t: T; minLength: number }) {
  const e = t.email;
  const hint = hintFor(e, minLength);
  return (
    <SettingsForm
      t={t}
      label={e.add}
      done={e.added}
      onSubmit={(form) => browserApi.POST("/api/v1/me/email", { body: { email: value(form, "email"), password: value(form, "password") } })}
    >
      <Field label={e.email}>
        <input name="email" type="email" inputMode="email" autoComplete="email" autoCapitalize="none" spellCheck={false} required maxLength={320} className={input} />
      </Field>
      <Field label={e.password} hint={hint} hintId="add-password-hint">
        <input name="password" type="password" autoComplete="new-password" required maxLength={256} aria-describedby={hint ? "add-password-hint" : undefined} className={input} />
      </Field>
    </SettingsForm>
  );
}

// `telegramRecovery`: this account's Telegram is connected on a server that
// has Telegram, so a Telegram sign-in opens this same account. Without it,
// "Forgot it?" points to MarkX support, never to Telegram, which would make
// a second account (D-119).
export function ChangePasswordForm({ t, minLength, needsCurrent, telegramRecovery }: { t: T; minLength: number; needsCurrent: boolean; telegramRecovery: boolean }) {
  const e = t.email;
  const hint = hintFor(e, minLength);
  return (
    <SettingsForm
      t={t}
      label={e.change}
      done={e.changed}
      onSubmit={(form) =>
        browserApi.POST("/api/v1/me/password", {
          body: { ...(needsCurrent ? { current_password: value(form, "current_password") } : {}), new_password: value(form, "new_password") },
        })
      }
    >
      <h3 className="font-bold">{e.changeTitle}</h3>
      {needsCurrent ? (
        <Field label={e.currentPassword}>
          <input name="current_password" type="password" autoComplete="current-password" required maxLength={256} className={input} />
        </Field>
      ) : (
        <p className="text-sm font-semibold text-pine">{e.changeWithTelegram}</p>
      )}
      <Field label={e.newPassword} hint={hint} hintId="change-password-hint">
        <input name="new_password" type="password" autoComplete="new-password" required maxLength={256} aria-describedby={hint ? "change-password-hint" : undefined} className={input} />
      </Field>
      {needsCurrent ? <p className="text-sm text-slate">{telegramRecovery ? e.changeForgot : e.changeForgotNoTelegram}</p> : null}
    </SettingsForm>
  );
}
