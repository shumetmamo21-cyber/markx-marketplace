"use client";

import { useRouter } from "next/navigation";
import { useEffect, useId, useRef, useState } from "react";

import { useActing } from "@/lib/acting";
import { browserApi, errorCode } from "@/lib/api/browser";
import { type AskTexts, askedBefore, forgetAsked, keepAsked } from "@/lib/asked-words";
import { apiErrorText } from "@/lib/i18n";
import { sendOnce } from "@/lib/send-once";
import { AREA, BUTTON, BUTTON_QUIET, CARD, FIELD } from "@/lib/ui";

import { DoneLine } from "./DoneLine";
import { ProblemNotice } from "./Resilience";

type Shop = { slug: string; name: string; /** When it answers, if its hours say so. */ opening?: string };

/** "Ask the shop" (D-172): one question to one shop that sells the product. Whoever is not signed
 * in signs in first and comes back to these words. */
export function AskShop({ product, shops, signedIn, signIn, t }: { product: string; shops: Shop[]; signedIn: boolean; signIn: string; t: AskTexts }) {
  const { q } = t;
  const router = useRouter();
  const { busy, act } = useActing();
  const id = useId();
  const words = useRef<HTMLTextAreaElement>(null);
  const [once] = useState(() => sendOnce());
  const [open, setOpen] = useState(false);
  const [store, setStore] = useState(shops[0]?.slug ?? "");
  const [question, setQuestion] = useState("");
  const [onlyForMe, setOnlyForMe] = useState(false);
  const [back, setBack] = useState(false);
  const [sent, setSent] = useState(false);
  const [failed, setFailed] = useState<string | null>(null);

  useEffect(() => {
    const before = askedBefore(product);
    if (!before) return;
    // Once, from the tab's own storage, which the server cannot read.
    /* eslint-disable react-hooks/set-state-in-effect */
    setOpen(true);
    setQuestion(before.question);
    setOnlyForMe(before.onlyForMe);
    if (shops.some((shop) => shop.slug === before.store)) setStore(before.store);
    setBack(signedIn);
    /* eslint-enable react-hooks/set-state-in-effect */
    // Only when the page comes.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);
  // The button has gone: whoever goes by keyboard or by ear stands in the form.
  const form = useRef<HTMLFormElement>(null);
  const [pressed, setPressed] = useState(false);
  useEffect(() => {
    if (back) words.current?.focus();
    else if (pressed) form.current?.querySelector<HTMLElement>("select, textarea")?.focus();
  }, [back, pressed]);

  const send = () => {
    if (!signedIn) {
      keepAsked(product, { store, question, onlyForMe });
      router.push(signIn);
      return;
    }
    void act(async () => {
      setFailed(null);
      const { error } = await browserApi.POST("/api/v1/catalog/products/{slug}/questions", {
        params: { path: { slug: product } },
        body: { store_slug: store, question: question.trim(), only_for_me: onlyForMe, idempotency_key: once.keyFor(`${store} ${onlyForMe} ${question.trim()}`) },
      });
      if (error) {
        const code = errorCode(error);
        if (code === "not_authenticated") {
          // Signed out in the meantime: the same way as for whoever never was in.
          keepAsked(product, { store, question, onlyForMe });
          router.push(signIn);
          return false;
        }
        setFailed(code);
        return false;
      }
      once.arrived();
      forgetAsked();
      setQuestion("");
      setBack(false);
      setSent(true);
      setPressed(false);
      setOpen(false);
      return true;
    });
  };

  const opening = shops.find((shop) => shop.slug === store)?.opening;
  if (!open) {
    return (
      <div className="space-y-2">
        {sent ? <DoneLine words={q.sent} /> : null}
        <button type="button" disabled={busy} aria-expanded={false} onClick={() => { setSent(false); setOpen(true); setPressed(true); }} className={BUTTON_QUIET}>{q.ask}</button>
      </div>
    );
  }
  return (
    <form
      ref={form}
      method="post"
      aria-label={q.ask}
      className={`${CARD} max-w-xl space-y-3 p-4`}
      onSubmit={(event) => {
        event.preventDefault();
        if (question.trim()) return send();
        // Spaces alone ask nothing: said at the field, as an empty one is (D-211).
        const form = event.currentTarget;
        setQuestion("");
        setTimeout(() => form.reportValidity());
      }}
    >
      {back ? <p role="status" className="font-semibold text-highland">{q.back}</p> : null}
      {shops.length > 1 ? (
        <label className="block space-y-1">
          <span className="font-semibold">{q.shop}</span>
          <select name="store" value={store} onChange={(event) => setStore(event.target.value)} className={FIELD}>
            {shops.map((shop) => <option key={shop.slug} value={shop.slug}>{shop.name}</option>)}
          </select>
        </label>
      ) : null}
      {opening ? <p className="text-sm text-slate">{opening}</p> : null}
      <div className="space-y-1">
        <label htmlFor={`${id}-words`} className="block font-semibold">{q.label}</label>
        <textarea ref={words} id={`${id}-words`} name="question" required maxLength={300} rows={3} value={question} aria-describedby={`${id}-hint`} onChange={(event) => setQuestion(event.target.value)} className={AREA} />
        <p id={`${id}-hint`} className="text-sm text-slate">{q.hint}</p>
      </div>
      <label className="flex min-h-12 items-start gap-3">
        <input type="checkbox" checked={onlyForMe} onChange={(event) => setOnlyForMe(event.target.checked)} className="mt-1 h-5 w-5 shrink-0" />
        <span><span className="block font-semibold">{q.onlyForMe}</span><span className="block text-sm text-slate">{q.onlyForMeHint}</span></span>
      </label>
      {signedIn ? null : <p className="text-sm">{q.signInHint}</p>}
      <button type="submit" disabled={busy} className={BUTTON}>{signedIn ? q.send : q.signIn}</button>
      {failed ? <ProblemNotice code={failed} text={apiErrorText(t, failed)} retry="submit" busy={busy} /> : null}
    </form>
  );
}
