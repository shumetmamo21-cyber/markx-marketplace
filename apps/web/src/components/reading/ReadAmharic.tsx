"use client";

import { useEffect, useRef, useState } from "react";

import { browserApi, errorCode } from "@/lib/api/browser";
import type { components } from "@/lib/api/schema";
import { formatDay } from "@/lib/format";
import { apiErrorText, fill, type Locale } from "@/lib/i18n";
import { readerToken, type ReadingWords } from "@/lib/reading";
import { BUTTON, BUTTON_QUIET, CARD, HEADING, LINK } from "@/lib/ui";
import { beginAnswers, leftBehind, sendAll, useAnswers } from "@/lib/unsent-answers";

import { Note } from "../Note";
import { PageLink } from "../PageLink";
import { ProblemNotice } from "../Resilience";
import { TextToRead } from "./TextToRead";

type Overview = components["schemas"]["ReadingOut"];
type Chapter = components["schemas"]["ReadingChapterTextsOut"];

// Reading all the Amharic (D-157), the same with a link and in the staff area: the chapters
// with how much of each is read, or one chapter. The link's cookie goes to its own routes
// only, so these pages ask from the browser and never through MarkX's web server.

const byLink = {
  overview: () => browserApi.GET("/api/v1/reading", {}),
  chapter: (number: number) => browserApi.GET("/api/v1/reading/chapters/{number}", { params: { path: { number } } }),
};
const asStaff = {
  overview: () => browserApi.GET("/api/v1/admin/amharic", {}),
  chapter: (number: number) => browserApi.GET("/api/v1/admin/amharic/chapters/{number}", { params: { path: { number } } }),
};

export function ReadAmharic({ lang, t, staff, home, chapter, waits }: { lang: Locale; t: ReadingWords; staff: boolean; home: string; chapter: number | null; waits: string }) {
  const [overview, setOverview] = useState<Overview | null>(null);
  const [open, setOpen] = useState<Chapter | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  const [asks, setAsks] = useState(0);

  // Another link opened in the same tab changes only what stands after the "#".
  useEffect(() => {
    if (staff) return;
    const opened = () => { if (readerToken(window.location.hash)) { setProblem(null); setOverview(null); setAsks((n) => n + 1); } };
    window.addEventListener("hashchange", opened);
    return () => window.removeEventListener("hashchange", opened);
  }, [staff]);
  useEffect(() => {
    beginAnswers(staff);
    let wanted = true;
    void (async () => {
      const token = staff ? null : readerToken(window.location.hash);
      if (token) {
        const { error } = await browserApi.POST("/api/v1/reading/open", { body: { token } });
        if (!wanted) return;
        if (error && errorCode(error) !== "reading_link_ended") return setProblem(errorCode(error));
        // Not in a picture of the screen, nor in an address that is passed on.
        window.history.replaceState(window.history.state, "", `${window.location.pathname}${window.location.search}`);
        if (error) return setProblem(errorCode(error));
      }
      const from = staff ? asStaff : byLink;
      const [all, one] = await Promise.all([from.overview(), chapter === null ? null : from.chapter(chapter)]);
      if (!wanted) return;
      const error = all.error ?? one?.error;
      if (error) return setProblem(errorCode(error));
      setProblem(null);
      setOverview(all.data ?? null);
      setOpen(one?.data ?? null);
    })();
    return () => {
      wanted = false;
    };
  }, [staff, chapter, asks]);

  if (problem === "reading_link_ended") return <p data-link-ended="" role="alert" className="text-lg font-semibold">{t.reading.linkEnded}</p>;
  if (problem) return <div className="space-y-3"><ProblemNotice code={problem} text={apiErrorText(t, problem)} always retry={() => setAsks((n) => n + 1)} /></div>;
  if (!overview || (chapter !== null && open?.number !== chapter)) return <p role="status">{waits}</p>;
  return (
    <>
      <LeftBehind shown={open?.items.map((one) => one.hash) ?? []} t={t} staff={staff} sent={() => { if (chapter === null) setAsks((n) => n + 1); }} />
      {open && chapter !== null
        ? <OneChapter key={`${open.number}-${asks}`} chapter={open} overview={overview} lang={lang} t={t} staff={staff} home={home} again={() => { setOpen(null); setAsks((n) => n + 1); }} />
        : <Chapters overview={overview} lang={lang} t={t} staff={staff} home={home} />}
    </>
  );
}

/** Answers from another chapter that did not arrive: nothing that was said is lost. */
function LeftBehind({ shown, t, staff, sent }: { shown: string[]; t: ReadingWords; staff: boolean; sent: () => void }) {
  const [busy, setBusy] = useState(false);
  const left = leftBehind(useAnswers(), shown);
  if (!left.length && !busy) return null;
  return (
    <Note tone="problem" className="max-w-3xl space-y-3" data-left-behind="">
      <p role="alert" className="font-semibold">{busy ? t.reading.sending : fill(t.reading.unsent, { count: left.length })}</p>
      <button type="button" disabled={busy} onClick={async () => { setBusy(true); await sendAll(staff, left); setBusy(false); sent(); }} className={BUTTON_QUIET}>{t.reading.sendAgain}</button>
    </Note>
  );
}

function Progress({ read, texts, t }: { read: number; texts: number; t: ReadingWords }) {
  const r = t.reading;
  return (
    <div className="space-y-1" data-progress={`${read}/${texts}`}>
      <p className="font-semibold">{fill(r.progress, { read, total: texts })}</p>
      <progress aria-label={r.progressLabel} value={read} max={texts} className="h-3 w-full appearance-none overflow-hidden rounded-full border border-line bg-mint [&::-moz-progress-bar]:bg-highland [&::-webkit-progress-bar]:bg-mint [&::-webkit-progress-value]:bg-highland" />
    </div>
  );
}

