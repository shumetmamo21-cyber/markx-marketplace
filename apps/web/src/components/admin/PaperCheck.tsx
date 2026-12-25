"use client";

import { useEffect, useRef, useState } from "react";

import { useActing } from "@/lib/acting";
import { browserApi, errorCode } from "@/lib/api/browser";
import { apiErrorText, type ErrorTexts, type Messages } from "@/lib/i18n";
import { paperForStaff } from "@/lib/papers";
import { BUTTON, BUTTON_QUIET, FIELD } from "@/lib/ui";

import { PaperPhoto } from "../PaperPhoto";
import { ProblemNotice } from "../Resilience";

type T = ErrorTexts & { applying: Pick<Messages["applying"], "hide" | "larger" | "smaller" | "photoOf">; admin: Pick<Messages["admin"], "paperOpen" | "typedByShop" | "paperRight" | "paperWrong" | "paperWhy" | "paperWrongSend"> };

/** One paper of an application, for staff who stand in the shop (D-156): the photo opens
 * here, what the shop wrote stands beside it (`facts`), and below it "Right", or "Not right"
 * with the reason, which the shop reads. */
export function PaperCheck({ sellerId, documentId, name, status, facts, t }: { sellerId: string; documentId: string; name: string; status: string; facts: [string, string][]; t: T }) {
  const a = t.admin;
  const [asking, setAsking] = useState(false);
  // As every action: afterwards the keyboard stands on this paper's heading (D-124).
  const { busy, act } = useActing();
  const [problem, setProblem] = useState<string | null>(null);
  const why = useRef<HTMLInputElement>(null);
  useEffect(() => {
    if (asking) why.current?.focus();
  }, [asking]);
  const decide = (body: { decision: "accepted" } | { decision: "rejected"; note: string }) => act(async () => {
    setProblem(null);
    const { error } = await browserApi.POST("/api/v1/admin/sellers/{seller_id}/documents/{document_id}/review", { params: { path: { seller_id: sellerId, document_id: documentId } }, body });
    if (error) {
      setProblem(errorCode(error));
      return false;
    }
    setAsking(false);
    return true;
  });
  const hidden = <span className="sr-only"> ({name})</span>;
  return (
    <div className="space-y-3">
      <div className="grid gap-3 sm:grid-cols-[3fr_2fr]">
        <PaperPhoto name={name} open={a.paperOpen} loud={status === "pending"} link={() => paperForStaff(sellerId, documentId)} t={t} />
        <dl aria-label={a.typedByShop} className="space-y-2 text-sm">
          {facts.map(([what, value]) => (
            <div key={what}>
              <dt className="text-slate">{what}</dt>
              <dd className="text-base font-semibold wrap-anywhere">{value}</dd>
            </div>
          ))}
        </dl>
      </div>
      <div className="flex flex-wrap gap-2">
        {status === "accepted" ? null : <button type="button" disabled={busy} onClick={() => void decide({ decision: "accepted" })} className={BUTTON}>{a.paperRight}{hidden}</button>}
        {status === "rejected" ? null : <button type="button" disabled={busy} aria-expanded={asking} onClick={() => setAsking(!asking)} className={BUTTON_QUIET}>{a.paperWrong}{hidden}</button>}
      </div>
      {asking ? (
        <form
          method="post"
          className="space-y-2"
          onSubmit={(event) => {
            event.preventDefault();
            void decide({ decision: "rejected", note: String(new FormData(event.currentTarget).get("note") ?? "").trim() });
          }}
        >
          <label className="block space-y-1">
            <span className="block text-sm font-semibold">{a.paperWhy}</span>
            <input ref={why} name="note" required minLength={3} maxLength={500} className={FIELD} />
          </label>
          <button type="submit" disabled={busy} className={BUTTON}>{a.paperWrongSend}</button>
        </form>
      ) : null}
      {problem ? <ProblemNotice code={problem} text={apiErrorText(t, problem)} busy={busy} /> : null}
    </div>
  );
}
