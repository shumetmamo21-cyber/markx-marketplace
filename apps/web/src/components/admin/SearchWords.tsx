"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";

import { browserApi, errorCode } from "@/lib/api/browser";
import type { components } from "@/lib/api/schema";
import { apiErrorText, listed, type Messages } from "@/lib/i18n";
import { FIELD } from "@/lib/ui";

import { ProblemNotice } from "../Resilience";
import { StaffForm } from "./StaffForm";

type Meaning = components["schemas"]["MeaningOut"];
type T = { admin: Messages["admin"]; apiErrors: Messages["apiErrors"] };
type Said = Messages["labels"]["wordWhat"];
const WHAT = ["goods", "brand", "who", "colour", "material", "size", "condition", "filler", "head"] as const;

/** However somebody parts them: commas of both languages, semicolons, new lines. */
export const several = (typed: FormDataEntryValue | null): string[] => String(typed ?? "").split(/[,;፣፤\n]/).map((word) => word.trim()).filter(Boolean);

/** One meaning with every word for it (D-169): a new one, or a correction of one that is there. */
export function MeaningForm({ meaning, categories, what, t }: { meaning?: Meaning; categories: { slug: string; label: string }[]; what: Said; t: T }) {
  const a = t.admin;
  return (
    <StaffForm
      t={t}
      label={meaning ? a.wordsSave : a.wordsAdd}
      clears={!meaning}
      onSubmit={(form) => {
        const body = {
          what: String(form.get("what")) as Meaning["what"],
          category: String(form.get("category") ?? "") || null,
          broader: meaning?.broader ?? [],
          english: several(form.get("english")), amharic: several(form.get("amharic")), latin: several(form.get("latin")),
        };
        return meaning
          ? browserApi.PUT("/api/v1/admin/search/words/{code}", { params: { path: { code: meaning.code } }, body })
          : browserApi.POST("/api/v1/admin/search/words", { body });
      }}
    >
      {([["english", a.wordsEnglish, "en"], ["amharic", a.wordsAmharic, "am"], ["latin", a.wordsLatin, undefined]] as const).map(([name, label, language]) => (
        <label key={name} className="block space-y-1">
          <span className="text-sm font-semibold">{label}</span>
          <textarea name={name} rows={meaning ? 3 : 2} lang={language} defaultValue={meaning && listed(meaning[name], language ?? "en")} className={FIELD} />
        </label>
      ))}
      <div className="grid gap-2 sm:grid-cols-2">
        <label className="space-y-1">
          <span className="block text-sm font-semibold">{a.wordsWhat}</span>
          <select name="what" defaultValue={meaning?.what ?? "goods"} className={FIELD}>
            {WHAT.map((one) => <option key={one} value={one}>{what[one]}</option>)}
          </select>
        </label>
        <label className="space-y-1">
          <span className="block text-sm font-semibold">{a.wordsCategory}</span>
          <select name="category" defaultValue={meaning?.category ?? ""} className={FIELD}>
            <option value="">{a.wordsNoCategory}</option>
            {categories.map((one) => <option key={one.slug} value={one.slug}>{one.label}</option>)}
          </select>
        </label>
      </div>
    </StaffForm>
  );
}

/** Switch a meaning off or on again, and take back what staff wrote about it. */
export function MeaningButtons({ meaning, t }: { meaning: Meaning; t: T }) {
  const router = useRouter();
  const [busy, setBusy] = useState(false);
  const [failed, setFailed] = useState<{ code: string; again: () => Promise<{ error?: unknown }> } | null>(null);
  const a = t.admin;
  const path = { params: { path: { code: meaning.code } } };
  const act = async (call: () => Promise<{ error?: unknown }>) => {
    setBusy(true);
    setFailed(null);
    const { error } = await call();
    setBusy(false);
    if (error) return setFailed({ code: errorCode(error), again: call });
    router.refresh();
  };
  const plain = "min-h-12 px-3 font-semibold underline disabled:opacity-60";
  return (
    <div className="flex flex-wrap items-center gap-2">
      <button type="button" disabled={busy} className={plain} onClick={() => void act(() => browserApi.POST("/api/v1/admin/search/words/{code}/switch", { ...path, body: { is_active: !meaning.is_active } }))}>
        {meaning.is_active ? a.wordsSwitchOff : a.wordsSwitchOn}
      </button>
      {meaning.by_staff ? (
        <button type="button" disabled={busy} className={plain} onClick={() => void act(() => browserApi.DELETE("/api/v1/admin/search/words/{code}", path))}>
          {a.wordsBack}
        </button>
      ) : null}
      {failed ? <ProblemNotice code={failed.code} text={apiErrorText(t, failed.code)} retry={() => void act(failed.again)} busy={busy} className="text-sm font-semibold text-clay" /> : null}
    </div>
  );
}
