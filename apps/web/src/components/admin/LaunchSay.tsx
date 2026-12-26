"use client";

import { type FormEvent, useState } from "react";

import { useActing } from "@/lib/acting";
import { browserApi, errorCode } from "@/lib/api/browser";
import type { components } from "@/lib/api/schema";
import { formatDay } from "@/lib/format";
import { apiErrorText, type ErrorTexts, fill, type Locale, type Messages } from "@/lib/i18n";
import { BUTTON, BUTTON_QUIET, FIELD } from "@/lib/ui";

import { AskFirst } from "../AskFirst";
import { ProblemNotice } from "../Resilience";

type Said = components["schemas"]["LaunchSaidOut"];

export type SayWords = ErrorTexts & { launch: Pick<Messages["launch"], "say" | "sayIt" | "note" | "noteHint" | "said" | "takeBack" | "takeBackAsk" | "leaveIt" | "formBack"> };

/** What MarkX cannot know, said by the founder (D-162): one press opens a short note, and the
 * note stands there afterwards with the name and the day. It can be taken back. */
export function LaunchSay({ said, what, lang, t }: { said: Said; what: string; lang: Locale; t: SayWords }) {
  const w = t.launch;
  const { busy, act } = useActing();
  const [open, setOpen] = useState<"say" | "back" | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  // After "not now" the keyboard stands on the button that opened it; after an answer
  // `useActing` finds its place.
  const [moved, setMoved] = useState(false);
  const path = { params: { path: { item: said.key as never } } };
  const run = (call: () => Promise<{ error?: unknown }>) => act(async () => {
    setProblem(null);
    const { error } = await call();
    if (error) setProblem(errorCode(error));
    else setOpen(null);
    return !error;
  });
  const say = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const note = String(new FormData(event.currentTarget).get("note") ?? "").trim();
    void run(() => browserApi.PUT("/api/v1/admin/before-customers/{item}", { ...path, body: { note } }));
  };
  const back = () => run(() => browserApi.DELETE("/api/v1/admin/before-customers/{item}", { params: { ...path.params, query: { at: said.at! } } }));
  const id = `note-${said.key}`;
  if (said.at) {
    return (
      <div className="space-y-2" data-said={said.key}>
        <p className="text-sm font-semibold wrap-anywhere">{fill(w.said, { who: said.by ?? "–", date: formatDay(said.at, lang) })}</p>
        <p className="text-sm wrap-anywhere">{said.note}</p>
        {open === "back" ? <AskFirst ask={w.takeBackAsk} yes={w.takeBack} no={w.leaveIt} busy={busy} onYes={() => void back()} onNo={() => { setMoved(true); setOpen(null); }} /> : <button type="button" disabled={busy} autoFocus={moved} aria-label={`${w.takeBack}: ${what}`} onClick={() => setOpen("back")} className={BUTTON_QUIET}>{w.takeBack}</button>}
        {problem ? <ProblemNotice code={problem} text={apiErrorText(t, problem)} retry={() => void back()} busy={busy} /> : null}
      </div>
    );
  }
  return open !== "say" ? (
    <button type="button" disabled={busy} autoFocus={moved} aria-label={`${w.say}: ${what}`} onClick={() => setOpen("say")} className={BUTTON_QUIET} data-say={said.key}>{w.say}</button>
  ) : (
    <form method="post" className="space-y-2" onSubmit={say} data-say={said.key}>
      <label htmlFor={id} className="block font-semibold">{w.note}</label>
      <input id={id} name="note" required autoFocus maxLength={300} autoComplete="off" aria-describedby={`${id}-hint`} className={FIELD} />
      <p id={`${id}-hint`} className="text-sm text-slate">{w.noteHint}</p>
      {problem ? <ProblemNotice code={problem} text={apiErrorText(t, problem)} retry="submit" busy={busy} /> : null}
      <div className="flex flex-wrap gap-2">
        <button type="submit" disabled={busy} className={BUTTON}>{w.sayIt}</button>
        <button type="button" disabled={busy} onClick={() => { setProblem(null); setMoved(true); setOpen(null); }} className={BUTTON_QUIET}>{w.formBack}</button>
      </div>
    </form>
  );
}
