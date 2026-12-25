"use client";

import { useRef, useState } from "react";
import { flushSync } from "react-dom";

import { browserApi, errorCode } from "@/lib/api/browser";
import type { components } from "@/lib/api/schema";
import { formatDay } from "@/lib/format";
import { apiErrorText, fill, type Locale } from "@/lib/i18n";
import { type ReadingWords, safeReaderLink } from "@/lib/reading";
import { BUTTON, BUTTON_DANGER, CARD, FIELD, HEADING } from "@/lib/ui";

import { CopyOnce } from "../CopyOnce";
import { Note } from "../Note";
import { ProblemNotice } from "../Resilience";

type ReaderLink = components["schemas"]["ReaderLinkOut"];
const DAYS = 60; // `LINK_WORKS` in markx/amharic/service.py (P-157-1)

/** Links for somebody who reads the Amharic without an account (D-157): the super
 * administrator makes one, sends it, and ends it. */
export function ReaderLinks({ links, lang, t }: { links: ReaderLink[]; lang: Locale; t: ReadingWords }) {
  const r = t.reading;
  const [shown, setShown] = useState(links);
  const [made, setMade] = useState<{ name: string; link: string } | null>(null);
  const [name, setName] = useState("");
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState<{ at: string; code: string } | null>(null);
  const [ended, setEnded] = useState<string | null>(null);
  const box = useRef<HTMLParagraphElement>(null);
  const over = useRef<HTMLParagraphElement>(null);

  async function make() {
    setBusy(true);
    setProblem(null);
    const { data, error } = await browserApi.POST("/api/v1/admin/amharic/links", { body: { name: name.trim(), language: "am" } });
    const link = safeReaderLink(data?.link, window.location.origin);
    flushSync(() => {
      setBusy(false);
      if (data && link) {
        setMade({ name: data.made.name, link });
        setShown((before) => [data.made, ...before]);
        setName("");
      } else setProblem({ at: "make", code: errorCode(error) });
    });
    box.current?.focus();
  }

  async function end(one: ReaderLink) {
    setBusy(true);
    setProblem(null);
    const { error } = await browserApi.DELETE("/api/v1/admin/amharic/links/{link_id}", { params: { path: { link_id: one.id } } });
    setBusy(false);
    if (error) return setProblem({ at: one.id, code: errorCode(error) });
    flushSync(() => {
      setMade(null);
      setEnded(one.name);
      setShown((before) => before.map((other) => (other.id === one.id ? { ...other, works: false } : other)));
    });
    over.current?.focus();
  }

  return (
    <section aria-labelledby="reader-links" className={`${CARD} max-w-3xl space-y-3 p-4`} data-reader-links="">
      <h2 id="reader-links" className={HEADING}>{r.links}</h2>
      <p className="text-sm text-slate">{fill(r.linksLead, { days: DAYS })}</p>
      <form className="space-y-3" onSubmit={(event) => { event.preventDefault(); void make(); }}>
        <label className="block space-y-1">
          <span className="block text-sm font-semibold">{r.linkName}</span>
          <input name="reader" required maxLength={80} autoComplete="off" value={name} onChange={(event) => setName(event.target.value)} className={FIELD} />
        </label>
        <button type="submit" disabled={busy || !name.trim()} className={BUTTON}>{r.linkMake}</button>
      </form>
      {problem?.at === "make" ? <ProblemNotice code={problem.code} text={apiErrorText(t, problem.code)} busy={busy} retry={() => void make()} /> : null}
      {made ? (
        <Note tone="ask" strong className="space-y-2">
          <p ref={box} tabIndex={-1} className="font-semibold">{fill(r.linkOnce, { name: made.name })}</p>
          <Note className="break-all text-sm" data-reader-link="">{made.link}</Note>
          <CopyOnce value={made.link} label={r.linkCopy} t={{ copied: r.linkCopied, copyFailed: r.copyFailed }} />
        </Note>
      ) : null}
      {ended ? <p ref={over} tabIndex={-1} className="font-semibold">{fill(r.linkEndedFor, { name: ended })}</p> : null}
      {shown.length ? (
        <ul className="divide-y divide-line">
          {shown.map((one) => (
            <li key={one.id} className="flex flex-wrap items-center justify-between gap-2 py-3" data-reader={one.works ? "works" : "over"}>
              <div className="min-w-0">
                <p className="break-words font-semibold">{one.name}</p>
                <p className="text-sm text-slate">
                  {one.works ? fill(r.linkUntil, { date: formatDay(one.expires_at, lang) }) : r.linkOver}
                  {" · "}{one.last_opened_at ? fill(r.linkUsed, { date: formatDay(one.last_opened_at, lang) }) : r.linkUnused}
                </p>
              </div>
              {one.works ? <button type="button" disabled={busy} onClick={() => void end(one)} aria-label={`${r.linkEnd}: ${one.name}`} className={BUTTON_DANGER}>{r.linkEnd}</button> : null}
              {problem?.at === one.id ? <ProblemNotice code={problem.code} text={apiErrorText(t, problem.code)} busy={busy} retry={() => void end(one)} /> : null}
            </li>
          ))}
        </ul>
      ) : null}
    </section>
  );
}
