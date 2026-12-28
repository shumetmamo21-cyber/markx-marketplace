"use client";

import { useState } from "react";

import { useActing } from "@/lib/acting";
import { browserApi, errorCode } from "@/lib/api/browser";
import { apiErrorText, type ErrorTexts } from "@/lib/i18n";
import type { Item } from "@/lib/settling";
import { BUTTON_DANGER } from "@/lib/ui";

import { useSay } from "./Notices";
import { type ReportWords, ReportProblem } from "./ReportProblem";
import { ProblemNotice } from "./Resilience";

// "Report a problem" on a guest's order, by the order's own link (D-176): in the same time and words as
// with an account.
export function GuestProblem({ link, items, hours, open, said, moved, words, t }: { link: { orderId: string; partId: string; expires: number; signature: string }; items: Item[]; hours: number; open: string; said: string; moved: string; words: ReportWords; t: ErrorTexts }) {
  const { busy, act } = useActing();
  const say = useSay();
  const [reporting, setReporting] = useState<boolean | null>(null);
  const [failed, setFailed] = useState<string | null>(null);
  if (!reporting) return <button type="button" autoFocus={reporting === false} disabled={busy} onClick={() => setReporting(true)} className={BUTTON_DANGER}>{open}</button>;
  return (
    <div className="space-y-3">
      <ReportProblem
        items={items} digital={false} hours={hours} busy={busy} words={words} onBack={() => setReporting(false)}
        onSend={(body) => void act(async () => {
          setFailed(null);
          const { error } = await browserApi.POST("/api/v1/track/{order_id}/seller-orders/{seller_order_id}/problem", {
            params: { path: { order_id: link.orderId, seller_order_id: link.partId }, query: { expires: link.expires, signature: link.signature } },
            body,
          });
          const code = error ? errorCode(error) : "";
          // Its answer was lost the first time, or the time is over: the page is read again and says it.
          if (code && !["order_not_delivered", "problem_window_closed"].includes(code)) {
            setFailed(code);
            return false;
          }
          say?.(code ? moved : said, Boolean(code));
          return true;
        })}
      />
      {failed ? <ProblemNotice code={failed} text={apiErrorText(t, failed)} retry="submit" busy={busy} /> : null}
    </div>
  );
}
