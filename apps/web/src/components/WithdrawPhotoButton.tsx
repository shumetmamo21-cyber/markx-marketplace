"use client";

import { useState } from "react";

import { useActing } from "@/lib/acting";
import { browserApi, errorCode } from "@/lib/api/browser";
import { apiErrorText, type Messages } from "@/lib/i18n";
import { BUTTON_DANGER } from "@/lib/ui";

import { useSay } from "./Notices";
import { ProblemNotice } from "./Resilience";

// The shop takes its own photo down (D-062); the API checks the role and
// that the photo is the shop's and still up. The button goes with it, so what
// was done is said above the photos (`Notices`, D-124).
export function WithdrawPhotoButton({ sellerId, imageId, t }: { sellerId: string; imageId: string; t: Pick<Messages, "seller" | "apiErrors"> }) {
  const { busy, act } = useActing();
  const [problem, setProblem] = useState<{ code: string; text: string } | null>(null);
  const say = useSay();
  const withdraw = () => act(async () => {
    setProblem(null);
    say?.("");
    const { error } = await browserApi.POST("/api/v1/seller/{seller_id}/photos/{image_id}/withdraw", {
      params: { path: { seller_id: sellerId, image_id: imageId } },
    });
    if (error) setProblem({ code: errorCode(error), text: apiErrorText(t, errorCode(error)) });
    else say?.(t.seller.photoWithdrawn);
    return !error;
  });
  return (
    <div className="space-y-1">
      <button
        type="button"
        disabled={busy}
        onClick={withdraw}
        className={`${BUTTON_DANGER} text-sm`}
      >
        {t.seller.photoWithdraw}
      </button>
      {problem ? <ProblemNotice code={problem.code} text={problem.text} retry={() => void withdraw()} busy={busy} className="text-sm font-semibold text-clay" /> : null}
    </div>
  );
}
