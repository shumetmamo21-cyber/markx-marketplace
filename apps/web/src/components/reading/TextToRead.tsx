"use client";

import { useId, useRef, useState } from "react";
import { flushSync } from "react-dom";

import type { components } from "@/lib/api/schema";
import { apiErrorText, around, fill, type Locale } from "@/lib/i18n";
import { bracketsIn, type ReadingWords, seen, wrongWith } from "@/lib/reading";
import { AREA, BUTTON, BUTTON_QUIET, CARD, LINK } from "@/lib/ui";
import { type Answer, keepTyped, sendAnswer, useAnswers } from "@/lib/unsent-answers";

import { useResilienceText } from "../Resilience";

type Text = components["schemas"]["ReadingTextOut"];
const WIDE = "max-w-full wrap-anywhere";

/** One Amharic text with its English and where it is met (D-157): "Right", or a better text
 * below it. The next one comes at once; what is on its way, or did not arrive, says so where
 * it stands (`lib/unsent-answers.ts` keeps it). */
export function TextToRead({ text, lang, t, staff, done, again }: { text: Text; lang: Locale; t: ReadingWords; staff: boolean; done: () => void; again: () => void }) {
  const r = t.reading;
  const [before, after] = around(r.english, "text");
  const id = useId();
  const words = useResilienceText();
  const answers = useAnswers();
  const pending = answers.kept[text.hash];
  const onWay = Boolean(answers.onWay[text.hash]);
  const failed = answers.failed[text.hash];
  /** What MarkX has. */
  const kept: Answer | null = answers.arrived[text.hash] ?? (text.verdict ? { verdict: text.verdict, better: text.better } : null);
  const writing = pending?.typing === true;
  const better = writing ? pending.better ?? "" : "";
  const said = pending && !writing ? pending : kept;
  const area = useRef<HTMLTextAreaElement>(null);
  const open = useRef<HTMLButtonElement>(null);
  const [sent, setSent] = useState(false);
  const names = bracketsIn(text.am);
  const wrong = writing ? wrongWith(text.am, better) : null;

  function say(answer: Answer) {
    if (onWay) return;
    // The card has its new shape before the next text is looked for.
    flushSync(() => { setSent(true); void sendAnswer(staff, text.hash, answer); });
    done();
  }
  function write() {
    flushSync(() => keepTyped(text.hash, said?.better ?? text.am));
    area.current?.focus();
  }
  function giveUp() {
    flushSync(() => keepTyped(text.hash, null));
    open.current?.focus();
  }

  return (
    <li data-text={text.hash} data-said={failed === undefined && said && !writing ? said.verdict : "no"} aria-busy={onWay} className={`${CARD} space-y-2 p-[min(1rem,16px)]`}>
      <p data-amharic="" lang="am" tabIndex={-1} className="whitespace-pre-line wrap-anywhere text-lg font-semibold">{text.am}</p>
      <p className="whitespace-pre-line wrap-anywhere text-sm text-slate">{before}<span lang="en">{text.en}</span>{after}</p>
      <p className="text-sm text-slate">{fill(r.where, { place: lang === "am" ? text.where_am : text.where_en })}</p>
      {writing ? (
        <form className="space-y-2" onSubmit={(event) => { event.preventDefault(); if (!wrong) say({ verdict: "better", better: seen(better) }); }}>
          <label htmlFor={`${id}-better`} className="block text-sm font-semibold">{r.better}</label>
          <textarea ref={area} id={`${id}-better`} lang="am" rows={Math.min(8, 2 + Math.floor(better.length / 40))} maxLength={2000} value={better} onChange={(event) => keepTyped(text.hash, event.target.value)} aria-describedby={`${id}-wrong`} aria-invalid={wrong !== null && wrong.kind !== "same"} className={AREA} />
          {names.length ? <p className="text-sm">{fill(r.brackets, { names: names.join(" ") })}</p> : null}
          <p id={`${id}-wrong`} role="status" className="font-semibold text-clay">
            {wrong === null ? "" : wrong.kind === "missing" ? fill(r.bracketsMissing, { names: wrong.names.join(" ") }) : wrong.kind === "new" ? fill(r.bracketsNew, { names: wrong.names.join(" ") }) : better === text.am ? "" : r[wrong.kind]}
          </p>
          <div className="flex flex-wrap gap-2">
            <button type="submit" disabled={wrong !== null} className={`${BUTTON} ${WIDE}`}>{r.save}</button>
            <button type="button" onClick={giveUp} className={`${BUTTON_QUIET} ${WIDE}`}>{r.cancel}</button>
          </div>
        </form>
      ) : said ? (
        <div className="space-y-1">
          {failed === undefined ? <p className="font-semibold text-highland">{onWay ? r.sending : said.verdict === "right" ? r.saidRight : r.saidBetter}</p> : null}
          {said.better ? <p lang="am" data-better="" className="whitespace-pre-line wrap-anywhere rounded-card bg-mint p-3 text-lg">{said.better}</p> : null}
          {onWay ? null : <button ref={open} type="button" onClick={write} className={LINK}>{r.change}</button>}
          {said.verdict === "better" && !onWay && failed === undefined ? <button type="button" onClick={() => say({ verdict: "right", better: null })} className={`${LINK} ml-4`}>{r.right}</button> : null}
        </div>
      ) : (
        <div className="flex flex-wrap gap-2">
          <button type="button" onClick={() => say({ verdict: "right", better: null })} className={`${BUTTON} ${WIDE}`}>{r.right}</button>
          <button ref={open} type="button" onClick={write} className={`${BUTTON_QUIET} ${WIDE}`}>{r.write}</button>
        </div>
      )}
      {/* Not scrolled to: the reader is at another text by now, and may be writing there. */}
      {failed !== undefined && !writing ? (
        <div className="space-y-2">
          <p role={sent ? "alert" : undefined} className="font-semibold text-clay">{failed === "reading_text_changed" ? r.changed : <>{apiErrorText(t, failed)} {staff ? r.notArrivedStaff : r.notArrived}</>}</p>
          {failed === "reading_text_changed"
            ? <button type="button" onClick={again} className={`${BUTTON_QUIET} ${WIDE}`}>{r.openAgain}</button>
            : pending ? <button type="button" data-retry="" onClick={() => say({ verdict: pending.verdict, better: pending.better })} className={`${BUTTON_QUIET} ${WIDE}`}>{words.tryAgain}</button> : null}
        </div>
      ) : null}
    </li>
  );
}
