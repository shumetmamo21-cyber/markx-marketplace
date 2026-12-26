"use client";

import { useState } from "react";

import { browserApi, errorCode } from "@/lib/api/browser";
import type { Messages } from "@/lib/i18n";
import { BUTTON, FIELD } from "@/lib/ui";

import { ProblemNotice } from "./Resilience";

type Status = "idle" | "sending" | "sent" | "failed";

// "No result leads to a product-request form" (blueprint I.5, D.8).
export function ProductRequestForm({ query, t }: { query: string; t: Messages["search"] }) {
  const [status, setStatus] = useState<Status>("idle");
  const [code, setCode] = useState("unknown");
  if (status === "sent") {
    return <p role="status" className="font-semibold text-highland">{t.requestSent}</p>;
  }
  return (
    <form
      className="space-y-3"
      onSubmit={async (event) => {
        event.preventDefault();
        const form = new FormData(event.currentTarget);
        setStatus("sending");
        const note = String(form.get("note") ?? "").trim();
        const phone = String(form.get("phone") ?? "").trim();
        const { error } = await browserApi.POST("/api/v1/product-requests", {
          body: {
            query: String(form.get("query") ?? "").trim() || query,
            note: note || null,
            contact_phone: phone || null,
          },
        });
        setCode(errorCode(error));
        setStatus(error ? "failed" : "sent");
      }}
    >
      <label className="block space-y-1">
        <span className="text-sm font-semibold">{t.requestWords}</span>
        <input name="query" required maxLength={100} defaultValue={query.slice(0, 100)} className={FIELD} />
      </label>
      <label className="block space-y-1">
        <span className="text-sm font-semibold">{t.requestNote}</span>
        <input name="note" maxLength={500} className={FIELD} />
      </label>
      <label className="block space-y-1">
        <span className="text-sm font-semibold">{t.requestPhone}</span>
        <input name="phone" type="tel" inputMode="tel" autoComplete="tel" className={FIELD} />
      </label>
      {status === "failed" ? <ProblemNotice code={code} text={t.requestFailed} retry="submit" className="text-clay" /> : null}
      <button
        type="submit"
        disabled={status === "sending"}
        className={BUTTON}
      >
        {t.requestSend}
      </button>
    </form>
  );
}
