"use client";

import { useState } from "react";

import { useActing } from "@/lib/acting";
import { browserApi, errorCode } from "@/lib/api/browser";
import type { AskWords } from "@/lib/ask-again";
import { apiErrorText, type Messages } from "@/lib/i18n";
import { BUTTON, BUTTON_DANGER } from "@/lib/ui";

import { AskAgain, useAskAgain } from "./AskAgain";
import { AskFirst } from "./AskFirst";
import { useSay } from "./Notices";
import { ProblemNotice } from "./Resilience";

// The one button of "Delete your account" (D-204), and of the same for an order without an account:
// it asks once more, and who it is; while the account waits to go, it keeps it.

type Props = {
  /** An order without an account, by its own link; else the account of whoever is signed in. */
  order?: { id: string; expires: number; signature: string };
  going: boolean;
  words: { button: string; ask: string; yes: string; no: string; keep: string; asked: string; kept: string };
  proof: AskWords;
  signIn: string;
  t: Pick<Messages, "apiErrors">;
};

const PATH = "/api/v1/track/{order_id}/deletion" as const;

export function Leaving({ order, going, words, proof, signIn, t }: Props) {
  const { busy, act } = useActing();
  const say = useSay();
  const ask = useAskAgain();
  const [asking, setAsking] = useState<boolean | null>(null);
  const [problem, setProblem] = useState<{ code: string; text: string } | null>(null);
  const link = order && { params: { path: { order_id: order.id }, query: { expires: order.expires, signature: order.signature } } };

  const run = (keep: boolean) => act(async () => {
    setProblem(null);
    const answer = await ask.run(
      () => keep
        ? link ? browserApi.DELETE(PATH, link) : browserApi.DELETE("/api/v1/me/deletion")
        : link ? browserApi.POST(PATH, link) : browserApi.POST("/api/v1/me/deletion"),
      { again: () => void run(keep) },
    );
    setAsking(null);
    if (!answer) return false;
    if (answer.error) {
      setProblem({ code: errorCode(answer.error), text: apiErrorText(t, errorCode(answer.error)) });
      return false;
    }
    say?.(keep ? words.kept : words.asked);
    return true;
  });

  return (
    <div className="space-y-3" data-leaving={going ? "going" : ""}>
      {going ? (
        <button type="button" disabled={busy} onClick={() => void run(true)} className={BUTTON}>{words.keep}</button>
      ) : ask.needs !== "none" ? (
        <AskAgain ask={ask} words={proof} own back={signIn} busy={busy} name="leaving-proof" />
      ) : asking ? (
        <AskFirst ask={words.ask} yes={words.yes} no={words.no} busy={busy} onYes={() => void run(false)} onNo={() => setAsking(false)} />
      ) : (
        <button type="button" autoFocus={asking === false} disabled={busy} onClick={() => { setProblem(null); setAsking(true); }} className={BUTTON_DANGER}>{words.button}</button>
      )}
      {problem ? <ProblemNotice code={problem.code} text={problem.text} className="text-clay" /> : null}
    </div>
  );
}
