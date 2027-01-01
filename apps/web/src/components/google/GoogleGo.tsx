"use client";

import { useCallback, useEffect, useRef, useState } from "react";

import { browserApi, errorCode } from "@/lib/api/browser";
import { type GoogleWords, safeGoogleAddress } from "@/lib/google";
import { apiErrorText, type Locale, type Messages } from "@/lib/i18n";
import { BUTTON_QUIET, CARD } from "@/lib/ui";

import { PageLink } from "../PageLink";
import { ProblemNotice } from "../Resilience";
import { GOOGLE_LOOK, GoogleSign } from "./GoogleLook";

/** The way to Google's page, in this same tab (D-205). This page leaves no trace in the tab's history:
 * "back" at Google leads to where the button was pressed. */
export function GoogleGo({ lang, g, t, next }: { lang: Locale; g: GoogleWords; t: Pick<Messages, "apiErrors">; next: string }) {
  const [busy, setBusy] = useState(true);
  const [problem, setProblem] = useState<{ code: string; text: string } | null>(null);
  const begun = useRef(false);
  const go = useCallback(async () => {
    const { data, error } = await browserApi.POST("/api/v1/auth/google", { body: { language: lang, next } });
    const to = data ? safeGoogleAddress(data.address) : null;
    if (to) return window.location.replace(to);
    setBusy(false);
    setProblem({ code: errorCode(error), text: apiErrorText(t, errorCode(error)) });
  }, [lang, next, t]);
  useEffect(() => {
    if (begun.current) return;
    begun.current = true;
    void go();
  }, [go]);
  return (
    <section className={`${CARD} space-y-4 p-5`} data-google-back="going">
      <h1 className="text-2xl font-extrabold">{g.title}</h1>
      {busy ? <p role="status" className="font-semibold">{g.starting}</p> : (
        <>
          {problem ? <ProblemNotice code={problem.code} text={problem.text} className="font-semibold text-clay" /> : null}
          <button type="button" className={GOOGLE_LOOK} onClick={() => { setBusy(true); setProblem(null); void go(); }}><GoogleSign />{g.again}</button>
          <PageLink href={`/${lang}/sign-in?next=${encodeURIComponent(next)}`} className={BUTTON_QUIET}>{g.otherWays}</PageLink>
        </>
      )}
    </section>
  );
}
