"use client";

import { type ReactNode, useEffect, useState } from "react";

import { orderLink } from "@/lib/guest-checkout";
import { forgetKey, KEPT_MINUTES } from "@/lib/guest-order";
import { type ErrorTexts, fill, type Locale, type Messages } from "@/lib/i18n";
import { CHECK } from "@/lib/icons";
import type { GuestAtCheckout } from "@/lib/order-words";
import { BUTTON, BUTTON_QUIET } from "@/lib/ui";

import { NextHeading } from "./CheckoutParts";
import { DoneLine } from "./DoneLine";
import { Icon } from "./Icon";
import { Note } from "./Note";

type Keep = typeof import("./KeepOrder").KeepOrder;
export type PlacedWords = ErrorTexts & Pick<Messages, "checkout" | "keep"> & { guest: GuestAtCheckout };

/** `sent`: what it was placed with, where that is not what was typed last. */
export type Placed = { code: string; href: string; sent: string | null };

/** The order is placed: its code, its link, and "Keep your order" (D-167), which is loaded only now;
 * where that does not come, the link stays. It is here again when the page is loaded again, for a while, unless
 * the guest takes it away (D-128). */
export function PlacedOrder({ placed, empty, lang, t }: { placed: Placed; empty: ReactNode; lang: Locale; t: PlacedWords }) {
  const g = t.guest;
  const [Keep, setKeep] = useState<{ Order: Keep } | null>(null);
  useEffect(() => {
    void import("./KeepOrder").then((it) => setKeep({ Order: it.KeepOrder }), () => {});
  }, []);
  const [copied, setCopied] = useState(false);
  const [removed, setRemoved] = useState(false);
  if (removed) {
    return (
      <>
        <DoneLine words={g.removed} />
        {empty}
      </>
    );
  }
  const link = placed.href && typeof window !== "undefined" ? new URL(placed.href, window.location.origin).toString() : placed.href;
  return (
    <Note tone="ask" as="section" className="mx-auto max-w-2xl space-y-4" aria-labelledby="guest-placed">
      <div className="flex flex-wrap items-center gap-3">
        <span aria-hidden="true" className="grid h-12 w-12 shrink-0 place-items-center rounded-full bg-highland text-white">
          <Icon d={CHECK} className="h-7 w-7" />
        </span>
        {/* The link below is all there is: the reader is taken here. */}
        <div className="min-w-0 flex-1 basis-40 wrap-anywhere">
          <NextHeading id="guest-placed" as="h1">{fill(g.placed, { code: placed.code })}</NextHeading>
        </div>
      </div>
      {placed.sent ? (
        // Its answer was lost, and something was changed before it came back.
        <Note tone="problem" role="alert" className="space-y-1" data-as-first-sent="">
          <p className="font-semibold text-clay">{g.asFirstSent}</p>
          <p className="text-sm wrap-anywhere">{placed.sent}</p>
        </Note>
      ) : null}
      <p role="status" className="font-semibold text-highland">{g.saveLink}</p>
      <Note className="break-all text-sm" data-guest-link="">{link}</Note>
      <div className="flex flex-wrap gap-3">
        <a href={placed.href} className={BUTTON}>{g.openOrder}</a>
        <button
          type="button"
          className={BUTTON_QUIET}
          onClick={() => {
            void navigator.clipboard?.writeText(link).then(() => setCopied(true), () => setCopied(false));
          }}
        >
          {g.copyLink}
        </button>
      </div>
      {copied ? <p role="status" className="text-sm font-semibold text-highland">{g.copied}</p> : null}
      {Keep ? <Keep.Order link={orderLink(placed.href, placed.code)} lang={lang} t={t} /> : null}
      <p className="text-sm text-slate">{t.checkout.next}</p>
      <div className="space-y-2 border-t border-line pt-3">
        <p className="text-sm">{fill(g.keptHere, { minutes: KEPT_MINUTES })}</p>
        <button
          type="button"
          className={BUTTON_QUIET}
          onClick={() => {
            forgetKey();
            setRemoved(true);
          }}
        >
          {g.removeLink}
        </button>
      </div>
    </Note>
  );
}
