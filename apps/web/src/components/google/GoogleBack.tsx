"use client";

import { useRouter } from "next/navigation";
import { type ReactNode, useCallback, useEffect, useRef, useState } from "react";

import { browserApi, errorCode } from "@/lib/api/browser";
import type { components } from "@/lib/api/schema";
import { emailProblem, type SignInWords } from "@/lib/email-sign-in";
import { type GoogleWords, whyNot } from "@/lib/google";
import { apiErrorText, fill, type Locale, type Messages } from "@/lib/i18n";
import { rulesChanged } from "@/lib/rules-changed";
import { safeNext } from "@/lib/safe-next";
import { BUTTON_QUIET, CARD, LINK } from "@/lib/ui";
import { goOn as toTheNext } from "@/lib/go-on";

import { EmailField, Field, input, primary } from "../EmailForms";
import { PageLink } from "../PageLink";
import { ProblemNotice } from "../Resilience";

type Stands = components["schemas"]["GoogleStandingOut"];
type Problem = { code: string; text: string } | null;
type Props = {
  lang: Locale;
  g: GoogleWords;
  t: Pick<Messages, "apiErrors"> & { email: SignInWords };
  /** Whether Telegram is a way in here. */
  telegram: boolean;
  /** Where "Sign-in and security" is. */
  security: string;
  /** Somebody signed in wanted to connect it. */
  signedIn: boolean;
  rules?: ReactNode;
  rulesSeen?: Record<string, number>;
};

/** The browser is back from Google (D-205): who it is stands in a code behind the address, which goes
 * to this site's own server at once and out of the address. Then the person is in, or chooses. */
