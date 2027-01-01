"use client";

import { useState } from "react";

import { browserApi, errorCode } from "@/lib/api/browser";
import { apiErrorText, type ErrorTexts, type Messages } from "@/lib/i18n";
import { shareWords } from "@/lib/price-list";
import { BUTTON, BUTTON_QUIET } from "@/lib/ui";

type Words = { share: Messages["share"]["telegram"] } & ErrorTexts & Pick<Messages, "telegramApp"> & Pick<Messages["seller"], "priceListCopy" | "priceListCopied" | "priceListCopyFailed">;

/** The ways of a price list into the shop's channel (S-10, D-188): what the phone has for sharing, and
 * the clipboard. Where one is not there the other takes its place. `forTelegram`: the same list with a
 * link that opens the shop inside Telegram, once the bot is prepared for it (D-202); the usual one
 * stays for everywhere else. `chat`: on a page inside Telegram the bot sends it into the chat,
 * with a link on every product, for neither of the two works in every one of its apps. */
export function PassOnList({ text, forTelegram, noDigital, chat, t }: { text: string; forTelegram: string | null; /** What is digital stands only in the other one (D-207). */ noDigital: boolean; chat: { sellerId: string; list_lang: "am" | "en"; category: string | null } | null; t: Words }) {
  const a = t.telegramApp;
  const [said, setSaid] = useState("");
  const [problem, setProblem] = useState("");
  const [busy, setBusy] = useState(false);
  const copy = async (words: string) => {
    setProblem("");
    try {
      await navigator.clipboard.writeText(words);
      setSaid(t.priceListCopied);
    } catch {
      setSaid(t.priceListCopyFailed);
    }
  };
  const share = async () => {
    setSaid("");
    const words = forTelegram ?? text;
    if ((await shareWords(words, typeof navigator.share === "function" ? navigator.share.bind(navigator) : undefined)) === "no") await copy(words);
  };
  const send = async () => {
    if (!chat) return;
    setBusy(true);
    setSaid("");
    setProblem("");
    const { sellerId, ...body } = chat;
    const { error } = await browserApi.POST("/api/v1/seller/{seller_id}/price-list/send", { params: { path: { seller_id: sellerId } }, body });
    setBusy(false);
    if (error) setProblem(apiErrorText(t, errorCode(error)));
    else setSaid(a.listSent);
  };
  return (
    <div className="space-y-2">
      {chat ? (
        <>
          <button type="button" disabled={busy} className={BUTTON} onClick={() => void send()}>{busy ? a.fileSending : a.listChat}</button>
          <p className="text-sm text-slate">{a.listChatLead}</p>
        </>
      ) : null}
      <div className="flex flex-wrap gap-3">
        {chat ? null : <button type="button" className={BUTTON} onClick={() => void share()}>{t.share}</button>}
        {forTelegram ? <button type="button" className={BUTTON_QUIET} onClick={() => void copy(forTelegram)}>{a.copyForTelegram}</button> : null}
        <button type="button" className={BUTTON_QUIET} onClick={() => void copy(text)}>{forTelegram ? a.copyForElsewhere : t.priceListCopy}</button>
      </div>
      {forTelegram ? <p className="text-sm text-slate">{a.copyLead}{noDigital ? ` ${a.copyNoDigital}` : ""}</p> : null}
      <p role="status" className="text-sm font-semibold text-highland">{said}</p>
      {problem ? <p role="alert" className="text-sm font-semibold text-clay">{problem}</p> : null}
    </div>
  );
}
