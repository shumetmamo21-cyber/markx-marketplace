"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";

import { browserApi, errorCode } from "@/lib/api/browser";
import { apiErrorText, type ErrorTexts, type Messages } from "@/lib/i18n";
import { BUTTON } from "@/lib/ui";

import { ProblemNotice } from "../Resilience";

/** The owner of a shop that is there already accepts the terms for shops (D-153). */
export function AcceptRules({ sellerId, version, t }: { sellerId: string; version: number; t: ErrorTexts & { rules: Pick<Messages["rules"], "shopAccept"> } }) {
  const router = useRouter();
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState<{ code: string; text: string } | null>(null);
  const accept = async () => {
    setBusy(true);
    setProblem(null);
    const { error } = await browserApi.POST("/api/v1/seller/{seller_id}/rules/accept", { params: { path: { seller_id: sellerId } }, body: { version } });
    setBusy(false);
    if (error) setProblem({ code: errorCode(error), text: apiErrorText(t, errorCode(error)) });
    else router.refresh();
  };
  return (
    <>
      <button type="button" disabled={busy} onClick={() => void accept()} className={BUTTON}>{t.rules.shopAccept}</button>
      {problem ? <ProblemNotice code={problem.code} text={problem.text} busy={busy} /> : null}
    </>
  );
}
