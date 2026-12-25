"use client";

import { useState } from "react";

import { browserApi, errorCode } from "@/lib/api/browser";
import type { components } from "@/lib/api/schema";
import { formatDay } from "@/lib/format";
import { apiErrorText, around, fill, type Locale } from "@/lib/i18n";
import type { ReadingWords } from "@/lib/reading";
import { BUTTON, BUTTON_QUIET, CARD } from "@/lib/ui";

import { PageLink } from "../PageLink";
import { ProblemNotice } from "../Resilience";

type Correction = components["schemas"]["CorrectionOut"];
type Decision = "taken" | "left";

/** Some of the corrections, and the way to the next ones. Those that were decided leave the
 * list that waits, so the next page begins that much earlier. */
export function Corrections({ some, from, more, next, waits, lang, t }: { some: Correction[]; from: number; more: boolean; next: { href: string; label: string }; waits: boolean; lang: Locale; t: ReadingWords }) {
  const [decided, setDecided] = useState<ReadonlySet<string>>(new Set());
  const start = from + some.length - (waits ? decided.size : 0);
  return (
    <>
      <ul className="space-y-4">{some.map((one) => <CorrectionCard key={one.id} correction={one} lang={lang} t={t} decided={() => setDecided((before) => new Set([...before, one.id]))} />)}</ul>
      {more ? <PageLink href={`${next.href}&from=${start}`} className={BUTTON_QUIET}>{next.label}</PageLink> : null}
    </>
  );
}

/** The text as it is and the better one, one above the other (D-157): "Take it" or "Leave
 * it". The card stays where it is, so that a slip of the finger can be put right. */
function CorrectionCard({ correction: c, lang, t, decided }: { correction: Correction; lang: Locale; t: ReadingWords; decided: () => void }) {
  const r = t.reading;
  const [before, after] = around(r.english, "text");
  const [decision, setDecision] = useState<Decision | null>(c.decision);
  const [busy, setBusy] = useState<Decision | null>(null);
  const [problem, setProblem] = useState<{ code: string; of: Decision } | null>(null);
  async function decide(what: Decision) {
    setBusy(what);
    setProblem(null);
    const { error } = await browserApi.POST("/api/v1/admin/amharic/corrections/{reading_id}", { params: { path: { reading_id: c.id } }, body: { decision: what } });
    setBusy(null);
    if (error) setProblem({ code: errorCode(error), of: what });
    else {
      setDecision(what);
      decided();
    }
  }
  return (
    <li className={`${CARD} space-y-3 p-4`} data-correction={decision ?? "waiting"}>
      <div>
        <p className="text-sm font-semibold text-slate">{r.now}</p>
        <p lang="am" className="whitespace-pre-line break-words text-lg">{c.am}</p>
      </div>
      <div className="rounded-card bg-mint p-3">
        <p className="text-sm font-semibold text-slate">{r.proposed}</p>
        <p lang="am" className="whitespace-pre-line break-words text-lg font-semibold">{c.better}</p>
      </div>
      <p className="whitespace-pre-line break-words text-sm text-slate">{before}<span lang="en">{c.en}</span>{after}</p>
      <p className="text-sm text-slate">{fill(r.where, { place: lang === "am" ? c.where_am : c.where_en })}</p>
      <p className="break-words text-sm text-slate">{fill(r.by, { who: c.who, date: formatDay(c.created_at, lang) })}</p>
      <p role="status" className="font-semibold text-highland">{decision === "taken" ? r.saidTaken : decision === "left" ? r.saidLeft : ""}</p>
      <div className="flex flex-wrap gap-2">
        {decision === "taken" ? null : <button type="button" disabled={busy !== null} onClick={() => void decide("taken")} className={decision ? BUTTON_QUIET : BUTTON}>{r.take}</button>}
        {decision === "left" ? null : <button type="button" disabled={busy !== null} onClick={() => void decide("left")} className={BUTTON_QUIET}>{r.leave}</button>}
      </div>
      {problem ? <ProblemNotice code={problem.code} text={apiErrorText(t, problem.code)} busy={busy !== null} retry={() => void decide(problem.of)} /> : null}
    </li>
  );
}
