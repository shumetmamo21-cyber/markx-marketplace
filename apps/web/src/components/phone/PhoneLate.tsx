"use client";

import { type ComponentProps, useEffect, useState } from "react";

import type { PhoneWords } from "@/lib/phone/words";

type Piece = typeof import("./OnThisPhone").OnThisPhone;

/** News on this very phone, and its home screen (D-203). It comes by itself once the page stands, with
 * its words: the page has room for neither, and nobody waits for it. Never inside Telegram, whose
 * chat brings the news. */
export function PhoneLate(props: Omit<ComponentProps<Piece>, "t">) {
  const { lang } = props;
  const [here, set] = useState<{ Piece: Piece; t: PhoneWords }>();
  useEffect(() => {
    if ("TelegramWebviewProxy" in window) return;
    let there = true;
    void Promise.all([import("./OnThisPhone"), fetch(`/phone-words/${lang}.json`).then((answer) => (answer.ok ? (answer.json() as Promise<PhoneWords>) : Promise.reject(new Error())))]).then(
      ([{ OnThisPhone: Piece }, t]) => (there ? set({ Piece, t }) : null),
      () => undefined,
    );
    return () => {
      there = false;
    };
  }, [lang]);
  return here ? <here.Piece {...props} t={here.t} /> : null;
}
