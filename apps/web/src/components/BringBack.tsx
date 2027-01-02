"use client";

import { useRouter } from "next/navigation";
import { useEffect, useRef, useState } from "react";

import { browserApi, errorCode } from "@/lib/api/browser";
import { apiErrorText } from "@/lib/i18n";
import { justDone, tellNextPage } from "@/lib/next-page";
import type { HideTexts } from "@/lib/report";
import { BUTTON, BUTTON_QUIET } from "@/lib/ui";

import { ProblemNotice } from "./Resilience";

/** "Show again" (D-216): one entry of the list, or a shop on its own page. */
export function BringBack({ of, about, main = false, t }: { of: { id: string } | { slug: string }; /** What it is the button of. */ about: string; /** The one thing to do on this page. */ main?: boolean; t: HideTexts }) {
  const router = useRouter();
  const [busy, setBusy] = useState(false);
  const [failed, setFailed] = useState("");
  // On the shop's own page this goes, and the shop comes: whoever goes by keyboard or by ear stands on its name.
  const came = useRef(false);
  useEffect(() => () => {
    if (!came.current) return;
    setTimeout(() => {
      const name = document.querySelector<HTMLElement>("main h1");
      name?.setAttribute("tabindex", "-1");
      name?.focus({ preventScroll: true });
    });
  }, []);
  const back = async () => {
    setBusy(true);
    setFailed("");
    const { error } = "id" in of
      ? await browserApi.DELETE("/api/v1/hidden/{hidden_id}", { params: { path: { hidden_id: of.id } } })
      : await browserApi.DELETE("/api/v1/hidden/shops/{slug}", { params: { path: { slug: of.slug } } });
    setBusy(false);
    // Brought back already, in another tab: the page says how it stands.
    if (error && errorCode(error) !== "hidden_not_found") return setFailed(errorCode(error));
    came.current = main;
    tellNextPage("brought-back");
    window.dispatchEvent(new Event("markx:brought-back"));
    router.refresh();
  };
  return (
    <>
      <button type="button" disabled={busy} aria-describedby={about} onClick={() => void back()} className={main ? BUTTON : BUTTON_QUIET}>{t.hidden.back}</button>
      {failed ? <ProblemNotice code={failed} text={apiErrorText(t, failed)} retry={() => void back()} busy={busy} className="basis-full" /> : null}
    </>
  );
}

/** What was just done, above the list: a shop was hidden on its own page, or something came back. */
export function HiddenNews({ shopDone, isBack }: { /** With {shop} in it. */ shopDone: string; isBack: string }) {
  const line = useRef<HTMLParagraphElement>(null);
  const [news, setNews] = useState<{ words: string } | null>(null);
  useEffect(() => {
    const say = (words: string) => {
      setNews({ words });
      tellNextPage(null);
    };
    const shop = justDone("shop-hidden");
    if (shop !== null) say(shopDone.replace("{shop}", shop));
    const heard = () => say(isBack);
    window.addEventListener("markx:brought-back", heard);
    return () => window.removeEventListener("markx:brought-back", heard);
  }, [shopDone, isBack]);
  // Said again, it is heard again: each is news of its own.
  useEffect(() => line.current?.focus(), [news]);
  return news ? <p ref={line} tabIndex={-1} role="status" className="font-semibold text-highland wrap-anywhere">{news.words}</p> : null;
}
