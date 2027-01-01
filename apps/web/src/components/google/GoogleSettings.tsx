"use client";

import { useRef, useState } from "react";

import { useActing } from "@/lib/acting";
import { browserApi, errorCode } from "@/lib/api/browser";
import type { AskWords } from "@/lib/ask-again";
import { type GoogleWords, safeGoogleAddress } from "@/lib/google";
import { apiErrorText, fill, type Locale, type Messages } from "@/lib/i18n";
import { BUTTON_DANGER } from "@/lib/ui";

import { AskAgain, useAskAgain } from "../AskAgain";
import { AskFirst } from "../AskFirst";
import { useSay } from "../Notices";
import { ProblemNotice } from "../Resilience";
import { GOOGLE_LOOK, GoogleSign } from "./GoogleLook";

/** Connecting Google to the account of whoever is signed in, and taking it off (D-205). Each asks
 * who it is: one is a new way in, the other shuts one. */
export function GoogleSettings({ lang, email, g, t, proof, signIn }: { lang: Locale; email: string | null; g: GoogleWords; t: Pick<Messages, "apiErrors">; proof: AskWords; signIn: string }) {
  const { busy, act } = useActing();
  const say = useSay();
  const [asking, setAsking] = useState<boolean | null>(null);
  const [leaves, setLeaves] = useState(false);
  const [problem, setProblem] = useState<{ code: string; text: string } | null>(null);
  // A new way in asks anew each time (D-130), so the password goes along with the question itself.
  const password = useRef<string>(undefined);
  const connects = useAskAgain({ prove: async (typed) => { password.current = typed; return {}; } });
  const ends = useAskAgain();
  const ask = email ? ends : connects;

  const fails = (error: unknown) => setProblem({ code: errorCode(error), text: apiErrorText(t, errorCode(error)) });

  const connect = async () => {
    setProblem(null);
    setLeaves(true);
    const answer = await connects.run(() => browserApi.POST("/api/v1/me/google", { body: { language: lang, password: password.current } }), { again: () => void connect() });
    password.current = undefined;
    const to = answer?.data ? safeGoogleAddress(answer.data.address) : null;
    if (to) return window.location.assign(to);
    setLeaves(false);
    if (answer) fails(answer.error);
  };

  const takeOff = () => act(async () => {
    setProblem(null);
    const answer = await ends.run(() => browserApi.DELETE("/api/v1/me/google"), { again: () => void takeOff() });
    setAsking(null);
    if (!answer) return false;
    if (answer.error) {
      fails(answer.error);
      return false;
    }
    say?.(g.takenOff);
    return true;
  });

  return (
    <div className="space-y-3" data-google-settings={email ? "connected" : "none"}>
      {ask.needs !== "none" ? (
        <AskAgain ask={ask} words={proof} own back={signIn} busy={busy || leaves} name="google-proof" />
      ) : !email ? (
        <button type="button" onClick={() => void connect()} disabled={leaves} className={GOOGLE_LOOK}><GoogleSign />{leaves ? g.starting : g.connectButton}</button>
      ) : asking ? (
        <AskFirst ask={fill(g.takeOffAsk, { email })} yes={g.takeOffYes} no={g.takeOffNo} busy={busy} onYes={() => void takeOff()} onNo={() => setAsking(false)} />
      ) : (
        <button type="button" autoFocus={asking === false} disabled={busy} onClick={() => { setProblem(null); setAsking(true); }} className={BUTTON_DANGER}>{g.takeOff}</button>
      )}
      {problem ? <ProblemNotice code={problem.code} text={problem.text} className="text-clay" /> : null}
    </div>
  );
}
