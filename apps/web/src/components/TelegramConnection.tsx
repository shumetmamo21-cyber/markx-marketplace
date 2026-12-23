"use client";

import { useCallback, useEffect, useRef, useState, useSyncExternalStore } from "react";

import type { AccountFormTexts } from "@/lib/account-words";
import { useActing } from "@/lib/acting";
import { browserApi, errorCode } from "@/lib/api/browser";
import { formatDateTime } from "@/lib/format";
import { apiErrorText, fill, type Locale, type Messages } from "@/lib/i18n";
import { safeTelegramLink, type TelegramConnection as Connection, telegramPanel, type TelegramTone } from "@/lib/telegram";
import { BUTTON, BUTTON_DANGER, BUTTON_FINAL, BUTTON_QUIET, CARD, FIELD, HEADING } from "@/lib/ui";

import { ProblemNotice } from "./Resilience";
import { SignOutButton } from "./SignOutButton";
import { TelegramCode } from "./TelegramCode";

// The person's own Telegram connection (D-093). Every state comes from the
// API; the page never shows "connected" until the API says so. The one-time
// link exists only in this browser's memory: the API never shows it again.
// Opening it connects nothing: the bot shows a code, and this page asks for it
// (F-25, D-130). Beginning needs the account's password, unless the person
// signed in a moment ago; an account without a password signs in again.

type T = AccountFormTexts & Pick<Messages, "telegramCode">;

const POLL_MS = 3_000;
const TICK_MS = 5_000;
function subscribe(callback: () => void) {
  const id = setInterval(callback, TICK_MS);
  return () => clearInterval(id);
}
const clientNow = () => Math.floor(Date.now() / TICK_MS) * TICK_MS;
// On the server, trust the API's state; the browser then checks the expiry.
const serverNow = () => null;

const PILL: Record<TelegramTone, string> = {
  neutral: "border border-line bg-white text-ink",
  waiting: "bg-mint text-pine",
  good: "bg-highland text-white",
  bad: "bg-clay text-white",
};

/** `proof`: what beginning needs in this session, as the API says it (`GET
 * /me`). `signIn`: where someone signs in again, to come back here. */
