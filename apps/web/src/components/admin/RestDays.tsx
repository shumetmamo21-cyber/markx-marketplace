"use client";

import { browserApi } from "@/lib/api/browser";
import { formatDate } from "@/lib/format";
import type { ErrorTexts, Locale, Messages } from "@/lib/i18n";
import type { components } from "@/lib/api/schema";
import { CARD, FIELD, HEADING } from "@/lib/ui";

import { StaffForm } from "./StaffForm";

/** Days of rest for everybody (D-171): entered here by the super administrator, with a name in
 * both languages, and taken back when one was a mistake. */
export function RestDays({ days, first, lang, words, t }: { days: components["schemas"]["RestDayOut"][]; first: string; lang: Locale; words: Messages["restDays"]; t: ErrorTexts & { admin: Pick<Messages["admin"], "done"> } }) {
  const text = (form: FormData, name: string) => String(form.get(name) ?? "").trim();
  const say = (day: string, name_en: string, name_am: string, is_active: boolean) =>
    browserApi.PUT("/api/v1/admin/rest-days/{day}", { params: { path: { day } }, body: { name_en, name_am, is_active } });
  return (
    <section aria-labelledby="rest-days" className={`${CARD} space-y-3 p-4`} data-rest-days="">
      <h2 id="rest-days" className={HEADING}>{words.title}</h2>
      <p className="text-sm text-slate">{words.lead}</p>
      {days.length ? (
        <ul className="divide-y divide-line">
          {days.map((one) => (
            <li key={one.day} className="space-y-1 py-3">
              <p className="font-semibold">{formatDate(one.day, lang)}</p>
              <p className="text-sm"><span lang="en">{one.name_en}</span> · <span lang="am">{one.name_am}</span></p>
              <StaffForm t={t} label={words.remove} danger onSubmit={() => say(one.day, one.name_en, one.name_am, false)}>{null}</StaffForm>
            </li>
          ))}
        </ul>
      ) : <p className="font-semibold">{words.none}</p>}
      <StaffForm t={t} label={words.add} clears onSubmit={(form) => say(text(form, "day"), text(form, "name_en"), text(form, "name_am"), true)}>
        <label className="block max-w-xs space-y-1"><span className="block text-sm font-semibold">{words.day}</span><input name="day" type="date" required min={first} className={FIELD} /></label>
        <label className="block space-y-1"><span className="block text-sm font-semibold">{words.nameEn}</span><input name="name_en" lang="en" required maxLength={80} className={FIELD} /></label>
        <label className="block space-y-1"><span className="block text-sm font-semibold">{words.nameAm}</span><input name="name_am" lang="am" required maxLength={80} className={FIELD} /></label>
      </StaffForm>
    </section>
  );
}