export function GoogleBack({ lang, g, t, telegram, security, signedIn, rules, rulesSeen }: Props) {
  const router = useRouter();
  const [stands, setStands] = useState<Stands | null>(null);
  const [problem, setProblem] = useState<Problem>(null);
  const [busy, setBusy] = useState(false);
  // Somebody new has an account already, and signs in to it once.
  const [have, setHave] = useState(false);
  const [notConnected, setNotConnected] = useState<{ why: string; next: string } | null>(null);
  const asked = useRef(false);
  const top = useRef<HTMLHeadingElement>(null);

  const goOn = useCallback((next?: string | null) => {
    // Checked again here: the server gives it back as it came (SEC-1).
    toTheNext(router, safeNext(next ?? undefined, `/${lang}/orders`));
  }, [lang, router]);

  const show = useCallback((now: Stands) => {
    if (now.state === "signed_in") return goOn(now.next);
    if (now.state === "connected") return goOn(security);
    if (now.state === "none") return router.replace(`/${lang}/sign-in`);
    setStands(now);
  }, [goOn, lang, router, security]);

  const ask = useCallback(async () => {
    const here = new URLSearchParams(window.location.search);
    const state = here.get("state");
    const { data, error } = await browserApi.POST("/api/v1/auth/google/back", { body: state ? { state: state.slice(0, 200), code: here.get("code")?.slice(0, 2048) } : {} });
    if (state && data) window.history.replaceState(null, "", window.location.pathname);
    if (data) return show(data);
    setProblem({ code: errorCode(error), text: apiErrorText(t, errorCode(error)) });
  }, [show, t]);

  useEffect(() => {
    // A code is good for once: asked once, also where React mounts twice.
    if (asked.current) return;
    asked.current = true;
    const id = setTimeout(() => void ask(), 0);
    return () => { clearTimeout(id); asked.current = false; };
  }, [ask]);

  const shown = stands?.state;
  useEffect(() => top.current?.focus(), [shown, have]);

  const create = async () => {
    setBusy(true);
    setProblem(null);
    const { data, error } = await browserApi.POST("/api/v1/auth/google/create", { body: { rules_seen: rulesSeen } });
    if (data) {
      if (data.state !== "signed_in") setBusy(false);
      return show(data);
    }
    setBusy(false);
    if (rulesChanged(errorCode(error))) router.refresh(); // the question stays, with the new version (D-155)
    setProblem({ code: errorCode(error), text: apiErrorText(t, errorCode(error)) });
  };

  const oldWay = async (form: FormData) => {
    setBusy(true);
    setProblem(null);
    const email = form.get("email");
    const { data, error } = await browserApi.POST("/api/v1/auth/google/old-way", { body: { email: email ? String(email) : undefined, password: String(form.get("password") ?? "") } });
    if (!data) {
      setBusy(false);
      return setProblem({ code: errorCode(error), text: emailProblem(t, error) });
    }
    if (data.connected) return goOn(data.next);
    setNotConnected({ why: data.why ?? "", next: data.next ?? "" });
  };

  if (notConnected) {
    return (
      <Box of="not-connected">
        <h1 ref={top} tabIndex={-1} className="text-2xl font-extrabold">{g.title}</h1>
        <p role="status">{g.notConnected} {whyNot(g, notConnected.why)}</p>
        <button type="button" className={primary} onClick={() => goOn(notConnected.next || undefined)}>{g.goOn}</button>
      </Box>
    );
  }
  if (!stands) {
    return (
      <Box of="asking">
        <h1 className="text-2xl font-extrabold">{g.title}</h1>
        {problem ? (
          <>
            <ProblemNotice code={problem.code} text={problem.text} className="font-semibold text-clay" />
            <PageLink href={`/${lang}/sign-in`} className={BUTTON_QUIET}>{g.otherWays}</PageLink>
          </>
        ) : <p role="status" className="font-semibold">{g.wait}</p>}
      </Box>
    );
  }
  if (stands.state === "refused") {
    const back = stands.next ? `?next=${encodeURIComponent(safeNext(stands.next, `/${lang}/orders`))}` : "";
    return (
      <Box of="refused">
        <h1 ref={top} tabIndex={-1} className="text-2xl font-extrabold">{g.title}</h1>
        <p role="alert" className="font-semibold">{whyNot(g, stands.why)}</p>
        {signedIn ? <PageLink href={`/${lang}/google`} className={BUTTON_QUIET}>{g.goOn}</PageLink> : <PageLink href={`/${lang}/sign-in${back}`} className={BUTTON_QUIET}>{g.otherWays}</PageLink>}
      </Box>
    );
  }
  const old = stands.state === "old_way";
  const email = stands.email ?? "";
  if (!old && !have) {
    return (
      <Box of="choosing">
        <h1 ref={top} tabIndex={-1} className="text-2xl font-extrabold">{g.chooseTitle}</h1>
        <p className="wrap-anywhere">{fill(g.chooseWho, { email })}</p>
        <p className="text-slate">{g.chooseLead}</p>
        {problem ? <ProblemNotice code={problem.code} text={problem.text} className="font-semibold text-clay" /> : null}
        <button type="button" disabled={busy} className={primary} onClick={() => void create()}>{g.create}</button>
        {rules}
        <button type="button" disabled={busy} className={`${BUTTON_QUIET} w-full`} onClick={() => { setProblem(null); setHave(true); }}>{g.have}</button>
      </Box>
    );
  }
  return (
    <Box of="old-way">
      <h1 ref={top} tabIndex={-1} className="text-2xl font-extrabold wrap-anywhere">{old ? fill(g.oldTitle, { email }) : g.haveTitle}</h1>
      <p>{old ? g.oldLead : g.haveLead}</p>
      {old ? <p className="text-sm text-slate">{g.oldWhy}</p> : null}
      <form method="post" className="space-y-4" onSubmit={(event) => { event.preventDefault(); void oldWay(new FormData(event.currentTarget)); }}>
        {/* A browser that keeps passwords learns whose this one is. */}
        {old ? <input type="text" name="email" autoComplete="username" value={email} readOnly hidden /> : <EmailField label={g.email} />}
        <Field label={g.password}>
          <input name="password" type="password" autoComplete="current-password" required maxLength={256} className={input} />
        </Field>
        {problem ? <ProblemNotice code={problem.code} text={problem.text} retry="submit" busy={busy} className="font-semibold text-clay" /> : null}
        <button type="submit" disabled={busy} className={primary}>{g.connect}</button>
      </form>
      <p><PageLink href={`/${lang}/forgot-password`} className={LINK}>{g.forgot}</PageLink></p>
      {telegram ? (
        <div className="space-y-1 text-sm">
          <p className="text-slate">{g.telegramLead}</p>
          <PageLink href={`/${lang}/sign-in`} className={LINK}>{g.telegram}</PageLink>
        </div>
      ) : null}
      {old ? null : <button type="button" disabled={busy} className={LINK} onClick={() => { setProblem(null); setHave(false); }}>{g.back}</button>}
    </Box>
  );
}

function Box({ of, children }: { of: string; children: ReactNode }) {
  return <section className={`${CARD} space-y-4 p-5`} data-google-back={of}>{children}</section>;
}
