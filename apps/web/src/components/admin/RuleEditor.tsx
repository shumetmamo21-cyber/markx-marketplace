"use client";

import { useRouter } from "next/navigation";
import { useEffect, useRef, useState } from "react";
import { flushSync } from "react-dom";

import { browserApi, errorCode } from "@/lib/api/browser";
import { formatDate } from "@/lib/format";
import { apiErrorText, fill, type Locale } from "@/lib/i18n";
import { gapsIn, type RuleKind, withSign } from "@/lib/rule-text";
import type { EditorTexts } from "@/lib/rule-words";
import { AREA, BUTTON, BUTTON_QUIET, CARD, CHIP, CHIP_CHOSEN, FIELD, HEADING } from "@/lib/ui";

import { ProblemNotice } from "../Resilience";
import { RuleText } from "../RuleText";

type Problem = { code: string; text: string } | null;

/** Writing one of MarkX's rules on a phone (D-153): one language at a time, its preview
 * below, then "Save"; and "Publish", which takes only what was saved, and asks once more. */
export function RuleEditor({ kind, lang, text, today, newest, t }: { kind: RuleKind; lang: Locale; text: { en: string; am: string; revision: number }; today: string; newest: number; t: EditorTexts }) {
  const router = useRouter();
  const r = t.rules;
  const [shown, setShown] = useState<Locale>(lang);
  const [body, setBody] = useState<Record<Locale, string>>({ en: text.en, am: text.am });
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState<Problem>(null);
  const [day, setDay] = useState(today);
  const [asking, setAsking] = useState(false);
  const area = useRef<HTMLTextAreaElement>(null);
  const ask = useRef<HTMLParagraphElement>(null);
  const changed = body.en !== text.en || body.am !== text.am;
  const gaps = { en: gapsIn(body.en), am: gapsIn(body.am) };

  // Nothing written is lost by a tap beside the page.
  useEffect(() => {
    if (!changed) return;
    const stay = (event: BeforeUnloadEvent) => event.preventDefault();
    window.addEventListener("beforeunload", stay);
    return () => window.removeEventListener("beforeunload", stay);
  }, [changed]);
  useEffect(() => {
    if (asking) ask.current?.focus();
  }, [asking]);

  function put(sign: "# " | "- ") {
    const field = area.current;
    if (!field) return;
    const made = withSign(field.value, field.selectionStart, field.selectionEnd, sign);
    // At once, so that what is typed next stands behind the sign.
    flushSync(() => setBody((now) => ({ ...now, [shown]: made.body })));
    field.focus();
    field.setSelectionRange(made.to, made.to);
  }

  async function send(call: () => Promise<{ error?: unknown }>) {
    setBusy(true);
    setProblem(null);
    const { error } = await call();
    setBusy(false);
    if (error) return setProblem({ code: errorCode(error), text: apiErrorText(t, errorCode(error)) });
    setAsking(false);
    router.refresh();
  }

  const save = () => send(() => browserApi.PUT("/api/v1/admin/rules/{kind}", { params: { path: { kind } }, body: { body_en: body.en, body_am: body.am, revision: text.revision } }));
  const publish = () => send(() => browserApi.POST("/api/v1/admin/rules/{kind}/publish", { params: { path: { kind } }, body: { revision: text.revision, holds_from: day } }));

  return (
    <div className="grid items-start gap-4 lg:grid-cols-2">
      <section aria-labelledby="write" className={`${CARD} min-w-0 space-y-3 p-4`}>
        <h2 id="write" className={HEADING}>{r.write}</h2>
        <p className="text-sm text-slate">{r.writeHow}</p>
        <div role="group" aria-label={r.language} className="flex flex-wrap gap-2">
          {(["am", "en"] as const).map((one) => (
            <button key={one} type="button" aria-pressed={shown === one} onClick={() => setShown(one)} className={shown === one ? CHIP_CHOSEN : CHIP}>
              {r[`language_${one}`]}{gaps[one] ? ` (${gaps[one]})` : ""}
            </button>
          ))}
        </div>
        <div className="flex flex-wrap gap-2">
          <button type="button" onClick={() => put("# ")} className={BUTTON_QUIET}>{r.heading}</button>
          <button type="button" onClick={() => put("- ")} className={BUTTON_QUIET}>{r.point}</button>
        </div>
        <label className="block space-y-1">
          <span className="block text-sm font-semibold">{fill(r.field, { language: r[`language_${shown}`] })}</span>
          <textarea
            ref={area}
            name={`body_${shown}`}
            lang={shown}
            rows={18}
            maxLength={60_000}
            value={body[shown]}
            onChange={(event) => setBody({ ...body, [shown]: event.target.value })}
            className={AREA}
          />
        </label>
        <p aria-live="polite" className="text-sm font-semibold">{changed ? r.notSaved : text.revision ? r.allSaved : r.firstDraft}</p>
        <button type="button" disabled={busy || !changed} onClick={() => void save()} className={BUTTON}>{r.save}</button>
        {problem && !asking ? <ProblemNotice code={problem.code} text={problem.text} busy={busy} /> : null}
      </section>
      <div className="min-w-0 space-y-4">
        <section aria-labelledby="preview" className={`${CARD} space-y-2 p-4`}>
          <h2 id="preview" className="text-sm font-semibold text-slate">{r.preview}</h2>
          <div lang={shown} className="max-h-[70dvh] overflow-y-auto break-words" tabIndex={0} role="group" aria-labelledby="preview">
            <p className="text-2xl font-extrabold">{r.titles[shown]}</p>
            <RuleText body={body[shown]} />
          </div>
        </section>
        <section aria-labelledby="publish" className={`${CARD} space-y-3 p-4`}>
          <h2 id="publish" className={HEADING}>{r.publish}</h2>
          <p className="text-sm text-slate">{r.publishLead}</p>
          {gaps.en + gaps.am > 0 ? <p className="font-semibold">{fill(r.publishGaps, { am: gaps.am, en: gaps.en })}</p> : null}
          {changed ? <p className="font-semibold">{r.publishSaveFirst}</p> : null}
          <label className="block space-y-1">
            <span className="block text-sm font-semibold">{r.holdsFrom}</span>
            <input type="date" name="holds_from" required min={today} value={day} onChange={(event) => setDay(event.target.value)} className={FIELD} />
          </label>
          {asking ? (
            <div className="space-y-3 rounded-card border border-highland p-3">
              <p ref={ask} tabIndex={-1} className="font-semibold">{fill(r.publishSure, { version: newest + 1, date: formatDate(day, lang) })}</p>
              <div className="flex flex-wrap gap-2">
                <button type="button" disabled={busy} onClick={() => void publish()} className={BUTTON}>{r.publishYes}</button>
                <button type="button" disabled={busy} onClick={() => setAsking(false)} className={BUTTON_QUIET}>{r.publishNo}</button>
              </div>
              {problem ? <ProblemNotice code={problem.code} text={problem.text} busy={busy} /> : null}
            </div>
          ) : (
            <button type="button" disabled={busy || changed || !text.revision || gaps.en + gaps.am > 0 || !day} onClick={() => { setProblem(null); setAsking(true); }} className={BUTTON}>{r.publish}</button>
          )}
        </section>
      </div>
    </div>
  );
}
