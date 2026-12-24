"use client";

import { useStill } from "@/lib/acting";
import { BUTTON_FINAL, BUTTON_QUIET } from "@/lib/ui";

/** Asked before what cannot be taken back (D-109, D-124): the tap on its
 * button only opens this question, and a second one, meant for that button
 * too, never answers it: "yes" waits a moment. The keyboard stands on "no",
 * and after it on that button again (its `autoFocus`). */
export function AskFirst({ ask, yes, no, busy, onYes, onNo }: { ask: string; yes: string; no: string; busy: boolean; onYes: () => void; onNo: () => void }) {
  const asked = useStill();
  return (
    <div className="space-y-2 rounded-card border border-clay p-3">
      <p className="font-semibold">{ask}</p>
      <div className="flex flex-wrap gap-2">
        <button type="button" disabled={busy || !asked} onClick={onYes} data-cancel-yes="" className={`${BUTTON_FINAL} max-w-full wrap-anywhere`}>{yes}</button>
        <button type="button" disabled={busy} onClick={onNo} autoFocus className={`${BUTTON_QUIET} max-w-full wrap-anywhere`}>{no}</button>
      </div>
    </div>
  );
}
