"use client";

import { browserApi } from "@/lib/api/browser";
import type { AskWords } from "@/lib/ask-again";
import { STAFF_ROLES, type StaffRole } from "@/lib/staff-roles";
import type { StaffAccountTexts } from "@/lib/team-words";

import { field, StaffForm } from "./StaffForm";

// The two forms beside each member of staff (AD-06, C.4; D-065): another
// role, and switching the account off or on. The API refuses what may not be
// (one's own account, the last super administrator); the form says it.

const text = (form: FormData, name: string) => String(form.get(name) ?? "").trim();

export function StaffRoleForm({ staffId, role, asks, t, roleLabels }: { staffId: string; role: string; asks: AskWords; t: StaffAccountTexts; roleLabels: Record<StaffRole, string> }) {
  const a = t.admin;
  return (
    <StaffForm t={t} asks={asks} label={a.changeRole} onSubmit={(form) => browserApi.POST("/api/v1/admin/staff/{staff_id}/role", { params: { path: { staff_id: staffId } }, body: { role: text(form, "role") as StaffRole } })}>
      <select name="role" defaultValue={role} aria-label={a.staffRole} className={field}>
        {STAFF_ROLES.map((r) => <option key={r} value={r}>{roleLabels[r]}</option>)}
      </select>
    </StaffForm>
  );
}

/** Off at once; on again is an important step (D-190). */
export function StaffActiveForm({ staffId, active, asks, t }: { staffId: string; active: boolean; asks: AskWords; t: StaffAccountTexts }) {
  const a = t.admin;
  return (
    <StaffForm t={t} asks={asks} danger={active} label={active ? a.switchOff : a.switchOn} onSubmit={(form) => browserApi.POST("/api/v1/admin/staff/{staff_id}/active", { params: { path: { staff_id: staffId } }, body: { active: !active, reason: text(form, "reason") } })}>
      <label className="block space-y-1"><span className="text-sm font-semibold">{a.switchReason}</span><input name="reason" required minLength={3} maxLength={500} className={field} /></label>
    </StaffForm>
  );
}
