"use client";

import { usePathname, useRouter } from "next/navigation";
import { type ReactNode, useState } from "react";

import { browserApi, errorCode } from "@/lib/api/browser";
import { apiErrorText, type ErrorTexts, type Messages } from "@/lib/i18n";
import { rulesChanged } from "@/lib/rules-changed";
import { BUTTON } from "@/lib/ui";

import { DoneLine } from "../DoneLine";
import { Note } from "../Note";
import { ProblemNotice } from "../Resilience";

export type Ask = { version: number; t: ErrorTexts & { rules: Pick<Messages["rules"], "shopAccept" | "shopThanks"> } };

/** The owner of a shop that is there already accepts the terms for shops (D-153). `ask`: the
 * version that waits for a yes, or null; `children`: what is asked, with the way to the text.
 * After the yes one line says that it is done, where the question stood, until the next
 * screen (D-154). The Seller centre always draws this, also with nothing to ask: so it is
 * still there when the pages behind it are read again without the question. */
export function AcceptRules({ sellerId, ask, children }: { sellerId: string; ask: Ask | null; children?: ReactNode }) {
  const router = useRouter();
  const here = usePathname();
  const [done, setDone] = useState<{ version: number; words: string; on: string } | null>(null);
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState<{ code: string; text: string } | null>(null);
  // Said on that one screen, and not again on the way back.
  if (done && done.words && done.on !== here) setDone({ ...done, words: "" });
  if (done && (!ask || ask.version === done.version)) return done.words ? <div className="mb-4"><DoneLine words={done.words} /></div> : null;
  if (!ask) return null;
  const { version, t } = ask;
  const accept = async () => {
    setBusy(true);
    setProblem(null);
    const { error } = await browserApi.POST("/api/v1/seller/{seller_id}/rules/accept", { params: { path: { seller_id: sellerId } }, body: { version } });
    setBusy(false);
    if (error && rulesChanged(errorCode(error))) router.refresh(); // the question then asks about the new version (D-155)
    if (error) return setProblem({ code: errorCode(error), text: apiErrorText(t, errorCode(error)) });
    setDone({ version, words: t.rules.shopThanks, on: here });
    // The question leaves every page that this phone has kept, for the back button too.
    router.refresh();
  };
  return (
    <Note as="section" tone="ask" aria-labelledby="ask-rules" className="mb-4 space-y-2">
      {children}
      <button type="button" disabled={busy} onClick={() => void accept()} className={BUTTON}>{t.rules.shopAccept}</button>
      {problem ? <ProblemNotice code={problem.code} text={problem.text} busy={busy} /> : null}
    </Note>
  );
}
