"use client";

import { type ReactNode, useEffect, useRef, useState } from "react";

import { useActing } from "@/lib/acting";
import { browserApi, errorCode } from "@/lib/api/browser";
import type { components } from "@/lib/api/schema";
import { formatDateTime } from "@/lib/format";
import { apiErrorText, type ErrorTexts, fill, type Locale, type Messages } from "@/lib/i18n";
import { qrSvg } from "@/lib/qr";
import { safeKeyAddress } from "@/lib/staff-key-words";
import { BUTTON, BUTTON_QUIET, FIELD, HEADING } from "@/lib/ui";

import { CopyOnce } from "../CopyOnce";
import { DoneLine } from "../DoneLine";
import { Note } from "../Note";
import { ProblemNotice } from "../Resilience";

// A member of staff changes their own password and authenticator (D-151). The API decides
// everything. The new key comes in one answer, stands here until it is used, and is kept
// nowhere on the phone: not in the address, not in its storage.

export type KeyTexts = Pick<Messages, "staffKeys"> & ErrorTexts;
type Key = components["schemas"]["NewAuthenticatorOut"];
type Problem = { code: string; text: string };

const PASSWORD_MIN = 12;
const text = (form: FormData, name: string) => String(form.get(name) ?? "");
const code = "max-w-40 tracking-widest";

function Field({ label, hint, children }: { label: string; hint?: string; children: ReactNode }) {
  return (
    <label className="block space-y-1">
      <span className="block font-semibold">{label}</span>
      {children}
      {hint ? <span className="block text-sm text-slate">{hint}</span> : null}
    </label>
  );
}

const Code = ({ name }: { name: string }) => (
  <input name={name} inputMode="numeric" autoComplete="one-time-code" required pattern="[0-9]{6}" maxLength={6} className={`${FIELD} ${code}`} />
);

export function StaffPasswordForm({ t }: { t: KeyTexts }) {
  const k = t.staffKeys;
  const { busy, act } = useActing({ reads: false });
  const [problem, setProblem] = useState<Problem | null>(null);
  const [done, setDone] = useState(false);
  return (
    <form
      method="post"
      className="space-y-4"
      onSubmit={(event) => {
        event.preventDefault();
        const written = event.currentTarget;
        const form = new FormData(written);
        void act(async () => {
          setProblem(null);
          setDone(false);
          if (text(form, "new_password") !== text(form, "new_again")) {
            setProblem({ code: "validation_failed", text: k.newDiffers });
            return false;
          }
          const { error } = await browserApi.POST("/api/v1/admin/my-sign-in/password", {
            body: { password: text(form, "password"), totp_code: text(form, "code").trim(), new_password: text(form, "new_password") },
          });
          if (error) {
            setProblem({ code: errorCode(error), text: apiErrorText(t, errorCode(error)) });
            return false;
          }
          written.reset();
          setDone(true);
          return true;
        });
      }}
    >
      <NewPassword k={k} />
      <Field label={k.current}>
        <input name="password" type="password" autoComplete="current-password" required maxLength={256} className={FIELD} />
      </Field>
      <Field label={k.code} hint={k.codeHint}><Code name="code" /></Field>
      {problem ? <ProblemNotice code={problem.code} text={problem.text} /> : null}
      <button type="submit" disabled={busy} className={`${BUTTON} max-w-full wrap-anywhere`}>{k.savePassword}</button>
      {done ? <DoneLine words={k.passwordDone} /> : null}
    </form>
  );
}

/** The new key, for the one phone there is as well as for another: the button that opens the
 * app, the key as text, and the picture to scan. */
