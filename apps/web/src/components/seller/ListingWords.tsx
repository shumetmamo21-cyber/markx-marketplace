"use client";

import { type ReactNode, useState } from "react";

import type { Locale, Messages } from "@/lib/i18n";
import type { ListingValues } from "@/lib/listing-draft";
import { AREA, FIELD } from "@/lib/ui";

import { FoldTitle } from "../Fold";

// The title and the description of a shop's own product (D-147). One language is enough:
// the page's own stands first, the other is folded away. A field of the first is needed
// only while the other language has nothing in its place.
export function ListingWords({ lang, start, t, children }: { lang: Locale; start: ListingValues; t: Pick<Messages, "listings">; children?: ReactNode }) {
  const l = t.listings;
  const other = lang === "am" ? "en" : "am";
  const [title, setTitle] = useState(start[`title_${other}`] ?? "");
  const [words, setWords] = useState(start[`description_${other}`] ?? "");
  // Open where something stands in it when the page comes.
  const [open] = useState(Boolean(title || words));
  return (
    <>
      <label className="block space-y-1"><span className="text-sm font-semibold">{l.titleHere}</span><input name={`title_${lang}`} required={!title.trim()} minLength={2} maxLength={200} defaultValue={start[`title_${lang}`]} className={FIELD} /></label>
      {children}
      <label className="block space-y-1"><span className="text-sm font-semibold">{l.descriptionHere}</span><textarea name={`description_${lang}`} required={!words.trim()} maxLength={5000} rows={4} defaultValue={start[`description_${lang}`]} className={AREA} /></label>
      <details open={open} className="space-y-3">
        <FoldTitle>{l.otherLanguage}</FoldTitle>
        <p className="text-sm text-slate">{l.otherLanguageLead}</p>
        <label className="block space-y-1"><span className="text-sm font-semibold">{l.titleOther}</span><input name={`title_${other}`} lang={other} maxLength={200} value={title} onChange={(event) => setTitle(event.target.value)} className={FIELD} /></label>
        <label className="block space-y-1"><span className="text-sm font-semibold">{l.descriptionOther}</span><textarea name={`description_${other}`} lang={other} maxLength={5000} rows={3} value={words} onChange={(event) => setWords(event.target.value)} className={AREA} /></label>
      </details>
    </>
  );
}
