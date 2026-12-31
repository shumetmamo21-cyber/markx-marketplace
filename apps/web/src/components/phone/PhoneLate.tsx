"use client";

import { type ComponentProps, type ReactNode, useEffect, useState } from "react";

import { HOME_KEY } from "@/lib/phone/names";
import type { PhoneWords } from "@/lib/phone/words";

type Piece = typeof import("./OnThisPhone").OnThisPhone;

const offered = () => {
  try {
    return localStorage.getItem(HOME_KEY) !== null;
  } catch {
    return true;
  }
};

/** News on this very phone, and its home screen (D-203). `children`: the question in a few words, as the
 * server wrote it (`PhoneAsk`); what comes after a press, or for a phone that said yes before, is
 * fetched then, with its words. Never inside Telegram, whose chat brings the news. Without a question:
 * all of it at once. */
export function PhoneLate({ children, ...props }: Omit<ComponentProps<Piece>, "t" | "pressed"> & { children?: ReactNode }) {
  const { lang, home } = props;
  const [asks, setAsks] = useState(false);
  const [load, setLoad] = useState<"" | "look" | "pressed">("");
  const [here, set] = useState<{ Piece: Piece; t: PhoneWords }>();
  const question = children !== undefined;
  useEffect(() => {
    if ("TelegramWebviewProxy" in window) return;
    const able = "serviceWorker" in navigator && "PushManager" in window && "Notification" in window;
    const iphone = /iPhone|iPad|Macintosh/.test(navigator.userAgent);
    const stand = () => home && window.markxHome && !offered() && setLoad((now) => now || "look");
    const first = setTimeout(() => {
      if (!question || (able ? Notification.permission === "granted" : iphone) || (home && iphone && !offered())) setLoad("look");
      else setAsks(able);
      stand();
    }, 0);
    window.addEventListener("beforeinstallprompt", stand);
    return () => {
      clearTimeout(first);
      window.removeEventListener("beforeinstallprompt", stand);
    };
  }, [question, home]);
  useEffect(() => {
    if (!load) return;
    let there = true;
    void Promise.all([import("./OnThisPhone"), fetch(`/phone-words/${lang}.json`).then((answer) => (answer.ok ? (answer.json() as Promise<PhoneWords>) : Promise.reject(new Error())))]).then(
      ([{ OnThisPhone: Piece }, t]) => (there ? set({ Piece, t }) : null),
      () => (there ? setLoad("") : null),
    );
    return () => {
      there = false;
    };
  }, [lang, load]);
  if (here) return <here.Piece {...props} pressed={load === "pressed"} t={here.t} />;
  // The browser asks at once, while the press still counts for it; the rest follows.
  const press = (event: { target: EventTarget }) => (event.target as Element).closest("button") && void Notification.requestPermission().finally(() => setLoad("pressed"));
  return asks ? <div onClick={press}>{children}</div> : null;
}
