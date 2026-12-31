"use client";

import { useRouter } from "next/navigation";
import { useCallback, useEffect, useRef, useState } from "react";

import { browserApi, errorCode } from "@/lib/api/browser";
import type { components } from "@/lib/api/schema";
import { apiErrorText, type ErrorTexts, fill, type Locale, type Messages } from "@/lib/i18n";
import { BUTTON, BUTTON_QUIET, FIELD, HEADING } from "@/lib/ui";

import { DoneLine } from "./DoneLine";
import { PhoneLate } from "./phone/PhoneLate";
import { ProblemNotice } from "./Resilience";

const GOOD = "font-semibold text-highland wrap-anywhere";
type Keep = components["schemas"]["KeepOut"];

/** The order's own link, taken apart: whoever has it may keep the order. */
export type OrderLink = { id: string; expires: number; signature: string; href: string; code: string };

/** "Keep your order" (D-167), for a buyer without an account: in a Telegram, by email, or with what
 * the phone itself shares with. The checkout loads it only once the order is placed. Where MarkX
 * does not answer, or this server has neither a bot nor a mailbox, the link stays, as before. */
export function KeepOrder({ link, copy = false, lang, t }: { link: OrderLink; copy?: boolean; lang: Locale; t: ErrorTexts & Pick<Messages, "keep"> }) {
  const k = t.keep;
  const [keep, setKeep] = useState<Keep | null>(null);
  const [typing, setTyping] = useState(false);
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState<{ code: string; text: string } | null>(null);
  const [said, setSaid] = useState<string | null>(null);
  const [shares, setShares] = useState(false);
  const [sent, setSent] = useState(false);
  const [corrected, setCorrected] = useState(false);
  const router = useRouter();
  const codes = useRef(0);
  const { id, expires, signature } = link;
  const at = { path: { order_id: id }, query: { expires, signature } };

  // Another code for the door than the page above was made with (D-174): it is read again.
  const shows = useCallback((data: Keep) => {
    setKeep(data);
    if (data.new_codes > codes.current) router.refresh();
    codes.current = data.new_codes;
  }, [router]);

  useEffect(() => {
    let here = true;
    const read = () => {
      if (document.visibilityState !== "visible") return;
      void browserApi.GET("/api/v1/track/{order_id}/keep", { params: { path: { order_id: id }, query: { expires, signature } } }).then(({ data }) => {
        if (!here || !data) return;
        shows(data);
        setShares(typeof navigator.share === "function");
      });
    };
    read();
    // Back from Telegram: the order may be kept there now. And the button there works for an hour.
    document.addEventListener("visibilitychange", read);
    return () => {
      here = false;
      document.removeEventListener("visibilitychange", read);
    };
  }, [id, expires, signature, shows]);

  if (!keep?.open) return null;
  const address = `${window.location.origin}${link.href}`;
  const goesTo = keep.email_to ? fill(keep.in_telegram || keep.telegram_by_email ? k.emailToBoth : k.emailTo, { address: keep.email_to }) : "";
  return (
    <div role="region" aria-labelledby="keep-order" className="space-y-3 border-t border-line pt-3" data-keep-order="">
      <h2 id="keep-order" className={HEADING}>{k.title}</h2>
      <p>{k.lead}</p>
      <div className="flex flex-wrap gap-3">
        {keep.telegram_link && !keep.in_telegram ? <a href={keep.telegram_link} target="_blank" rel="noopener noreferrer" className={BUTTON} aria-describedby="keep-telegram">{k.telegram}</a> : null}
        {keep.email_offered && !keep.email_to ? <button type="button" className={BUTTON} aria-expanded={typing} onClick={() => setTyping(!typing)}>{k.email}</button> : null}
        {shares ? <button type="button" className={BUTTON_QUIET} onClick={() => void navigator.share({ title: fill(k.shareText, { code: link.code }), url: address }).catch(() => {})}>{k.share}</button> : null}
        {copy ? <button type="button" className={BUTTON_QUIET} onClick={() => void navigator.clipboard?.writeText(address).then(() => setSaid(k.copied), () => {})}>{k.copy}</button> : null}
      </div>
      {keep.in_telegram ? <p role="status" className="font-semibold text-highland">{k.inTelegram}</p> : keep.telegram_link ? <p id="keep-telegram" className="text-sm text-slate">{k.telegramHow}</p> : null}
      {keep.email_to ? (
        <>
          {/* Read out right after it was sent, and not each time the page opens. */}
          {sent ? <DoneLine key={keep.email_to} words={goesTo} className={GOOD} /> : <p className={GOOD}>{goesTo}</p>}
          {keep.email_can_change ? <button type="button" className={BUTTON_QUIET} aria-expanded={typing} onClick={() => setTyping(!typing)}>{k.correct}</button> : null}
          {keep.addresses_left === 0 ? <p className="text-sm text-slate">{k.noMore}</p> : null}
        </>
      ) : null}
      {keep.telegram_by_email && keep.email_can_change ? <p>{k.telegramByEmail}</p> : null}
      <div role="status" className="space-y-3 empty:hidden">
        {corrected ? <p>{k.corrected}</p> : null}
        {keep.new_codes ? <p className="font-bold">{k.newCode}</p> : null}
      </div>
      {typing ? (
        <form
          method="post"
          className="space-y-2"
          onSubmit={async (event) => {
            event.preventDefault();
            const email = String(new FormData(event.currentTarget).get("email") ?? "");
            setBusy(true);
            setProblem(null);
            const { data, error } = await browserApi.POST("/api/v1/track/{order_id}/keep/email", { params: at, body: { email, language: lang } });
            setBusy(false);
            if (!data) {
              const code = errorCode(error);
              return setProblem({ code, text: apiErrorText(t, code) });
            }
            setTyping(false);
            setSent(true);
            // Not where the same address was typed again: then the first link goes on (D-174).
            setCorrected(keep.email_can_change && (data.email_to !== keep.email_to || data.addresses_left < keep.addresses_left));
            shows(data);
          }}
        >
          <label className="block space-y-1">
            <span className="block text-sm font-semibold">{k.address}</span>
            <input name="email" type="email" inputMode="email" autoComplete="email" required maxLength={320} aria-describedby={keep.email_can_change ? "keep-first keep-last" : undefined} className={FIELD} />
          </label>
          {keep.email_can_change ? <p id="keep-first" className="text-sm">{k.first}</p> : null}
          {/* Three addresses in all for one order, corrected ones included (D-190). */}
          {keep.addresses_left === 1 ? <p id="keep-last" className="text-sm font-bold">{k.last}</p> : null}
          {problem ? <ProblemNotice code={problem.code} text={problem.text} retry="submit" busy={busy} /> : null}
          <button type="submit" disabled={busy} className={BUTTON}>{busy ? k.sending : k.send}</button>
        </form>
      ) : null}
      {said ? <p role="status" className="text-sm font-semibold text-highland">{said}</p> : null}
      {keep.phone_key ? <PhoneLate who="guest" guest={{ id, expires, signature, key: keep.phone_key, on: keep.on_a_phone, now: shows }} home lang={lang} /> : null}
      <p className="text-sm text-slate">{k.yours}</p>
    </div>
  );
}
