"use client";

import { useState } from "react";

import { useActing } from "@/lib/acting";
import { browserApi, errorCode } from "@/lib/api/browser";
import { apiErrorText, type ErrorTexts } from "@/lib/i18n";
import { BUTTON_QUIET } from "@/lib/ui";

import { ProblemNotice } from "./Resilience";

// One tap to confirm "still in stock, still this price" (blueprint I.5, D-029).
export function CheckInButton({ sellerId, label, doneText, t }: { sellerId: string; label: string; doneText: string; t: ErrorTexts }) {
  const { busy, act } = useActing();
  const [done, setDone] = useState<number | null>(null);
  // Before D-100 a failure here said nothing at all.
  const [failed, setFailed] = useState("");
  const checkIn = () => act(async () => {
    setFailed("");
    const { data, error } = await browserApi.POST("/api/v1/seller/{seller_id}/offers/check-in", { params: { path: { seller_id: sellerId } }, body: {} });
    if (data) setDone(data.confirmed);
    else setFailed(errorCode(error));
    return Boolean(data);
  });
  return (
    <div className="space-y-1">
      <button
        type="button"
        disabled={busy}
        onClick={checkIn}
        className={`${BUTTON_QUIET} w-full sm:w-auto`}
      >
        {label}
      </button>
      {done !== null ? <p role="status" className="text-sm font-semibold text-highland">{doneText.replace("{count}", String(done))}</p> : null}
      {failed ? <ProblemNotice code={failed} text={apiErrorText(t, failed)} retry={() => void checkIn()} busy={busy} className="text-sm font-semibold text-clay" /> : null}
    </div>
  );
}
