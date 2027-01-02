"use client";

import { useRouter } from "next/navigation";
import { useRef, useState } from "react";

import { browserApi, errorCode } from "@/lib/api/browser";
import { recountCart } from "@/lib/cart-count";
import { apiErrorText } from "@/lib/i18n";
import { tellNextPage } from "@/lib/next-page";
import type { HideTexts } from "@/lib/report";
import { BUTTON_QUIET, CARD } from "@/lib/ui";

import { ProblemNotice } from "./Resilience";

const PRESS = "flex min-h-12 w-fit cursor-pointer items-center text-left text-slate underline";

/** "Hide this shop" (D-216): it says what happens, and asks once. Then the list opens that brings it back. */
export function HideShop({ slug, name, list, t }: { slug: string; name: string; /** The page "What you have hidden". */ list: string; t: HideTexts }) {
  const router = useRouter();
  const [busy, setBusy] = useState(false);
  const [failed, setFailed] = useState("");
  const hide = async () => {
    setBusy(true);
    setFailed("");
    const { data, error } = await browserApi.POST("/api/v1/hidden/shops", { body: { store_slug: slug } });
    if (!data) {
      setFailed(errorCode(error));
      return setBusy(false);
    }
    if (data.out_of_the_cart) void recountCart();
    tellNextPage("shop-hidden", name);
    router.push(list);
    router.refresh();
  };
  return (
    <details className="text-sm" data-hide-shop="">
      <summary className={PRESS}>{t.hidden.shop}</summary>
      <div className={`${CARD} mt-2 max-w-md space-y-3 p-3`}>
        <p>{t.hidden.shopLead}</p>
        <button type="button" disabled={busy} onClick={() => void hide()} className={BUTTON_QUIET}>{t.hidden.shopYes}</button>
        {failed ? <ProblemNotice code={failed} text={apiErrorText(t, failed)} retry={() => void hide()} busy={busy} /> : null}
      </div>
    </details>
  );
}

/** "Show me nothing more from this person" (D-216), at a review or a question. What stands there goes at once,
 * and nobody learns who wrote it. */
export function HidePerson({ of, list, t }: { of: { review_id: string } | { question_id: string }; list: string; t: HideTexts }) {
  const place = useRef<HTMLDivElement>(null);
  const [busy, setBusy] = useState(false);
  const [done, setDone] = useState(false);
  const [failed, setFailed] = useState("");
  const hide = async () => {
    setBusy(true);
    setFailed("");
    const { error } = await browserApi.POST("/api/v1/hidden/people", { body: of });
    setBusy(false);
    if (error) return setFailed(errorCode(error));
    setDone(true);
    // Their words go from the page; this line stays in their place (`globals.css`).
    place.current?.closest("li")?.setAttribute("data-gone", "");
    place.current?.focus();
  };
  return (
    <div ref={place} tabIndex={-1} className="text-sm" data-hide-person="" role={done ? "status" : undefined}>
      {done ? (
        // eslint-disable-next-line @next/next/no-html-link-for-pages -- read anew: this page still holds what was hidden
        <p className="flex flex-wrap items-center gap-x-3 font-semibold text-highland">{t.hidden.personDone} <a href={list} className="inline-flex min-h-12 items-center underline">{t.hidden.toList}</a></p>
      ) : <button type="button" disabled={busy} onClick={() => void hide()} className={PRESS}>{t.hidden.person}</button>}
      {failed ? <ProblemNotice code={failed} text={apiErrorText(t, failed)} retry={() => void hide()} busy={busy} /> : null}
    </div>
  );
}
