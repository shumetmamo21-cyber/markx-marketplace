"use client";

import { useId, useState } from "react";

import { useActing } from "@/lib/acting";
import { browserApi, errorCode } from "@/lib/api/browser";
import { apiErrorText, type Messages } from "@/lib/i18n";
import { AREA, BUTTON, BUTTON_QUIET } from "@/lib/ui";

import { DoneLine } from "../DoneLine";
import { ProblemNotice } from "../Resilience";

/** The shop's answer to a question (D-172), which it may correct. */
export function AnswerForm({ sellerId, questionId, current, t }: { sellerId: string; questionId: string; current: string | null; t: { questions: Pick<Messages["questions"], "answer" | "answerHint" | "answerSend" | "answerChange" | "answerSaved">; apiErrors: Messages["apiErrors"] } }) {
  const { busy, act } = useActing();
  const id = useId();
  const [words, setWords] = useState(current ?? "");
  const [message, setMessage] = useState<{ code: string } | "saved" | null>(null);
  const q = t.questions;
  const changed = words.trim() !== (current ?? "");
  return (
    <form
      method="post"
      className="space-y-2"
      onSubmit={(event) => {
        event.preventDefault();
        // Spaces alone are no answer: said at the field, as an empty one is.
        if (!words.trim()) {
          const form = event.currentTarget;
          setWords("");
          return void setTimeout(() => form.reportValidity());
        }
        void act(async () => {
          setMessage(null);
          const { error } = await browserApi.POST("/api/v1/seller/{seller_id}/questions/{question_id}/answer", {
            params: { path: { seller_id: sellerId, question_id: questionId } },
            body: { answer: words.trim() },
          });
          setMessage(error ? { code: errorCode(error) } : "saved");
          return !error;
        });
      }}
    >
      <label htmlFor={`${id}-answer`} className="block text-sm font-semibold">{q.answer}</label>
      <textarea id={`${id}-answer`} name="answer" required maxLength={600} rows={3} value={words} aria-describedby={`${id}-hint`} onChange={(event) => setWords(event.target.value)} className={AREA} />
      <p id={`${id}-hint`} className="text-sm text-slate">{q.answerHint}</p>
      <button type="submit" disabled={busy || (!changed && Boolean(current))} className={changed ? BUTTON : BUTTON_QUIET}>{current ? q.answerChange : q.answerSend}</button>
      {message === "saved" ? <DoneLine words={q.answerSaved} /> : null}
      {message && message !== "saved" ? <ProblemNotice code={message.code} text={apiErrorText(t, message.code)} retry="submit" busy={busy} /> : null}
    </form>
  );
}