export function TelegramConnection({ initial, lang, t, proof, signIn }: { initial: Connection; lang: Locale; t: T; proof: "none" | "password" | "sign_in"; signIn: string }) {
  const g = t.account.telegram;
  const [connection, setConnection] = useState<Connection>(initial);
  const [link, setLink] = useState<string | null>(null);
  const [requesting, setRequesting] = useState(false);
  const { busy, act } = useActing({ reads: false });
  const [confirming, setConfirming] = useState(false);
  const [problem, setProblem] = useState<{ code: string; text: string; retry: (() => void) | null } | null>(null);
  const [announcement, setAnnouncement] = useState<string | null>(null);
  const [checkFailed, setCheckFailed] = useState(false);
  const state = useRef(initial.state);
  // The page may have been open for longer than a sign-in counts as recent.
  const [needs, setNeeds] = useState(proof);
  const [password, setPassword] = useState("");
  // While a link or its code waits, a new one is asked for first: until then
  // nothing else on this page asks for a password (D-130).
  const [renewing, setRenewing] = useState(false);
  // An answer that was asked for before the code was sent says nothing new.
  const turn = useRef(0);
  const now = useSyncExternalStore(subscribe, clientNow, serverNow);
  const shown = telegramPanel(connection, { link, requesting, now: now ?? 0 });

  const show = useCallback(
    (next: Connection) => {
      if (next.state === "connected" && state.current !== "connected") setAnnouncement(g.nowConnected);
      if (next.state !== "connected" && state.current === "connected") setAnnouncement(g.nowDisconnected);
      if (next.state !== "pending" && next.state !== "waiting_for_code") setLink(null);
      state.current = next.state;
      setConnection(next);
    },
    [g.nowConnected, g.nowDisconnected],
  );

  const refresh = useCallback(async () => {
    const asked = turn.current;
    const { data, error } = await browserApi.GET("/api/v1/me/telegram", { cache: "no-store" });
    if (asked !== turn.current) return;
    if (error || !data) return setCheckFailed(true);
    setCheckFailed(false);
    show(data);
  }, [show]);

  // While a link waits, ask every few seconds and whenever the person comes
  // back to this tab from Telegram.
  useEffect(() => {
    if (!shown.poll) return;
    const id = setInterval(() => void refresh(), POLL_MS);
    const onReturn = () => {
      if (document.visibilityState === "visible") void refresh();
    };
    document.addEventListener("visibilitychange", onReturn);
    window.addEventListener("focus", onReturn);
    return () => {
      clearInterval(id);
      document.removeEventListener("visibilitychange", onReturn);
      window.removeEventListener("focus", onReturn);
    };
  }, [shown.poll, refresh]);

  const start = () => act(async () => {
    setRequesting(true);
    setProblem(null);
    setAnnouncement(null);
    // An earlier question's answer that comes later says nothing new (D-136).
    turn.current += 1;
    const { data, error } = await browserApi.POST("/api/v1/me/telegram/link", { body: needs === "password" ? { password } : {} });
    turn.current += 1;
    setRequesting(false);
    if (error || !data) {
      if (errorCode(error) === "account_password_required") setNeeds("password");
      if (errorCode(error) === "recent_sign_in_required") setNeeds("sign_in");
      setRenewing(true);
      setProblem({ code: errorCode(error), text: apiErrorText(t, errorCode(error)), retry: () => void start() });
      void refresh();
      return false;
    }
    setPassword("");
    setRenewing(false);
    show({ ...data, link: null });
    setLink(safeTelegramLink(data.link));
    return true;
  });

  // Whether the code was the right one; null when it could not be asked.
  const enterCode = async (code: string): Promise<boolean | null> => {
    let right: boolean | null = null;
    await act(async () => {
      setProblem(null);
      turn.current += 1;
      const { data, error } = await browserApi.POST("/api/v1/me/telegram/code", { body: { code } });
      turn.current += 1;
      if (error || !data) {
        setProblem({ code: errorCode(error), text: apiErrorText(t, errorCode(error)), retry: null });
        if (errorCode(error) === "telegram_code_not_waiting") void refresh();
        return false;
      }
      right = !data.wrong_code;
      show(data);
      return right;
    });
    return right;
  };

  const remove = () => act(async () => {
    setProblem(null);
    const { data, error } = await browserApi.DELETE("/api/v1/me/telegram", {});
    setConfirming(false);
    if (error || !data) {
      setProblem({ code: errorCode(error), text: apiErrorText(t, errorCode(error)), retry: () => void remove() });
      return false;
    }
    show(data);
    return true;
  });

  const waits = shown.status === "waiting" || shown.status === "code";
  const asks = shown.start !== null && (!waits || renewing);
  const asksPassword = asks && needs === "password";
  const asksSignIn = asks && needs === "sign_in";
  // The button that was pressed is gone then: the reader goes on here.
  const signInAgain = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (renewing && asksSignIn) signInAgain.current?.focus();
  }, [renewing, asksSignIn]);
  const startLabel = shown.start === "newLink" ? g.newLink : shown.start === "tryAgain" ? g.tryAgain : g.connect;
  const locked = requesting || busy;

  return (
    <section aria-labelledby="telegram" className={`${CARD} space-y-3 p-4`} data-telegram-status={shown.status}>
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h2 id="telegram" className={HEADING}>{g.title}</h2>
        <span className={`rounded-full px-3 py-1 text-sm font-bold ${PILL[shown.tone]}`}>{g.status[shown.status]}</span>
      </div>
      <p className="text-sm text-slate">{g.lead}</p>
      {/* Said aloud when it changes: the bot has shown a code, or the code was wrong too often. */}
      <p aria-live="polite" className="font-semibold">{shown.status === "failed" && connection.wrong_codes ? g.wrongCodes : g.explain[shown.status]}</p>

      {shown.status === "code" ? (
        <TelegramCode t={t.telegramCode} lead={t.telegramCode.leadConnect} submit={t.telegramCode.connect} triesLeft={connection.tries_left ?? null} busy={locked} onCode={enterCode} />
      ) : null}

      {shown.status === "waiting" ? (
        <div className="space-y-3">
          <ol className="list-decimal space-y-1 pl-6">
            <li>{g.step1}</li>
            <li>{g.step2}</li>
            <li>{g.step3}</li>
          </ol>
          {shown.openLink ? (
            <a href={shown.openLink} target="_blank" rel="noopener noreferrer" className={BUTTON}>{g.openTelegram}</a>
          ) : (
            <p className="text-sm">{g.linkHidden}</p>
          )}
          {connection.expires_at ? <p className="text-sm text-slate" suppressHydrationWarning>{fill(g.expiresAt, { time: formatDateTime(connection.expires_at, lang) })}</p> : null}
        </div>
      ) : null}

      {shown.status === "connected" ? (
        <div className="space-y-1 text-sm">
          {connection.connected_at ? <p suppressHydrationWarning>{fill(g.connectedSince, { date: formatDateTime(connection.connected_at, lang) })}</p> : null}
          <p>{connection.telegram_messages_on ? g.messagesOn : g.messagesOff}</p>
        </div>
      ) : null}

      {asksPassword ? (
        <form
          id="telegram-password"
          method="post"
          className="space-y-3"
          onSubmit={(event) => {
            event.preventDefault();
            void start();
          }}
        >
          <p className="text-sm">{g.passwordLead}</p>
          <label className="block space-y-1">
            <span className="block text-sm font-semibold">{g.password}</span>
            <input name="password" type="password" autoComplete="current-password" required maxLength={256} value={password} onChange={(event) => setPassword(event.target.value)} className={FIELD} />
          </label>
        </form>
      ) : null}
      {asksSignIn ? (
        <div ref={signInAgain} tabIndex={-1} className="space-y-2">
          <p className="text-sm">{g.signInLead}</p>
          <SignOutButton label={g.signInAgain} home={signIn} />
        </div>
      ) : null}

      <div className="flex flex-wrap gap-3">
        {shown.start && !asksSignIn ? (
          <button type={asksPassword ? "submit" : "button"} form={asksPassword ? "telegram-password" : undefined} onClick={asksPassword ? undefined : waits && needs !== "none" ? () => setRenewing(true) : start} disabled={locked} className={waits ? BUTTON_QUIET : BUTTON}>{startLabel}</button>
        ) : null}
        {requesting ? (
          <button type="button" disabled aria-busy="true" className={BUTTON}>{g.status.requested}</button>
        ) : null}
        {shown.cancel ? (
          <button type="button" onClick={remove} disabled={locked} className={BUTTON_QUIET}>{g.cancel}</button>
        ) : null}
        {shown.disconnect && !confirming ? (
          <button type="button" onClick={() => setConfirming(true)} disabled={locked} className={BUTTON_DANGER}>{g.disconnect}</button>
        ) : null}
      </div>

      {shown.disconnect && confirming ? (
        <div role="group" aria-labelledby="telegram-confirm" className="space-y-2 rounded-card border border-clay p-3">
          <p id="telegram-confirm" className="font-bold">{g.confirmTitle}</p>
          <p className="text-sm">{g.confirmText}</p>
          <div className="flex flex-wrap gap-3">
            <button type="button" onClick={remove} disabled={busy} className={BUTTON_FINAL}>{g.confirmYes}</button>
            <button type="button" onClick={() => setConfirming(false)} disabled={busy} className={BUTTON_QUIET} autoFocus>{g.confirmNo}</button>
          </div>
        </div>
      ) : null}

      <p role="status" aria-live="polite" className="font-semibold">{announcement ?? ""}</p>
      {problem ? <ProblemNotice code={problem.code} text={problem.text} retry={problem.retry ?? undefined} busy={locked} /> : null}
      {checkFailed && shown.poll ? <p role="alert" className="text-sm font-semibold text-clay">{g.checkFailed}</p> : null}
    </section>
  );
}
