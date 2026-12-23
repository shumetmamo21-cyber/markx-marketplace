"use client";

import { useState } from "react";

import { browserApi } from "@/lib/api/browser";
import type { Messages } from "@/lib/i18n";
import { sendOnce } from "@/lib/send-once";

import { StaffForm } from "./StaffForm";

// What staff do about an order that the shop says did not arrive (D-134), and
// their answers to people who ask about their data.

type T = Pick<Messages, "admin" | "apiErrors">;
const area = "w-full rounded-card border border-line bg-white p-3";
const text = (form: FormData, name: string) => String(form.get(name) ?? "").trim();

export function WriteToBothForm({ partId, t }: { partId: string; t: T }) {
  const [once] = useState(() => sendOnce());
  return (
    <StaffForm
      t={t}
      label={t.admin.askBothSend}
      clears
      onSubmit={async (form) => {
        const body = text(form, "body");
        const sent = await browserApi.POST("/api/v1/admin/orders/seller-orders/{seller_order_id}/conversation", {
          params: { path: { seller_order_id: partId } },
          body: { body, idempotency_key: once.keyFor(body) },
        });
        if (!sent.error) once.arrived();
        return sent;
      }}
    >
      <textarea name="body" aria-label={t.admin.askBoth} required maxLength={2000} rows={3} className={area} />
    </StaffForm>
  );
}

export function DecideReceivedForm({ partId, t }: { partId: string; t: T }) {
  const a = t.admin;
  return (
    <StaffForm
      t={t}
      label={a.decide}
      onSubmit={(form) =>
        browserApi.POST("/api/v1/admin/orders/seller-orders/{seller_order_id}/decide-received", {
          params: { path: { seller_order_id: partId } },
          body: { delivered: form.get("delivered") === "yes", reason: text(form, "reason") },
        })
      }
    >
      <fieldset className="space-y-2">
        <legend className="font-bold">{a.wasDelivered}</legend>
        {/* Neither is chosen beforehand: one of them costs the shop its fee. */}
        <label className="flex min-h-12 items-center gap-3"><input type="radio" name="delivered" value="yes" required className="h-5 w-5" />{a.wasDeliveredYes}</label>
        <label className="flex min-h-12 items-center gap-3"><input type="radio" name="delivered" value="no" required className="h-5 w-5" />{a.wasDeliveredNo}</label>
      </fieldset>
      <label className="block space-y-1"><span className="font-semibold">{a.wasDeliveredReason}</span><textarea name="reason" required minLength={3} maxLength={500} rows={3} className={area} /></label>
    </StaffForm>
  );
}

export function AnswerDataRequest({ requestId, t }: { requestId: string; t: T }) {
  const [once] = useState(() => sendOnce());
  return (
    <StaffForm
      t={t}
      label={t.admin.dataAnswerSend}
      clears
      onSubmit={async (form) => {
        const body = text(form, "body");
        const sent = await browserApi.POST("/api/v1/admin/data-requests/{request_id}/answer", {
          params: { path: { request_id: requestId } },
          body: { body, idempotency_key: once.keyFor(body) },
        });
        if (!sent.error) once.arrived();
        return sent;
      }}
    >
      <label className="block space-y-1"><span className="text-sm font-semibold">{t.admin.dataAnswer}</span><textarea name="body" required maxLength={5000} rows={4} className={area} /></label>
    </StaffForm>
  );
}

export function CloseDataRequest({ requestId, t }: { requestId: string; t: T }) {
  const close = (outcome: "done" | "refused") => () =>
    browserApi.POST("/api/v1/admin/data-requests/{request_id}/close", { params: { path: { request_id: requestId } }, body: { outcome } });
  return (
    <div className="flex flex-wrap gap-3 border-t border-line pt-3">
      <StaffForm t={t} label={t.admin.dataCloseDone} onSubmit={close("done")}>{null}</StaffForm>
      <StaffForm t={t} label={t.admin.dataCloseRefused} danger onSubmit={close("refused")}>{null}</StaffForm>
    </div>
  );
}
