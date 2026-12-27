"use client";

import { browserApi } from "@/lib/api/browser";
import type { Messages } from "@/lib/i18n";

import { field, StaffForm } from "./StaffForm";

type T = Pick<Messages, "admin" | "apiErrors"> & { questions: Pick<Messages["questions"], "takeDown" | "takeDownReason" | "putBack"> };

/** Question and answer go from every page, with a reason (D-172). */
export function TakeDownQuestion({ id, t }: { id: string; t: T }) {
  return (
    <StaffForm t={t} danger label={t.questions.takeDown} onSubmit={(form) => browserApi.POST("/api/v1/admin/questions/{question_id}/take-down", { params: { path: { question_id: id } }, body: { reason: String(form.get("reason") ?? "").trim() } })}>
      <label className="block space-y-1"><span className="block text-sm font-semibold">{t.questions.takeDownReason}</span><input name="reason" required minLength={3} maxLength={500} autoComplete="off" className={field} /></label>
    </StaffForm>
  );
}

export function PutBackQuestion({ id, t }: { id: string; t: T }) {
  return (
    <StaffForm t={t} label={t.questions.putBack} onSubmit={() => browserApi.POST("/api/v1/admin/questions/{question_id}/put-back", { params: { path: { question_id: id } } })}>
      {null}
    </StaffForm>
  );
}
