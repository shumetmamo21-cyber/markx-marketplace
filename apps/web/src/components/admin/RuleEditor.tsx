"use client";

import { useRouter } from "next/navigation";
import { useEffect, useRef, useState } from "react";
import { flushSync } from "react-dom";

import { browserApi, errorCode } from "@/lib/api/browser";
import { formatDate } from "@/lib/format";
import { apiErrorText, fill, type Locale } from "@/lib/i18n";
import { dropUnsaved, keepUnsaved, unsavedOf } from "@/lib/rule-draft";
import { gapsIn, type RuleKind, withSign } from "@/lib/rule-text";
import type { EditorTexts } from "@/lib/rule-words";
import { AREA, BUTTON, BUTTON_QUIET, CARD, CHIP, CHIP_CHOSEN, FIELD, HEADING, LINK } from "@/lib/ui";

import { Note } from "../Note";
import { ProblemNotice } from "../Resilience";
import { RuleText } from "../RuleText";

type Problem = { code: string; text: string } | null;

/** Writing one of MarkX's rules on a phone (D-153): one language at a time, its preview
 * below, then "Save"; and "Publish", which takes only what was saved, and asks once more. What
 * is not saved yet stays on the phone (`lib/rule-draft.ts`). */
export function RuleEditor({ kind, lang, text, today, furthest, newest, t }: { kind: RuleKind; lang: Locale; text: { en: string; am: string; revision: number }; today: string; furthest: string; newest: number; t: EditorTexts }) {
  const router = useRouter();
  const r = t.rules;
  const [shown, setShown] = useState<Locale>(lang);
  const [body, setBody] = useState<Record<Locale, string>>({ en: text.en, am: text.am });
  /** What MarkX has: the text of this page, and after "Save" what was sent. */
  const [saved, setSaved] = useState(text);
  /** Words that came back from this phone; "over": another text was saved since. */
  const [back, setBack] = useState<"here" | "over" | null>(null);
  /** The saved text that was written upon, so that the warning comes again after leaving. */
  const upon = useRef(text.revision);
  const [done, setDone] = useState(false);
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState<Problem>(null);
  const [day, setDay] = useState(today);
  const [asking, setAsking] = useState(false);
  const area = useRef<HTMLTextAreaElement>(null);
  const ask = useRef<HTMLParagraphElement>(null);
  const told = useRef<HTMLParagraphElement>(null);
  const out = useRef<HTMLParagraphElement>(null);
  const changed = body.en !== saved.en || body.am !== saved.am;
  const gaps = { en: gapsIn(body.en), am: gapsIn(body.am) };

  // What was written here before and never saved.
  useEffect(() => {
    const kept = unsavedOf(kind, text);
    if (!kept) return dropUnsaved(kind);
    // eslint-disable-next-line react-hooks/set-state-in-effect -- what the phone kept is known only here, after the server's page
    setBody({ en: kept.en, am: kept.am });
    setBack(kept.revision === text.revision ? "here" : "over");
    upon.current = kept.revision;
    // Only when the page opens: later the text on the screen is the newest.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);
  // The browser asks before the whole page goes; the links inside MarkX do not, and need not.
  useEffect(() => {
    if (!changed) return;
    const stay = (event: BeforeUnloadEvent) => event.preventDefault();
    window.addEventListener("beforeunload", stay);
    return () => window.removeEventListener("beforeunload", stay);
  }, [changed]);
  useEffect(() => {
    if (asking) ask.current?.focus();
  }, [asking]);
  useEffect(() => {
    if (done) out.current?.focus();
  }, [done]);

  /** What stands in the box is kept at once, and a question about another text is over. */
  function wrote(next: Record<Locale, string>) {
    setBody(next);
    setAsking(false);
    setDone(false);
    if (next.en === saved.en && next.am === saved.am) dropUnsaved(kind);
    else keepUnsaved(kind, { ...next, revision: upon.current });
  }

  function put(sign: "# " | "- ") {
    const field = area.current;
    if (!field) return;
    const made = withSign(field.value, field.selectionStart, field.selectionEnd, sign);
    // At once, so that what is typed next stands behind the sign.
    flushSync(() => wrote({ ...body, [shown]: made.body }));
    field.focus();
    field.setSelectionRange(made.to, made.to);
  }

  async function send<T>(call: () => Promise<{ data?: T; error?: unknown }>): Promise<T | null> {
    setBusy(true);
    setProblem(null);
    setDone(false);
    const { data, error } = await call();
    setBusy(false);
    if (data) return data;
    setProblem({ code: errorCode(error), text: apiErrorText(t, errorCode(error)) });
    return null;
  }

  async function save() {
    const sent = { en: body.en, am: body.am };
    const data = await send(() => browserApi.PUT("/api/v1/admin/rules/{kind}", { params: { path: { kind } }, body: { body_en: sent.en, body_am: sent.am, revision: saved.revision } }));
    if (!data) return;
    setSaved({ ...sent, revision: data.revision });
    setBack(null);
    upon.current = data.revision;
    // What was typed while it was on its way is not saved yet, and stays.
    const typed = unsavedOf(kind, sent);
    if (typed) keepUnsaved(kind, { ...typed, revision: data.revision });
    else dropUnsaved(kind);
    if (document.activeElement !== area.current) told.current?.focus();
    router.refresh();
  }

  async function publish() {
    const data = await send(() => browserApi.POST("/api/v1/admin/rules/{kind}/publish", { params: { path: { kind } }, body: { revision: saved.revision, holds_from: day } }));
    if (!data) return;
    setAsking(false);
    setDone(true);
    router.refresh();
  }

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
            onChange={(event) => wrote({ ...body, [shown]: event.target.value })}
            className={AREA}
          />
        </label>
        {back && changed ? (
          <Note tone="ask" className="space-y-1">
            <p className="font-semibold">{back === "over" ? r.restoredOver : r.restored}</p>
            <button type="button" disabled={busy} onClick={() => { wrote({ en: saved.en, am: saved.am }); setBack(null); upon.current = saved.revision; }} className={LINK}>{r.dropMine}</button>
          </Note>
        ) : null}
        <p ref={told} tabIndex={-1} aria-live="polite" className="text-sm font-semibold">{changed ? r.notSaved : saved.revision ? r.allSaved : r.firstDraft}</p>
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
          {kind === "buyers" || kind === "privacy" ? <p className="text-sm text-slate">{r.toldLead}</p> : null}
          {gaps.en + gaps.am > 0 ? <p className="font-semibold">{fill(r.publishGaps, { am: gaps.am, en: gaps.en })}</p> : null}
          {changed ? <p className="font-semibold">{r.publishSaveFirst}</p> : null}
          <label className="block space-y-1">
            <span className="block text-sm font-semibold">{r.holdsFrom}</span>
            <input type="date" name="holds_from" required min={today} max={furthest} value={day} onChange={(event) => { setDay(event.target.value); setAsking(false); }} className={FIELD} />
          </label>
          {asking ? (
            <div className="space-y-3 rounded-card border border-highland p-3">
              <p ref={ask} tabIndex={-1} className="font-semibold">{fill(r.publishSure, { version: newest + 1, date: formatDate(day, lang) })}</p>
              <div className="flex flex-wrap gap-2">
                <button type="button" disabled={busy || changed} onClick={() => void publish()} className={BUTTON}>{r.publishYes}</button>
                <button type="button" disabled={busy} onClick={() => setAsking(false)} className={BUTTON_QUIET}>{r.publishNo}</button>
              </div>
              {problem ? <ProblemNotice code={problem.code} text={problem.text} busy={busy} /> : null}
            </div>
          ) : (
            <button type="button" disabled={busy || changed || !saved.revision || gaps.en + gaps.am > 0 || !day} onClick={() => { setProblem(null); setAsking(true); }} className={BUTTON}>{r.publish}</button>
          )}
          {done ? <p ref={out} tabIndex={-1} className="font-semibold">{r.published}</p> : null}
        </section>
      </div>
    </div>
  );
}
