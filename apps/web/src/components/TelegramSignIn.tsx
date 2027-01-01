"use client";

import { useRouter } from "next/navigation";
import { type ReactNode, useCallback, useEffect, useRef, useState } from "react";

import { browserApi, errorCode } from "@/lib/api/browser";
import { formatDateTime } from "@/lib/format";
import { apiErrorText, fill, type Locale, type Messages } from "@/lib/i18n";
import { rulesChanged } from "@/lib/rules-changed";
import { safeNext } from "@/lib/safe-next";
import { safeTelegramSignInLink, signInStep, type TelegramSignInState } from "@/lib/telegram-sign-in";
import { goOn } from "@/lib/go-on";

import { PageLink } from "./PageLink";
import { ProblemNotice } from "./Resilience";
import { TelegramCode } from "./TelegramCode";

// Signing in with Telegram (D-101, decision SI-1). One button opens the
// Telegram app on the phone; the person presses Start and shares their
// number with Telegram's own button; the bot shows them a code, and this
// page asks for it by itself (F-25, D-130). Only the right code, typed here,
// signs anybody in: a link passed on to somebody else is of no use. Nothing
// about Telegram is believed from this page: the API hears it from Telegram.
// The browser's private half of
// the sign-in is an HttpOnly cookie the page cannot read, so a reloaded tab
// (a low-memory phone often reloads it on the way back from Telegram)
// carries on where it was.
//
// F-35 (D-120): when no MarkX account has the person's Telegram account,
// nothing is made yet: this box asks "Create a new account" or "Sign in with
// email and connect Telegram" (the bot asks the same with two buttons), and
// the API makes or connects the account only once they choose.

type T = Pick<Messages, "auth" | "apiErrors" | "telegramCode">;

const POLL_MS = 2_500;
const primary = "inline-flex min-h-12 w-full items-center justify-center rounded-card bg-highland px-5 py-1.5 text-lg font-bold text-white disabled:opacity-60";
const field = "min-h-12 w-full rounded-card border border-line bg-white px-4 text-lg";
const secondary = "inline-flex min-h-12 w-full items-center justify-center rounded-card border border-highland px-4 py-1.5 font-semibold disabled:opacity-60";