function NewKey({ made, lang, t }: { made: Key; lang: Locale; t: KeyTexts }) {
  const k = t.staffKeys;
  const address = safeKeyAddress(made.provisioning_uri);
  // Read out once, when it comes; never again, or it would take the keyboard away from
  // whoever types the code.
  const title = useRef<HTMLHeadingElement>(null);
  useEffect(() => title.current?.focus(), []);
  return (
    <Note tone="ask" strong as="section" aria-labelledby="new-key" data-new-key="" className="space-y-4">
      <div className="space-y-1">
        <h3 id="new-key" ref={title} tabIndex={-1} className={HEADING}>{k.keyTitle}</h3>
        <p>{k.keyLead}</p>
        <p className="text-sm text-slate">{fill(k.until, { time: formatDateTime(made.expires_at, lang) })}</p>
      </div>
      {address ? (
        <div className="space-y-1">
          <a href={address} className={`${BUTTON} max-w-full wrap-anywhere`}>{k.open}</a>
          <p className="text-sm text-slate">{k.openHint}</p>
        </div>
      ) : null}
      <div className="flex flex-col gap-4 sm:flex-row sm:items-start">
        <div className="min-w-0 flex-1 space-y-2">
          <h4 className="font-semibold">{k.keyText}</h4>
          {/* In fours to read; copied and read out as one. */}
          <p><code translate="no" className="text-lg font-bold">{made.totp_secret.match(/.{1,4}/g)?.map((four, at) => <span key={at} className="mr-2 inline-block">{four}</span>)}</code></p>
          <CopyOnce value={made.totp_secret} label={k.copy} t={k} />
        </div>
        {address ? (
          <div className="space-y-1 sm:w-48">
            {/* eslint-disable-next-line @next/next/no-img-element -- drawn here, sent nowhere */}
            <img src={`data:image/svg+xml,${encodeURIComponent(qrSvg(address, { title: k.qrAlt }))}`} alt={k.qrAlt} width={192} height={192} className="h-48 w-48 rounded-card border border-line bg-white" />
            <p className="text-sm text-slate">{k.scan}</p>
          </div>
        ) : null}
      </div>
      <p className="text-sm">{k.oldHint}</p>
    </Note>
  );
}

/** A new password typed twice, because nobody can see it: a slip would shut them out. */
const NewPassword = ({ k }: { k: KeyTexts["staffKeys"] }) => (
  <>
    <Field label={k.newPassword} hint={fill(k.newHint, { min: PASSWORD_MIN })}>
      <input name="new_password" type="password" autoComplete="new-password" required minLength={PASSWORD_MIN} maxLength={200} className={FIELD} />
    </Field>
    <Field label={k.newAgain}>
      <input name="new_again" type="password" autoComplete="new-password" required maxLength={200} className={FIELD} />
    </Field>
  </>
);

/** For somebody who forgot the staff password (D-158): a code from the authenticator, and the
 * new password twice. */
export function ForgottenPassword({ t, change }: { t: KeyTexts; change: (code: string, password: string) => Promise<{ error?: unknown }> }) {
  const k = t.staffKeys;
  const { busy, act } = useActing({ reads: false });
  const [problem, setProblem] = useState<Problem | null>(null);
  return (
    <form
      method="post"
      className="space-y-4"
      onSubmit={(event) => {
        event.preventDefault();
        const form = new FormData(event.currentTarget);
        void act(async () => {
          setProblem(null);
          if (text(form, "new_password") !== text(form, "new_again")) {
            setProblem({ code: "validation_failed", text: k.newDiffers });
            return false;
          }
          const { error } = await change(text(form, "code").trim(), text(form, "new_password"));
          // Nobody asks for the old password here.
          if (error) setProblem({ code: errorCode(error), text: errorCode(error) === "staff_credentials_invalid" ? k.wrongCode : apiErrorText(t, errorCode(error)) });
          return !error;
        });
      }}
    >
      <Field label={k.code} hint={k.codeHint}><Code name="code" /></Field>
      <NewPassword k={k} />
      {problem ? <ProblemNotice code={problem.code} text={problem.text} /> : null}
      <button type="submit" disabled={busy} className={`${BUTTON} max-w-full wrap-anywhere`}>{k.savePassword}</button>
    </form>
  );
}

