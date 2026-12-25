"use client";

import { usePathname } from "next/navigation";
import { type ReactNode, useState } from "react";

import { browserApi, errorCode } from "@/lib/api/browser";
import { apiErrorText, type ErrorTexts, type Messages } from "@/lib/i18n";
import { BUTTON } from "@/lib/ui";

import { DoneLine } from "../DoneLine";
import { Note } from "../Note";
import { ProblemNotice } from "../Resilience";

/** The owner of a shop that is there already accepts the terms for shops (D-153). `children`:
 * what is asked, with the way to the text. Then one line says that it is done, where the
 * question stood, until the next screen. */
export function AcceptRules({ sellerId, version, t, children }: { sellerId: string; version: number; t: ErrorTexts & { rules: Pick<Messages["rules"], "shopAccept" | "shopThanks"> }; children: ReactNode }) {
  const here = usePathname();
  const [done, setDone] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState<{ code: string; text: string } | null>(null);
  const accept = async () => {
    setBusy(true);
    setProblem(null);
    const { error } = await browserApi.POST("/api/v1/seller/{seller_id}/rules/accept", { params: { path: { seller_id: sellerId } }, body: { version } });
    setBusy(false);
    if (error) setProblem({ code: errorCode(error), text: apiErrorText(t, errorCode(error)) });
    else setDone(here);
  };
  if (done !== null) return done === here ? <div className="mb-4"><DoneLine words={t.rules.shopThanks} /></div> : null;
  return (
    <Note as="section" tone="ask" aria-labelledby="ask-rules" className="mb-4 space-y-2">
      {children}
      <button type="button" disabled={busy} onClick={() => void accept()} className={BUTTON}>{t.rules.shopAccept}</button>
      {problem ? <ProblemNotice code={problem.code} text={problem.text} busy={busy} /> : null}
    </Note>
  );
}