function Chapters({ overview, lang, t, staff, home }: { overview: Overview; lang: Locale; t: ReadingWords; staff: boolean; home: string }) {
  const r = t.reading;
  const next = overview.chapters.find((one) => one.read < one.texts);
  const parts = [...new Set(overview.chapters.map((one) => one.part))];
  return (
    <div className="space-y-6">
      <div className="max-w-3xl space-y-2">
        <p>{r.lead}</p>
        <p className="text-slate">{r.leadStop}</p>
        <p className="text-slate">{r.leadChanges}</p>
        {staff ? <p className="text-slate">{r.staffToo}</p> : null}
        {overview.name && overview.expires_at ? <p className="text-sm text-slate">{fill(r.linkFor, { name: overview.name, date: formatDay(overview.expires_at, lang) })}</p> : null}
      </div>
      <section className={`${CARD} max-w-3xl space-y-3 p-4`}>
        <Progress read={overview.read} texts={overview.texts} t={t} />
        {next ? (
          <PageLink href={`${home}?chapter=${next.number}`} className={BUTTON} data-go-on="">{overview.read ? r.goOn : r.begin}</PageLink>
        ) : <p className="font-semibold">{r.allRead}</p>}
      </section>
      <section aria-labelledby="chapters" className="space-y-4">
        <h2 id="chapters" className={HEADING}>{r.chapters}</h2>
        {parts.map((part) => (
          <div key={part} className="space-y-2">
            <h3 id={`part-${part}`} className="font-bold">{r[`part${part as 1 | 2 | 3 | 4 | 5 | 6}`]}</h3>
            <ul aria-labelledby={`part-${part}`} className="grid gap-2 sm:grid-cols-2 lg:grid-cols-3">
              {overview.chapters.filter((one) => one.part === part).map((one) => (
                <li key={one.number}>
                  <PageLink href={`${home}?chapter=${one.number}`} className={`${CARD} flex min-h-12 flex-col px-4 py-3 hover:border-highland`}>
                    <span className="font-semibold">{fill(r.chapter, { number: one.number })}</span>
                    <span className="text-sm text-slate">{fill(r.minutes, { minutes: one.minutes })} · {one.read === one.texts ? r.chapterRead : fill(r.progress, { read: one.read, total: one.texts })}</span>
                  </PageLink>
                </li>
              ))}
            </ul>
          </div>
        ))}
      </section>
    </div>
  );
}

function OneChapter({ chapter, overview, lang, t, staff, home, again }: { chapter: Chapter; overview: Overview; lang: Locale; t: ReadingWords; staff: boolean; home: string; again: () => void }) {
  const r = t.reading;
  const { arrived } = useAnswers();
  const list = useRef<HTMLOListElement>(null);
  const read = chapter.items.filter((one) => one.verdict || arrived[one.hash]).length;
  const over = overview.chapters.find((one) => one.number > chapter.number && one.read < one.texts) ?? overview.chapters.find((one) => one.number !== chapter.number && one.read < one.texts);

  /** To the first text after `after` that nobody has read. */
  function on(after: number) {
    const items = [...(list.current?.querySelectorAll<HTMLElement>("[data-text]") ?? [])];
    const next = items.slice(after).find((one) => one.dataset.said === "no");
    const words = next?.querySelector<HTMLElement>("[data-amharic]") ?? (after ? document.getElementById("chapter-end") : null);
    if (!words) return;
    words.focus({ preventScroll: true });
    (next ?? words).scrollIntoView({ block: next ? "start" : "center" });
  }
  // The same place as the last time; a chapter that nobody has begun begins at its top.
  useEffect(() => {
    if (read && read < chapter.items.length) on(0);
    // Only when the chapter opens.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  return (
    <div className="max-w-3xl space-y-4">
      <PageLink href={home} className={LINK}>{r.toChapters}</PageLink>
      <h2 className={HEADING}>{fill(r.chapter, { number: chapter.number })}: {r[`part${chapter.part as 1 | 2 | 3 | 4 | 5 | 6}`]}</h2>
      {/* In the staff area the bar of the page stands there already. */}
      <div className={staff ? "" : "sticky top-0 z-10 border-b border-line bg-white py-2"}><Progress read={read} texts={chapter.items.length} t={t} /></div>
      <ol ref={list} className="space-y-4">
        {chapter.items.map((one, number) => (
          <TextToRead
            key={one.hash}
            text={one}
            lang={lang}
            t={t}
            staff={staff}
            done={() => on(number + 1)}
            again={again}
          />
        ))}
      </ol>
      <Note tone="good" className="space-y-3">
        <p id="chapter-end" tabIndex={-1} className="font-semibold">{read < chapter.items.length ? fill(r.progress, { read, total: chapter.items.length }) : over ? r.chapterDone : r.allRead}</p>
        <div className="flex flex-wrap gap-2">
          {over ? <PageLink href={`${home}?chapter=${over.number}`} className={read < chapter.items.length ? BUTTON_QUIET : BUTTON}>{r.nextChapter}</PageLink> : null}
          <PageLink href={home} className={`${BUTTON_QUIET} max-w-full wrap-anywhere`}>{r.toChapters}</PageLink>
        </div>
      </Note>
    </div>
  );
}
