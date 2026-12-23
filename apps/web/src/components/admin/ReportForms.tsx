"use client";

import { browserApi } from "@/lib/api/browser";
import { fill, type Messages } from "@/lib/i18n";

import { field, StaffForm } from "./StaffForm";

// What staff do about a digital order that was said to be paid (D-135), and about
// Telegram accounts that their owners take off for good. Never a payment, never
// the item, never money.

type T = Pick<Messages, "admin" | "apiErrors">;
const area = "w-full rounded-card border border-line bg-white p-3";
const text = (form: FormData, name: string) => String(form.get(name) ?? "").trim();

export function LookAtReport({ partId, t }: { partId: string; t: T }) {
  return (
    <StaffForm t={t} label={t.admin.reportLook} onSubmit={() => browserApi.POST("/api/v1/admin/orders/seller-orders/{seller_order_id}/look-at-report", { params: { path: { seller_order_id: partId } } })}>
      {null}
    </StaffForm>
  );
}

export function EndReported({ partId, t }: { partId: string; t: T }) {
  return (
    <StaffForm
      t={t}
      danger
      label={t.admin.reportEnd}
      onSubmit={(form) =>
        browserApi.POST("/api/v1/admin/orders/seller-orders/{seller_order_id}/end-reported", { params: { path: { seller_order_id: partId } }, body: { reason: text(form, "reason") } })
      }
    >
      <label className="block space-y-1"><span className="font-semibold">{t.admin.reportEndReason}</span><textarea name="reason" required minLength={3} maxLength={500} rows={3} className={area} /></label>
    </StaffForm>
  );
}

export function CheckRemoval({ removalId, t }: { removalId: string; t: T }) {
  const a = t.admin;
  return (
    <StaffForm
      t={t}
      label={a.removalCheck}
      onSubmit={(form) =>
        browserApi.POST("/api/v1/admin/telegram-removals/{removal_id}/check", {
          params: { path: { removal_id: removalId } },
          body: { order_code: text(form, "order_code"), item: text(form, "item"), ordered_on: text(form, "ordered_on") },
        })
      }
    >
      <p className="text-sm">{a.removalCheckLead}</p>
      <label className="block space-y-1"><span className="block text-sm font-semibold">{a.accountsOrderCode}</span><input name="order_code" required maxLength={40} autoComplete="off" className={field} /></label>
      <label className="block space-y-1"><span className="block text-sm font-semibold">{a.accountsItem}</span><input name="item" required maxLength={200} autoComplete="off" className={field} /></label>
      <label className="block space-y-1"><span className="block text-sm font-semibold">{a.accountsOrderedOn}</span><input name="ordered_on" type="date" required className={field} /></label>
    </StaffForm>
  );
}

export function ApproveRemoval({ removalId, t }: { removalId: string; t: T }) {
  return (
    <StaffForm t={t} label={t.admin.removalApprove} onSubmit={() => browserApi.POST("/api/v1/admin/telegram-removals/{removal_id}/approve", { params: { path: { removal_id: removalId } } })}>
      {null}
    </StaffForm>
  );
}

export function StopRemoval({ removalId, name, t }: { removalId: string; name: string; t: T }) {
  return (
    <StaffForm t={t} danger label={fill(t.admin.removalStopFor, { name })} onSubmit={(form) => browserApi.POST("/api/v1/admin/telegram-removals/{removal_id}/stop", { params: { path: { removal_id: removalId } }, body: { reason: text(form, "reason") } })}>
      <label className="block space-y-1"><span className="block text-sm font-semibold">{t.admin.removalStopReason}</span><input name="reason" required minLength={3} maxLength={500} className={field} /></label>
    </StaffForm>
  );
}
