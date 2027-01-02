"use client";

import { useState } from "react";

import type { components } from "@/lib/api/schema";
import { fill, type Messages } from "@/lib/i18n";
import type { Item } from "@/lib/settling";
import { AREA, BUTTON_FINAL, BUTTON_QUIET, FIELD } from "@/lib/ui";
import { howMany, type UnitWords } from "@/lib/units";

export type Report = components["schemas"]["ProblemIn"];
type Type = Report["problem_type"];
type Wish = NonNullable<Report["wish"]>;
const GOODS: Type[] = ["wrong_item", "not_as_described", "damaged", "does_not_fit", "not_received", "suspected_fake", "other"];
/** MarkX's staff always decide these (`STAFF_DECIDE` of the API). */
const FOR_STAFF: Type[] = ["not_received", "suspected_fake"];
const DIGITAL: Type[] = ["file_does_not_open", "key_does_not_work", "not_as_described", "suspected_fake", "other"];

export type ReportWords = {
  settle: Pick<Messages["settle"], "goods" | "howMany" | "wish" | "wish_another_piece" | "wish_another_digital" | "wish_part_back" | "wish_all_back" | "wish_unknown" | "reportNext" | "reportStaff" | "markOne" | "back" | "whichFits" | "whichFitsAny">;
  kind: string;
  description: string;
  send: string;
  types: Messages["problemType"];
  units: UnitWords;
};

/** The words of a digital item: a file does not have a key, and a key is no file. */
const fits = (type: Type, items: Item[]) =>
  type === "file_does_not_open" ? items.some((one) => one.digital_delivery !== "key") : type === "key_does_not_work" ? items.some((one) => one.digital_delivery === "key") : true;

// "Report a problem" (C-16, D-176): which goods are wrong, what is wrong with them, and what the buyer
// would like. One thing that was bought is marked by itself.
export function ReportProblem({ items, digital, hours, busy, onSend, onBack, words: w }: { items: Item[]; digital: boolean; hours: number; busy: boolean; onSend: (report: Report) => void; onBack: () => void; words: ReportWords }) {
  const s = w.settle;
  const single = items.length === 1;
  const [marked, setMarked] = useState<Record<string, number>>(single ? { [items[0]!.id]: items[0]!.quantity } : {});
  const [none, setNone] = useState(false);
  const types = digital ? DIGITAL.filter((type) => fits(type, items)) : GOODS;
  const [kind, setKind] = useState<Type>(types[0]!);
  const [wish, setWish] = useState<Wish>("unknown");
  // Of a product in several sizes: which one would fit (D-209).
  const sized = kind === "does_not_fit" || wish === "another_piece" ? items.filter((item) => item.id in marked && item.sizes?.some((one) => one.available > 0 && one.label !== item.variant_label)) : [];
  const asked = !single || items[0]!.quantity > 1;
  const wishes: [Wish, string][] = [["another_piece", digital ? s.wish_another_digital : s.wish_another_piece], ["part_back", s.wish_part_back], ["all_back", s.wish_all_back], ["unknown", s.wish_unknown]];
  return (
    <form
      className="space-y-4 rounded-card border border-line p-3"
      data-report-problem=""
      onSubmit={(event) => {
        event.preventDefault();
        if (!Object.keys(marked).length) return setNone(true);
        const form = new FormData(event.currentTarget);
        onSend({ problem_type: String(form.get("type")) as Type, description: String(form.get("description") ?? "").trim(), wish: String(form.get("wish")) as Wish, goods: marked, sizes: sized.length ? Object.fromEntries(sized.flatMap((item) => (form.get(`size-${item.id}`) ? [[item.id, String(form.get(`size-${item.id}`))]] : []))) : null });
      }}
    >
      {!asked ? null : (
        <fieldset className="space-y-1">
          <legend className="text-sm font-semibold">{s.goods}</legend>
          {items.map((item, index) => (
            <div key={item.id} className="flex flex-wrap items-center justify-between gap-x-3">
              <label className="flex min-h-12 min-w-0 flex-1 basis-48 items-center gap-3">
                {single ? null : (
                  <input
                    type="checkbox" autoFocus={index === 0} checked={item.id in marked} className="h-5 w-5 shrink-0"
                    onChange={(event) => {
                      setNone(false);
                      setMarked(event.target.checked ? { ...marked, [item.id]: item.quantity } : Object.fromEntries(Object.entries(marked).filter(([id]) => id !== item.id)));
                    }}
                  />
                )}
                <span className="min-w-0 wrap-anywhere">{item.title}{item.variant_label ? ` (${item.variant_label})` : ""}</span>
              </label>
              {item.quantity > 1 && item.id in marked ? (
                <label className="flex flex-wrap items-center gap-x-2 text-sm">
                  {s.howMany}
                  <span className={item.unit === "piece" ? "w-20" : "w-32"}>
                    <select value={marked[item.id]} autoFocus={single} onChange={(event) => setMarked({ ...marked, [item.id]: Number(event.target.value) })} className={FIELD}>
                      {Array.from({ length: item.quantity }, (_, one) => <option key={one} value={one + 1}>{howMany(one + 1, item.unit, w.units)}</option>)}
                    </select>
                  </span>
                </label>
              ) : null}
            </div>
          ))}
          {none ? <p role="alert" className="text-sm font-semibold text-clay">{s.markOne}</p> : null}
        </fieldset>
      )}
      <label className="block space-y-1">
        <span className="text-sm font-semibold">{w.kind}</span>
        {/* The button that opened the form is gone: the reader goes on at the first question. */}
        <select name="type" autoFocus={!asked} value={kind} onChange={(event) => setKind(event.target.value as Type)} className={FIELD}>
          {types.map((type) => <option key={type} value={type}>{w.types[type]}</option>)}
        </select>
      </label>
      <label className="block space-y-1">
        <span className="text-sm font-semibold">{w.description}</span>
        <textarea name="description" required minLength={3} maxLength={2000} rows={3} className={AREA} />
      </label>
      <fieldset>
        <legend className="text-sm font-semibold">{s.wish}</legend>
        {wishes.map(([one, text]) => (
          <label key={one} className="flex min-h-12 items-center gap-3"><input type="radio" name="wish" value={one} checked={wish === one} onChange={() => setWish(one)} className="h-5 w-5 shrink-0" />{text}</label>
        ))}
      </fieldset>
      {sized.map((item) => (
        <label key={item.id} className="block space-y-1" data-which-fits="">
          <span className="text-sm font-semibold">{s.whichFits}{items.length > 1 ? ` (${item.title})` : ""}</span>
          <select name={`size-${item.id}`} defaultValue="" className={FIELD}>
            <option value="">{s.whichFitsAny}</option>
            {item.sizes?.filter((one) => one.available > 0 && one.label !== item.variant_label).map((one) => <option key={one.offer_id} value={one.offer_id}>{one.label}</option>)}
          </select>
        </label>
      ))}
      <p className="text-sm text-slate">{FOR_STAFF.includes(kind) ? s.reportStaff : fill(s.reportNext, { hours })}</p>
      <div className="flex flex-wrap gap-2">
        <button type="submit" disabled={busy} className={BUTTON_FINAL}>{w.send}</button>
        <button type="button" disabled={busy} onClick={onBack} className={BUTTON_QUIET}>{s.back}</button>
      </div>
    </form>
  );
}
