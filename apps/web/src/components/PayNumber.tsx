"use client";

import { useState } from "react";

import { copiedNumber, type PayTo, shownNumber } from "@/lib/digital-pay";
import type { Messages } from "@/lib/i18n";
import { BUTTON_QUIET } from "@/lib/ui";

type Words = Messages["digitalPay"];

/** The number, large, and a way to take it along to telebirr or the bank. */
export function PayNumber({ to, t }: { to: PayTo; t: Pick<Words, "copyNumber" | "copied"> }) {
  const [copied, setCopied] = useState(false);
  return (
    <div className="flex flex-wrap items-center gap-2">
      <p className="wrap-anywhere text-2xl font-extrabold" data-pay-number="">{shownNumber(to)}</p>
      <button type="button" className={BUTTON_QUIET} onClick={() => void navigator.clipboard?.writeText(copiedNumber(to)).then(() => setCopied(true), () => setCopied(false))}>
        {t.copyNumber}
      </button>
      {copied ? <p role="status" className="text-sm font-semibold text-highland">{t.copied}</p> : null}
    </div>
  );
}
