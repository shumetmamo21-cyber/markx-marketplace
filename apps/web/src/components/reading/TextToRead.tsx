"use client";

import { useId, useRef, useState } from "react";
import { flushSync } from "react-dom";

import { browserApi, errorCode } from "@/lib/api/browser";
import type { components } from "@/lib/api/schema";
import { apiErrorText, around, fill, type Locale } from "@/lib/i18n";
import { bracketsIn, type ReadingWords, wrongWith } from "@/lib/reading";
import { AREA, BUTTON, BUTTON_QUIET, CARD, LINK } from "@/lib/ui";

import { ProblemNotice } from "../Resilience";

type Text = components["schemas"]["ReadingTextOut"];
type Said = { verdict: "right" | "better"; better: string | null };

/** One Amharic text with its English and where it is met (D-157): "Right", or a better text
 * below it. The next one comes at once; what did not arrive says so where it stands. */
export function TextToRead({ text, lang, t, staff, done, kept, again }: { text: Text; lang: Locale; t: ReadingWords; staff: boolean; done: () => void; kept: () => void; again: () => void }) {
  const r = t.reading;
  const [before, after] = around(r.english, "text");
  const id = useId();
  const [said, setSaid] = useState<Said | null>(text.verdict ? { verdict: text.verdict, better: text.better } : null);
  const [writing, setWriting] = useState(false);
  const [better, setBetter] = useState(text.better ?? text.am);
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  const last = useRef<Said | null>(null);
  const area = useRef<HTMLTextAreaElement>(null);
  const names = bracketsIn(text.am);
  const wrong = writing ? wrongWith(text.am, better) : null;

  async function say(what: Said) {
    if (busy) return;
    last.current = what;
    flushSync(() => { setBusy(true); setProblem(null); setWriting(false); setSaid(what); });
    done();
    const body = { verdict: what.verdict, better: what.better };
    const params = { path: { text_hash: text.hash } };
    const { data, error } = staff
      ? await browserApi.PUT("/api/v1/admin/amharic/texts/{text_hash}", { params, body })
      : await browserApi.PUT("/api/v1/reading/texts/{text_hash}", { params, body });
    setBusy(false);
    if (data) {
      setSaid({ verdict: data.verdict, better: data.better ?? null });
      return kept();
    }
    setSaid(text.verdict ? { verdict: text.verdict, better: text.better } : null);
    setProblem(errorCode(error));
  }

  function write() {
    flushSync(() => { setWriting(true); setProblem(null); });
    area.current?.focus();
  }

  return (
    <li data-text={text.hash} data-said={said ? said.verdict : "no"} aria-busy={busy} className={`${CARD} space-y-2 p-[min(1rem,16px)]`}>
      <p data-amharic="" lang="am" tabIndex={-1} className="whitespace-pre-line wrap-anywhere text-lg font-semibold">{text.am}</p>
      <p className="whitespace-pre-line wrap-anywhere text-sm text-slate">{before}<span lang="en">{text.en}</span>{after}</p>
      <p className="text-sm text-slate">{fill(r.where, { place: lang === "am" ? text.where_am : text.where_en })}</p>
      {writing ? (
        <form className="space-y-2" onSubmit={(event) => { event.preventDefault(); if (!wrong) void say({ verdict: "better", better: better.trim() }); }}>
          <label htmlFor={`${id}-better`} className="block text-sm font-semibold">{r.better}</label>
          <textarea ref={area} id={`${id}-better`} lang="am" rows={Math.min(8, 2 + Math.floor(better.length / 40))} maxLength={2000} value={better} onChange={(event) => setBetter(event.target.value)} aria-describedby={`${id}-wrong`} aria-invalid={wrong !== null && wrong.kind !== "same"} className={AREA} />
          {names.length ? <p className="text-sm">{fill(r.brackets, { names: names.join(" ") })}</p> : null}
          <p id={`${id}-wrong`} role="status" className="font-semibold text-clay">
            {wrong === null ? "" : wrong.kind === "missing" ? fill(r.bracketsMissing, { names: wrong.names.join(" ") }) : wrong.kind === "new" ? fill(r.bracketsNew, { names: wrong.names.join(" ") }) : better === text.am ? "" : r[wrong.kind]}
          </p>
          <div className="flex flex-wrap gap-2">
            <button type="submit" disabled={wrong !== null} className={`${BUTTON} max-w-full wrap-anywhere`}>{r.save}</button>
            <button type="button" onClick={() => { setWriting(false); setBetter(said?.better ?? text.am); }} className={`${BUTTON_QUIET} max-w-full wrap-anywhere`}>{r.cancel}</button>
          </div>
        </form>
      ) : said ? (
        <div className="space-y-1">
          <p className="font-semibold text-highland">{said.verdict === "right" ? r.saidRight : r.saidBetter}</p>
          {said.better ? <p lang="am" data-better="" className="whitespace-pre-line wrap-anywhere rounded-card bg-mint p-3 text-lg">{said.better}</p> : null}
          <button type="button" disabled={busy} onClick={write} className={LINK}>{r.change}</button>
          {said.verdict === "better" ? <button type="button" disabled={busy} onClick={() => void say({ verdict: "right", better: null })} className={`${LINK} ml-4`}>{r.right}</button> : null}
        </div>
      ) : (
        <div className="flex flex-wrap gap-2">
          <button type="button" disabled={busy} onClick={() => void say({ verdict: "right", better: null })} className={`${BUTTON} max-w-full wrap-anywhere`}>{r.right}</button>
          <button type="button" disabled={busy} onClick={write} className={`${BUTTON_QUIET} max-w-full wrap-anywhere`}>{r.write}</button>
        </div>
      )}
      {problem ? (
        <div className="space-y-2">
          <ProblemNotice code={problem} text={apiErrorText(t, problem)} busy={busy} retry={() => { if (last.current) void say(last.current); }} />
          {problem === "reading_text_changed" ? <button type="button" onClick={again} className={`${BUTTON_QUIET} max-w-full wrap-anywhere`}>{r.openAgain}</button> : null}
        </div>
      ) : null}
    </li>
  );
}