// `label` and `quiet`: where email and password come first (D-119), the
// button reads "Continue with Telegram" and is the second, outlined choice.
// `rules` and `rulesSeen`: as for the form with an email address (D-153), beside "Create a
// new account".
// `unknown`: what is said in place of that question where an account must be there already
// (staff, D-160). `focused`: the button has the keyboard, after one press led here.
export function TelegramSignIn({ lang, t, next, label, quiet = false, rules, rulesSeen, unknown, focused }: { lang: Locale; t: T; next: string; label?: string; quiet?: boolean; rules?: ReactNode; rulesSeen?: Record<string, number>; unknown?: string; focused?: boolean }) {
  const g = t.auth.telegram;
  const startLabel = label ?? g.start;
  const router = useRouter();
  const [state, setState] = useState<TelegramSignInState>({ state: "none" });
  const [link, setLink] = useState<string | null>(null);
  const [starting, setStarting] = useState(false);
  const [checkFailed, setCheckFailed] = useState(false);
  const [problem, setProblem] = useState<{ code: string; text: string } | null>(null);
  const done = useRef(false);
  // An answer that was asked for before the code was sent says nothing new.
  const turn = useRef(0);
  const step = signInStep(state);
  const box = useRef<HTMLElement>(null);
  const [choice, setChoice] = useState<"ask" | "email" | null>(null);
  const [choosing, setChoosing] = useState(false);
  const [notConnected, setNotConnected] = useState<string | null>(null);

  const finish = useCallback(() => {
    done.current = true;
    // Checked again here, so this is safe whoever renders it (SEC-1).
    goOn(router, safeNext(next, `/${lang}/orders`));
  }, [lang, next, router]);

  const show = useCallback(
    (next: TelegramSignInState) => {
      setState(next);
      // Chosen in the bot before the code was typed here (D-130).
      if (next.state === "choosing" && next.choice === "email") setChoice((now) => now ?? "email");
      if (next.state === "signed_in") finish();
    },
    [finish],
  );

  const check = useCallback(async () => {
    if (done.current) return;
    const asked = turn.current;
    const { data, error } = await browserApi.POST("/api/v1/auth/telegram/sign-in/check", {});
    if (done.current || asked !== turn.current) return;
    if (error || !data) return setCheckFailed(true);
    setCheckFailed(false);
    show(data);
  }, [show]);

  // A sign-in this browser had already started (a reloaded tab) carries on.
  useEffect(() => {
    const id = setTimeout(() => void check(), 0);
    return () => clearTimeout(id);
  }, [check]);

  // A tab the phone threw away meanwhile starts at its top; the code is asked
  // for further down.
  const reloaded = step.status === "code" && link === null;
  useEffect(() => {
    if (reloaded) box.current?.scrollIntoView({ block: "center" });
  }, [reloaded]);

  // While Telegram has not confirmed, ask every few seconds and at once
  // when the person comes back to this tab from Telegram.
  useEffect(() => {
    if (!step.poll) return;
    const id = setInterval(() => void check(), POLL_MS);
    const onReturn = () => {
      if (document.visibilityState === "visible") void check();
    };
    document.addEventListener("visibilitychange", onReturn);
    window.addEventListener("focus", onReturn);
    return () => {
      clearInterval(id);
      document.removeEventListener("visibilitychange", onReturn);
      window.removeEventListener("focus", onReturn);
    };
  }, [step.poll, check]);

  async function start() {
    setStarting(true);
    setProblem(null);
    // On a slow network the answer to an earlier question ("is a sign-in waiting
    // in this browser?") may come after this one: "no" would take the new link
    // off the page again (D-136).
    turn.current += 1;
    const { data, error } = await browserApi.POST("/api/v1/auth/telegram/sign-in", { body: { language: lang } });
    turn.current += 1;
    setStarting(false);
    if (error || !data) {
      setProblem({ code: errorCode(error), text: apiErrorText(t, errorCode(error)) });
      // The answer that was put aside may have been "one is waiting": asked again.
      return void check();
    }
    setLink(safeTelegramSignInLink(data.link));
    setChoice(null);
    setState({ state: "waiting", expires_at: data.expires_at });
  }

  // F-25 (D-130): the code from the bot. Null: it could not be asked.
  async function enterCode(code: string): Promise<boolean | null> {
    setChoosing(true);
    setProblem(null);
    turn.current += 1;
    const { data, error } = await browserApi.POST("/api/v1/auth/telegram/sign-in/code", { body: { code } });
    turn.current += 1;
    setChoosing(false);
    if (error || !data) {
      setProblem({ code: errorCode(error), text: apiErrorText(t, errorCode(error)) });
      return null;
    }
    show(data);
    // The field is gone: someone who goes by keyboard or by ear is put on
    // what stands in its place.
    if (data.state !== "waiting_for_code") requestAnimationFrame(() => box.current?.querySelector<HTMLElement>("[data-next]")?.focus());
    return !data.wrong_code;
  }

  // F-35: "Create a new account".
  async function createAccount() {
    setChoosing(true);
    setProblem(null);
    const { data, error } = await browserApi.POST("/api/v1/auth/telegram/sign-in/create", { body: { rules_seen: rulesSeen } });
    setChoosing(false);
    if (error && rulesChanged(errorCode(error))) router.refresh(); // the question stays, with the new version (D-155)
    if (error || !data) return setProblem({ code: errorCode(error), text: apiErrorText(t, errorCode(error)) });
    show(data);
  }

  // F-35: "Sign in with email and connect Telegram".
  async function connectWithEmail(form: FormData) {
    setChoosing(true);
    setProblem(null);
    const { data, error } = await browserApi.POST("/api/v1/auth/telegram/sign-in/connect-email", {
      body: { email: String(form.get("email") ?? ""), password: String(form.get("password") ?? "") },
    });
    setChoosing(false);
    if (error || !data) return setProblem({ code: errorCode(error), text: apiErrorText(t, errorCode(error)) });
    done.current = true;
    if (data.telegram_connected) return finish();
    // Signed in to their account either way; Telegram was refused, in words.
    setNotConnected(data.reason ? g[`refused_${data.reason}`] : g.refused);
  }

  const refusal = state.state === "refused" && state.reason ? g[`refused_${state.reason}`] : g.refused;

  return (
    <section ref={box} aria-labelledby="telegram-sign-in" className="space-y-4 rounded-card border border-line bg-white p-5" data-telegram-sign-in={step.status}>
      <h2 id="telegram-sign-in" className="sr-only">{startLabel}</h2>
      {step.status === "start" ? (
        <button type="button" autoFocus={focused} onClick={start} disabled={starting} className={quiet ? secondary : primary}>
          {starting ? g.starting : startLabel}
        </button>
      ) : null}

      {step.status === "waiting" ? (
        <div className="space-y-3">
          {link ? (
            <>
              <p className="font-semibold">{g.steps}</p>
              <ol className="list-decimal space-y-1 pl-6">
                <li>{g.step1}</li>
                <li>{g.step2}</li>
                <li>{g.step3}</li>
                <li>{g.step4}</li>
              </ol>
              <a href={link} target="_blank" rel="noopener noreferrer" className={primary}>{g.open}</a>
            </>
          ) : (
            <p className="font-semibold">{g.continueInTelegram}</p>
          )}
          <p className="text-sm text-slate">{state.state === "waiting_for_phone" ? g.waitingForPhone : g.waiting}</p>
          {state.expires_at ? <p className="text-sm text-slate" suppressHydrationWarning>{fill(g.expiresAt, { time: formatDateTime(state.expires_at, lang) })}</p> : null}
          <button type="button" onClick={start} disabled={starting} className={secondary}>{g.startAgain}</button>
        </div>
      ) : null}

      {step.status === "code" ? (
        <div className="space-y-3">
          <TelegramCode t={t.telegramCode} lead={t.telegramCode.leadSignIn} submit={t.telegramCode.signIn} triesLeft={state.tries_left ?? null} busy={choosing} onCode={enterCode} />
          {state.expires_at ? <p className="text-sm text-slate" suppressHydrationWarning>{fill(g.expiresAt, { time: formatDateTime(state.expires_at, lang) })}</p> : null}
          <button type="button" onClick={start} disabled={starting || choosing} className={secondary}>{g.startAgain}</button>
        </div>
      ) : null}

      {step.status === "choosing" && unknown ? (
        <div className="space-y-3">
          <p tabIndex={-1} data-next="" className="font-semibold">{unknown}</p>
          <button type="button" onClick={start} disabled={starting} className={primary}>{g.startAgain}</button>
        </div>
      ) : step.status === "choosing" && notConnected === null ? (
        <div className="space-y-3">
          <p tabIndex={-1} data-next="" className="font-semibold">{g.choose_title}</p>
          <p className="text-sm text-slate">{g.choose_lead}</p>
          {choice !== "email" ? (
            <>
              {rules}
              <button type="button" onClick={createAccount} disabled={choosing} className={primary}>{g.choose_create}</button>
              <button type="button" onClick={() => setChoice("email")} disabled={choosing} className={secondary}>{g.choose_email}</button>
            </>
          ) : (
            <form
              method="post"
              className="space-y-3"
              onSubmit={(event) => {
                event.preventDefault();
                void connectWithEmail(new FormData(event.currentTarget));
              }}
            >
              <p className="text-sm">{g.connect_lead}</p>
              <label className="block space-y-1">
                <span className="font-semibold">{g.connect_email}</span>
                <input name="email" type="email" inputMode="email" autoComplete="email" autoCapitalize="none" spellCheck={false} required maxLength={320} className={field} />
              </label>
              <label className="block space-y-1">
                <span className="font-semibold">{g.connect_password}</span>
                <input name="password" type="password" autoComplete="current-password" required maxLength={256} className={field} />
              </label>
              <button type="submit" disabled={choosing} className={primary}>{choosing ? g.connecting : g.connect_submit}</button>
              <p>
                <PageLink href={`/${lang}/forgot-password`} className="inline-flex min-h-12 items-center font-semibold text-pine underline">{g.connect_forgot}</PageLink>
              </p>
              <button type="button" onClick={() => setChoice("ask")} disabled={choosing} className={secondary}>{g.choose_back}</button>
            </form>
          )}
        </div>
      ) : null}

      {notConnected !== null ? (
        <div className="space-y-3">
          <p role="alert" className="font-semibold text-clay">{g.not_connected}</p>
          <p>{notConnected}</p>
          <button type="button" onClick={finish} className={primary}>{g.continue}</button>
        </div>
      ) : null}

      {step.status === "expired" || step.status === "refused" ? (
        <div className="space-y-3">
          <p role="alert" tabIndex={-1} data-next="" className="font-semibold text-clay">{step.status === "expired" ? g.expired : refusal}</p>
          <button type="button" onClick={start} disabled={starting} className={primary}>{g.startAgain}</button>
        </div>
      ) : null}

      <p role="status" aria-live="polite" className={step.status === "code" ? "sr-only" : "font-semibold text-highland"}>{step.status === "signedIn" ? g.signedIn : step.status === "code" ? t.telegramCode.leadSignIn : ""}</p>
      {problem ? <ProblemNotice code={problem.code} text={problem.text} retry={step.status === "code" ? undefined : () => void start()} busy={starting} className="text-clay" /> : null}
      {checkFailed && step.poll ? <p role="alert" className="text-sm font-semibold text-clay">{g.checkFailed}</p> : null}
      {step.status === "start" ? <p className="text-sm text-slate">{g.noTelegram}</p> : null}
    </section>
  );
}
