"use client";

import { useEffect, useRef, useState } from "react";

import { browserApi } from "@/lib/api/browser";
import { fill, type Messages } from "@/lib/i18n";
import { FIELD, LINK } from "@/lib/ui";

import { StaffForm } from "./StaffForm";

// What staff do about a product people ask for (D-140): answer everybody who asked
// for the same, open the number of one, say that they called, show it to shops.

type T = Pick<Messages, "admin" | "apiErrors">;
const text = (form: FormData, name: string) => String(form.get(name) ?? "").trim();

/** `seenUntil`: the newest request on the page. Whoever asked after that waits for an
 * answer of their own. `later`: after "not yet" one answer is left (D-145). */
export function AnswerAsked({ requestId, seenUntil, later = false, t }: { requestId: string; seenUntil: string; later?: boolean; t: T }) {
  const a = t.admin;
  const [kind, setKind] = useState<"added" | "not_yet" | null>(later ? "added" : null);
  return (
    <StaffForm
      t={t}
      label={later ? a.askedHave : a.askedSend}
      onSubmit={(form) =>
        browserApi.POST("/api/v1/admin/product-requests/answer", {
          body: { request_id: requestId, seen_until: seenUntil, answer: later || form.get("answer") === "added" ? "added" : "not_yet", product: text(form, "product") || null, note: text(form, "note") || null },
        })
      }
    >
      {later ? null : <fieldset>
        <legend className="font-bold">{a.askedAnswerTitle}</legend>
        <label className="flex min-h-12 items-center gap-3"><input type="radio" name="answer" value="added" required onChange={() => setKind("added")} className="h-5 w-5" />{a.askedHave}</label>
        <label className="flex min-h-12 items-center gap-3"><input type="radio" name="answer" value="not_yet" required onChange={() => setKind("not_yet")} className="h-5 w-5" />{a.askedNotYet}</label>
      </fieldset>}
      {kind === "added" ? <label className="block space-y-1"><span className="text-sm font-semibold">{a.askedProduct}</span><input name="product" required maxLength={300} inputMode="url" className={FIELD} /></label> : null}
      <label className="block space-y-1"><span className="text-sm font-semibold">{a.askedNote}</span><input name="note" maxLength={300} className={FIELD} /></label>
    </StaffForm>
  );
}

/** A number is opened one by one; the API writes down who did. `of`: the words of the
 * request, which tell one such button from the next for whoever hears them. */
/** `answer`: what this page says they are to hear. */
export function AskedNumber({ requestId, toCall, answer, of, t }: { requestId: string; toCall: boolean; answer: "added" | "not_yet" | "called" | null; of: string; t: T }) {
  const a = t.admin;
  const [opened, setOpened] = useState<{ phone: string | null; query: string; note: string | null } | null>(null);
  const shown = useRef<HTMLDivElement>(null);
  const path = { params: { path: { request_id: requestId } } };
  useEffect(() => {
    if (opened) shown.current?.focus();
  }, [opened]);
  if (!opened) {
    return (
      <div role="group" aria-label={of}>
        <StaffForm
          t={t}
          label={a.askedShowNumber}
          onSubmit={async () => {
            const answer = await browserApi.POST("/api/v1/admin/product-requests/{request_id}/open", path);
            if (answer.data) setOpened(answer.data);
            return answer;
          }}
        >
          {null}
        </StaffForm>
      </div>
    );
  }
  return (
    <div ref={shown} tabIndex={-1} role="group" aria-label={of} className="space-y-1">
      {opened.phone ? <a href={`tel:${opened.phone}`} className={LINK}>{opened.phone}</a> : null}
      <p className="whitespace-pre-line wrap-anywhere">{fill(a.askedOpened, { words: [opened.query, opened.note].filter(Boolean).join(" · ") })}</p>
      {toCall ? <StaffForm t={t} label={a.askedCalled} onSubmit={() => browserApi.POST("/api/v1/admin/product-requests/{request_id}/called", { ...path, body: { answer } })}>{null}</StaffForm> : null}
    </div>
  );
}

export function ReleaseWish({ requestId, words, t }: { requestId: string; words: string; t: T }) {
  const a = t.admin;
  return (
    <StaffForm t={t} label={a.askedRelease} onSubmit={(form) => browserApi.POST("/api/v1/admin/product-requests/{request_id}/release", { params: { path: { request_id: requestId } }, body: { words: text(form, "words") } })}>
      <label className="block space-y-1"><span className="text-sm font-semibold">{a.askedReleaseWords}</span><input name="words" required minLength={2} maxLength={80} defaultValue={words.replaceAll("…", "").trim().slice(0, 80)} className={FIELD} /></label>
    </StaffForm>
  );
}

export function WithdrawWish({ wish, t }: { wish: { id: string; words: string; asked: number }; t: T }) {
  const a = t.admin;
  const words = fill(a.askedReleasedOne, { words: wish.words, count: wish.asked });
  return (
    <div role="group" aria-label={words} className="flex flex-wrap items-center justify-between gap-x-4 gap-y-2">
      <p className="min-w-0 wrap-anywhere">{words}</p>
      <StaffForm t={t} label={a.askedWithdraw} onSubmit={() => browserApi.POST("/api/v1/admin/product-requests/wishes/{wish_id}/withdraw", { params: { path: { wish_id: wish.id } } })}>{null}</StaffForm>
    </div>
  );
}
