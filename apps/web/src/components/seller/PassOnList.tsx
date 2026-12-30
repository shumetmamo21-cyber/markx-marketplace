"use client";

import { useState } from "react";

import type { Messages } from "@/lib/i18n";
import { shareWords } from "@/lib/price-list";
import { BUTTON, BUTTON_QUIET } from "@/lib/ui";

type Words = { share: Messages["share"]["telegram"] } & Pick<Messages["seller"], "priceListCopy" | "priceListCopied" | "priceListCopyFailed">;

/** The two ways of a price list into the shop's channel (S-10, D-188): what the phone has for
 * sharing, and the clipboard. Where one is not there the other takes its place. */
export function PassOnList({ text, t }: { text: string; t: Words }) {
  const [said, setSaid] = useState("");
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(text);
      setSaid(t.priceListCopied);
    } catch {
      setSaid(t.priceListCopyFailed);
    }
  };
  const share = async () => {
    setSaid("");
    if ((await shareWords(text, typeof navigator.share === "function" ? navigator.share.bind(navigator) : undefined)) === "no") await copy();
  };
  return (
    <div className="space-y-1">
      <div className="flex flex-wrap gap-3">
        <button type="button" className={BUTTON} onClick={() => void share()}>{t.share}</button>
        <button type="button" className={BUTTON_QUIET} onClick={() => void copy()}>{t.priceListCopy}</button>
      </div>
      <p role="status" className="text-sm font-semibold text-highland">{said}</p>
    </div>
  );
}