/** A new authenticator, in two steps: `begin` proves who asks and gives the key, `confirm`
 * takes the first code from it. `withCode`: the old one is still there and has to give one.
 * `both`: the password was lost too, so there is none to prove; a new one comes with the
 * first code (D-158). */
export function NewAuthenticator({ lang, t, withCode, both = false, begin, confirm, done, over }: {
  lang: Locale;
  t: KeyTexts;
  withCode: boolean;
  both?: boolean;
  begin: (password: string, code: string) => Promise<{ data?: Key; error?: unknown }>;
  confirm: (code: string, password: string) => Promise<{ error?: unknown }>;
  done: ReactNode;
  /** The refusals after which nothing more can be done here. */
  over?: (code: string) => void;
}) {
  const k = t.staffKeys;
  const { busy, act } = useActing({ reads: false });
  const [made, setMade] = useState<Key | null>(null);
  const [problem, setProblem] = useState<Problem | null>(null);
  const [finished, setFinished] = useState(false);
  const refused = (error: unknown) => {
    const why = errorCode(error);
    // The key on the page can never count any more.
    if (why === "authenticator_setup_ended" || why === "authenticator_link_ended") setMade(null);
    setProblem({ code: why, text: apiErrorText(t, why) });
    over?.(why);
    return false;
  };
  if (finished) return done;
  const notice = problem ? <ProblemNotice code={problem.code} text={problem.text} /> : null;
  if (!made) {
    return (
      <form
        key="begin"
        method="post"
        className="space-y-4"
        onSubmit={(event) => {
          event.preventDefault();
          const form = new FormData(event.currentTarget);
          void act(async () => {
            setProblem(null);
            const { data, error } = await begin(text(form, "password"), text(form, "code").trim());
            if (error || !data) return refused(error);
            setMade(data);
            return true;
          });
        }}
      >
        {both ? null : (
          <Field label={k.current}>
            <input name="password" type="password" autoComplete="current-password" required maxLength={256} className={FIELD} />
          </Field>
        )}
        {withCode ? <Field label={k.code} hint={k.codeHint}><Code name="code" /></Field> : null}
        {notice}
        <button type="submit" disabled={busy} className={`${BUTTON} max-w-full wrap-anywhere`}>{k.begin}</button>
      </form>
    );
  }
  return (
    <div key="confirm" className="space-y-4">
      <NewKey made={made} lang={lang} t={t} />
      <form
        method="post"
        className="space-y-4"
        onSubmit={(event) => {
          event.preventDefault();
          const form = new FormData(event.currentTarget);
          void act(async () => {
            setProblem(null);
            if (both && text(form, "new_password") !== text(form, "new_again")) {
              setProblem({ code: "validation_failed", text: k.newDiffers });
              return false;
            }
            const { error } = await confirm(text(form, "new_code").trim(), text(form, "new_password"));
            if (error) return refused(error);
            setMade(null);
            setFinished(true);
            return true;
          });
        }}
      >
        {both ? <NewPassword k={k} /> : null}
        <Field label={k.newCode}><Code name="new_code" /></Field>
        {notice}
        <div className="flex flex-wrap gap-3">
          <button type="submit" disabled={busy} className={`${BUTTON} max-w-full wrap-anywhere`}>{both ? k.finishBoth : k.finish}</button>
          <button type="button" disabled={busy} onClick={() => { setMade(null); setProblem(null); }} className={`${BUTTON_QUIET} max-w-full wrap-anywhere`}>{k.again}</button>
        </div>
      </form>
    </div>
  );
}

/** On "My sign-in". */
export function MyNewAuthenticator({ lang, t }: { lang: Locale; t: KeyTexts }) {
  return (
    <NewAuthenticator
      lang={lang}
      t={t}
      withCode
      begin={(password, totp_code) => browserApi.POST("/api/v1/admin/my-sign-in/authenticator", { body: { password, totp_code } })}
      confirm={(totp_code) => browserApi.POST("/api/v1/admin/my-sign-in/authenticator/confirm", { body: { totp_code } })}
      done={<DoneLine words={t.staffKeys.authDone} />}
    />
  );
}
