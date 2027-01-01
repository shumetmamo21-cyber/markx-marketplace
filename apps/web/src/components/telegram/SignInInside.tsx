"use client";

import { useRouter } from "next/navigation";
import { type ReactNode, useState } from "react";

import { accountHref } from "@/lib/account-parts";
import { browserApi, errorCode } from "@/lib/api/browser";
import type { components } from "@/lib/api/schema";
import { apiErrorText, type ErrorTexts, fill, type Locale, type Messages } from "@/lib/i18n";
import { rulesChanged } from "@/lib/rules-changed";
import { safeNext } from "@/lib/safe-next";
import { BUTTON, BUTTON_QUIET, CARD, FIELD, LINK } from "@/lib/ui";
import { goOn } from "@/lib/go-on";

import { PageLink } from "../PageLink";
import { ProblemNotice } from "../Resilience";

type Known = components["schemas"]["TelegramAppOut"];
type T = ErrorTexts & Pick<Messages, "telegramApp"> & { telegram: Messages["auth"]["telegram"] };

/** Signing in on a page inside Telegram (D-202). Whoever has connected this Telegram account is in
 * already and does not see this. Somebody new is asked once, with two buttons (F-35), and types
 * nothing for the first. Nothing is made without one of them, and no phone number decides (F-36). */
export function SignInInside({ lang, t, known, next, rules, rulesSeen }: { lang: Locale; t: T; known: Known; next: string; rules?: ReactNode; rulesSeen: Record<string, number> }) {
  const a = t.telegramApp;
  const g = t.telegram;
  const router = useRouter();
  const [busy, setBusy] = useState(false);
  const [email, setEmail] = useState(false);
  const [problem, setProblem] = useState<{ code: string; text: string } | null>(null);
  const [connects, setConnects] = useState(false);
  const [late, setLate] = useState(false);

  const done = () => {
    goOn(router, safeNext(next, `/${lang}/orders`));
  };
  const failed = (error: unknown) => {
    const code = errorCode(error);
    setBusy(false);
    if (code === "telegram_app_open_again") return setLate(true);
    if (rulesChanged(code) || code === "telegram_app_has_account") router.refresh();
    setProblem({ code, text: apiErrorText(t, code) });
  };
  const create = async () => {
    setBusy(true);
    setProblem(null);
    const { error } = await browserApi.POST("/api/v1/telegram-app/create", { body: { language: lang, rules_seen: rulesSeen } });
    return error ? failed(error) : done();
  };
  const enter = async () => {
    setBusy(true);
    setProblem(null);
    const { error } = await browserApi.POST("/api/v1/telegram-app/enter", {});
    return error ? failed(error) : done();
  };
  // The email address opens its account and connects nothing: who may say that this Telegram is theirs
  // is shown by a code from the bot, which the account page asks for (D-130).
  const withEmail = async (form: FormData) => {
    setBusy(true);
    setProblem(null);
    const { error } = await browserApi.POST("/api/v1/telegram-app/sign-in-email", { body: { email: String(form.get("email") ?? ""), password: String(form.get("password") ?? "") } });
    if (error) return failed(error);
    const { data } = await browserApi.GET("/api/v1/me/news", {});
    if (!data?.can_connect_telegram) return done();
    setBusy(false);
    setConnects(true);
  };

  const box = `${CARD} space-y-4 p-5`;
  const { standing } = known;
  const has = standing === "connected" || standing === "disconnected";
  if (connects) {
    return (
      <section aria-labelledby="inside" className={box} data-sign-in-inside="connect">
        <h2 id="inside" className="text-lg font-bold">{a.connectTitle}</h2>
        <p role="status">{a.connectLead}</p>
        {/* Another page than this one is made for somebody who is signed in. */}
        <a href={`${accountHref(lang, "security")}#telegram`} className={`${BUTTON} w-full`}>{a.connect}</a>
        <button type="button" onClick={done} className={`${BUTTON_QUIET} w-full`}>{a.connectLater}</button>
      </section>
    );
  }
  if (late || standing === "none" || (has && !known.fresh)) {
    return (
      <section aria-labelledby="inside" className={box} data-sign-in-inside="again">
        <h2 id="inside" className="text-lg font-bold">{a.signInTitle}</h2>
        <p>{standing === "none" ? a.noneLead : a.oldLead}</p>
        <button type="button" onClick={() => window.markxTg?.again(next)} className={`${BUTTON} w-full`}>{a.again}</button>
      </section>
    );
  }
  if (standing === "blocked" || standing === "being_removed") return <p role="alert" className={`${box} font-semibold`} data-sign-in-inside={standing}>{standing === "blocked" ? a.blocked : g.refused_telegram_being_removed}</p>;
  return (
    <section aria-labelledby="inside" className={box} data-sign-in-inside={standing}>
      <h2 id="inside" className="text-lg font-bold">{a.signInTitle}</h2>
      <p>{has ? (standing === "connected" ? a.enterLead : a.disconnectedLead) : known.first_name ? fill(a.newLead, { name: known.first_name }) : a.newLeadNoName}</p>
      {has ? (
        <button type="button" disabled={busy} onClick={() => void enter()} className={`${BUTTON} w-full`}>{a.enter}</button>
      ) : email ? (
        <form
          method="post"
          className="space-y-3"
          onSubmit={(event) => {
            event.preventDefault();
            void withEmail(new FormData(event.currentTarget));
          }}
        >
          <p className="text-sm">{a.withEmailLead}</p>
          <label className="block space-y-1">
            <span className="block font-semibold">{g.connect_email}</span>
            <input name="email" type="email" inputMode="email" autoComplete="email" autoCapitalize="none" spellCheck={false} required autoFocus maxLength={320} className={FIELD} />
          </label>
          <label className="block space-y-1">
            <span className="block font-semibold">{g.connect_password}</span>
            <input name="password" type="password" autoComplete="current-password" required maxLength={256} className={FIELD} />
          </label>
          <button type="submit" disabled={busy} className={`${BUTTON} w-full`}>{busy ? g.connecting : a.enter}</button>
          <p><PageLink href={`/${lang}/forgot-password`} className={LINK}>{g.connect_forgot}</PageLink></p>
          <button type="button" disabled={busy} onClick={() => setEmail(false)} className={`${BUTTON_QUIET} w-full`}>{g.choose_back}</button>
        </form>
      ) : (
        <>
          {rules}
          <button type="button" disabled={busy} onClick={() => void create()} aria-describedby="inside-new" className={`${BUTTON} w-full`}>{a.create}</button>
          <p id="inside-new" className="text-sm text-slate">{a.createNote}</p>
          <button type="button" disabled={busy} onClick={() => setEmail(true)} className={`${BUTTON_QUIET} w-full`}>{a.withEmail}</button>
        </>
      )}
      {problem ? <ProblemNotice code={problem.code} text={problem.text} retry={has ? () => void enter() : email ? undefined : () => void create()} busy={busy} className="font-semibold text-clay" /> : null}
    </section>
  );
}
