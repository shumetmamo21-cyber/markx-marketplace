"use client";

import { useState } from "react";

import { browserApi, errorCode } from "@/lib/api/browser";
import type { components } from "@/lib/api/schema";
import { DOWNLOAD_LINK_MINUTES, fileSize } from "@/lib/digital";
import { apiErrorText, fill, type Messages } from "@/lib/i18n";
import { BUTTON, BUTTON_QUIET } from "@/lib/ui";

import { Note } from "./Note";
import { ProblemNotice } from "./Resilience";

type Item = components["schemas"]["OrderItemOut"];

// A released digital item on its buyer's own order page (D-115): the licence
// key itself, or a button that asks MarkX for a short-lived download link made
// for this buyer alone and opens it at once (a file comes back as a download,
// the shop's link as a redirect to it). Nothing is kept in the browser.
export function DigitalItem({ orderId, item, t }: { orderId: string; item: Item; t: Pick<Messages, "digital" | "apiErrors"> }) {
  const d = t.digital;
  const [busy, setBusy] = useState(false);
  const [copied, setCopied] = useState(false);
  const [problem, setProblem] = useState<{ code: string; text: string } | null>(null);

  if (item.digital_key) {
    const key = item.digital_key;
    return (
      <Note tone="good" strong className="space-y-2" data-digital-key="">
        <p className="font-bold">{d.key}</p>
        <p className="break-all rounded-card border border-line bg-white p-2 font-mono text-lg">{key}</p>
        <button
          type="button"
          className={BUTTON_QUIET}
          onClick={() => {
            void navigator.clipboard?.writeText(key).then(() => setCopied(true), () => setCopied(false));
          }}
        >
          {d.copy}
        </button>
        {copied ? <p role="status" className="text-sm font-semibold text-highland">{d.copied}</p> : null}
      </Note>
    );
  }

  if (!item.can_download) return null;

  const open = async () => {
    // A page inside Telegram saves no file, and its browser has a sign-in of its own (D-202).
    if (window.markxTg) return window.markxTg.outside();
    setBusy(true);
    setProblem(null);
    const { data, error } = await browserApi.POST("/api/v1/me/orders/{order_id}/items/{item_id}/download-link", {
      params: { path: { order_id: orderId, item_id: item.id } },
    });
    setBusy(false);
    if (!data) {
      const code = errorCode(error);
      setProblem({ code, text: apiErrorText(t, code) });
      return;
    }
    // Same site, signed in: the link works only for this buyer, for a few minutes.
    window.location.assign(data.url);
  };

  return (
    <Note tone="good" strong className="space-y-2">
      {item.digital_file_name ? (
        <p className="break-words font-semibold">
          {item.digital_file_name}
          {item.digital_size_bytes ? <span className="font-normal text-slate"> · {fileSize(item.digital_size_bytes)}</span> : null}
        </p>
      ) : null}
      <button type="button" disabled={busy} onClick={() => void open()} data-digital-download="" className={BUTTON}>
        {busy ? d.preparing : item.digital_delivery === "link" ? d.openLink : d.download}
      </button>
      <p className="text-sm text-slate">{fill(d.linkNote, { minutes: DOWNLOAD_LINK_MINUTES })}</p>
      {problem ? <ProblemNotice code={problem.code} text={problem.text} retry={() => void open()} busy={busy} /> : null}
    </Note>
  );
}
