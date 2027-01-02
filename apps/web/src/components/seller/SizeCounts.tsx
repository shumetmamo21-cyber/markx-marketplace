"use client";

import { useState } from "react";

import { useActing } from "@/lib/acting";
import { browserApi, errorCode } from "@/lib/api/browser";
import type { components } from "@/lib/api/schema";
import { apiErrorText, type ErrorTexts, fill, type Locale } from "@/lib/i18n";
import { BUTTON, BUTTON_QUIET } from "@/lib/ui";

import { ProblemNotice } from "../Resilience";
import type { SizesWords } from "./SizesField";

type Choice = components["schemas"]["SellerChoiceOut"];
const STEP = "inline-flex min-h-12 min-w-[min(3rem,48px)] items-center justify-center rounded-card border border-highland bg-white text-xl font-bold text-pine hover:bg-mint disabled:opacity-60";

// How many of each size are in the shop (D-209): one press for a piece more or less, or the number itself,
// and one button that keeps them all. What is typed and not kept yet stays when the page is read again; a
// pair that was sold meanwhile changes only the numbers that nobody has touched.
export function SizeCounts({ lang, sellerId, productId, choices, t }: { lang: Locale; sellerId: string; productId: string; choices: Choice[]; t: { sizes: SizesWords } & Pick<ErrorTexts, "apiErrors"> }) {
  const s = t.sizes;
  const { busy, act } = useActing();
  const [typed, setTyped] = useState<Record<string, string>>({});
  const [problem, setProblem] = useState<{ code: string; at: string | null } | null>(null);
  const [saved, setSaved] = useState(false);
    const now = (one: Choice) => typed[one.offer_id] ?? String(one.on_hand);
  const changed = choices.filter((one) => now(one).trim() !== "" && Number(now(one)) !== one.on_hand);
  // An empty number keeps the button: pressing it says what is missing.
  const empty = choices.some((one) => now(one).trim() === "");
  const type = (one: Choice, value: string) => {
    setSaved(false);
    setTyped((before) => ({ ...before, [one.offer_id]: value }));
  };
  const save = () => act(async () => {
    setProblem(null);
    const { error } = await browserApi.PUT("/api/v1/seller/{seller_id}/listings/{product_id}/counts", {
      params: { path: { seller_id: sellerId, product_id: productId }, query: { lang } },
      body: { counts: changed.map((one) => ({ offer_id: one.offer_id, on_hand: Number(now(one)) })) },
    });
    if (error) {
      const at = (error as { error?: { details?: { offer_id?: string } } }).error?.details?.offer_id ?? null;
      setProblem({ code: errorCode(error), at });
      return false;
    }
    setTyped({});
    setSaved(true);
    return true;
  });
  return (
    <form
      className="space-y-2"
      data-size-counts=""
      onSubmit={(event) => {
        event.preventDefault();
        void save();
      }}
    >
      <p className="text-sm font-semibold">{s.counts}</p>
      <ul className="divide-y divide-line rounded-card border border-line">
        {choices.map((one) => {
          const number = Number(now(one)) || 0;
          const place = changed.indexOf(one);
          const kept = problem?.at === one.offer_id;
          return (
            <li key={one.offer_id} className="flex flex-wrap items-center gap-x-3 gap-y-1 px-3 py-2">
              <div className="min-w-0 flex-1 basis-24">
                <p className="font-semibold wrap-anywhere">{one.label}</p>
                {one.reserved ? <p className={`text-sm ${kept ? "font-semibold text-clay" : "text-slate"}`}>{fill(s.kept, { count: one.reserved })}</p> : null}
                {one.on_hand === 0 && number === 0 ? <p className="text-sm font-semibold text-clay">{s.gone}</p> : null}
              </div>
              <div className="flex max-w-full items-center gap-1">
                <button type="button" disabled={number <= 0} onClick={() => type(one, String(Math.max(0, number - 1)))} className={STEP}><span aria-hidden="true">−</span><span className="sr-only">{fill(s.less, { which: one.label })}</span></button>
                <input type="number" min={0} max={1_000_000} step={1} required data-field={place < 0 ? undefined : `counts.${place}.on_hand`} inputMode="numeric" aria-label={fill(s.countOf, { which: one.label })} aria-invalid={kept || undefined} value={now(one)} onChange={(event) => type(one, event.target.value)} className="min-h-12 w-[min(4rem,72px)] rounded-card border border-line bg-white px-1 text-center" />
                <button type="button" onClick={() => type(one, String(number + 1))} className={STEP}><span aria-hidden="true">+</span><span className="sr-only">{fill(s.more, { which: one.label })}</span></button>
              </div>
            </li>
          );
        })}
      </ul>
      <button type="submit" disabled={busy || !(changed.length || empty)} className={changed.length ? BUTTON : BUTTON_QUIET}>{s.saveCounts}</button>
      {saved && !changed.length ? <p role="status" className="text-sm font-semibold text-highland">{s.savedCounts}</p> : null}
      {problem ? <ProblemNotice code={problem.code} text={problem.code === "stock_below_reserved" ? s.keptMore : apiErrorText(t, problem.code)} retry="submit" busy={busy} className="text-sm font-semibold text-clay" /> : null}
    </form>
  );
}
