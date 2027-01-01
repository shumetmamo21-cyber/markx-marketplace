"use client";

import { useEffect, useRef, useState } from "react";

import { browserApi } from "@/lib/api/browser";
import { BUTTON } from "@/lib/ui";

/** What the API says with the refusal (`markx/orders/crowd.py`): the number of this order, and the words. */
export type Confirm = { phone: string; button: string; waiting: string; asking: string; confirmed: string; another: string; failed: string; place: string };
type State = "ready" | "asking" | "waiting" | "confirmed" | "another" | "failed";

// How often the page asks whether the number has come, and for how long: as long as the link lives.
const EVERY = 3_000;
const LIVES = 30 * 60_000;

/** Very many orders came from this network address, which strangers share (D-208). The own number,
 * confirmed in Telegram, takes the order through: the cart and everything typed stay as they are.
 * Inside Telegram it is one press; elsewhere a link opens the bot, and this page waits for it. */
export function ConfirmNumber({ confirm: w, place, busy }: { confirm: Confirm; place: () => void; busy: boolean }) {
  const [state, setState] = useState<State>("ready");
  const [link, setLink] = useState<string | null>(null);
  const [inside] = useState(() => typeof window !== "undefined" && !!window.markxTg?.number);
  // A link that was used, or that did not come, is asked for once more.
  const [round, setRound] = useState(0);
  const since = useRef(0);

  // The link is there before the press: a browser opens another app only straight from a press.
  useEffect(() => {
    if (inside) return;
    let here = true;
    void browserApi.POST("/api/v1/checkout/number", { body: { phone: w.phone } }).then(({ data }) => {
      if (!here) return;
      if (data) setLink(data.link);
      else setState("failed");
    });
    return () => {
      here = false;
    };
  }, [inside, w.phone, round]);

  useEffect(() => {
    if (state !== "waiting") return;
    let here = true;
    const over = (how: State) => {
      setState(how);
      setLink(null);
      setRound((n) => n + 1);
    };
    const look = async () => {
      if (document.hidden) return;
      const { data } = await browserApi.POST("/api/v1/checkout/number/standing", { body: { phone: w.phone } });
      if (!here) return;
      if (data?.state === "confirmed") setState("confirmed");
      else if (data?.state === "another_number") over("another");
      else if (data?.state === "none" || Date.now() - since.current > LIVES) over("failed");
    };
    const timer = setInterval(() => void look(), EVERY);
    // Whoever comes back from Telegram does not wait for the next turn.
    const back = () => void look();
    document.addEventListener("visibilitychange", back);
    return () => {
      here = false;
      clearInterval(timer);
      document.removeEventListener("visibilitychange", back);
    };
  }, [state, w.phone]);

  const withOnePress = async () => {
    setState("asking");
    const phone = await window.markxTg?.number?.();
    setState(!phone ? "failed" : phone === w.phone ? "confirmed" : "another");
  };
  const words = { ready: "", asking: w.asking, waiting: w.waiting, confirmed: w.confirmed, another: w.another, failed: w.failed }[state];
  return (
    <div className="space-y-2" data-confirm-number={state}>
      {state === "confirmed" ? (
        <button type="button" disabled={busy} onClick={place} className={`${BUTTON} w-full`}>{w.place}</button>
      ) : inside ? (
        <button type="button" disabled={state === "asking"} onClick={() => void withOnePress()} className={`${BUTTON} w-full`}>{w.button}</button>
      ) : link ? (
        <a
          href={link}
          target="_blank"
          rel="noopener"
          className={`${BUTTON} w-full`}
          onClick={() => {
            since.current = Date.now();
            setState("waiting");
          }}
        >
          {w.button}
        </a>
      ) : state === "failed" ? (
        <button type="button" onClick={() => { setState("ready"); setRound((n) => n + 1); }} className={`${BUTTON} w-full`}>{w.button}</button>
      ) : null}
      <p role="status" className={`text-sm font-semibold empty:hidden ${state === "another" || state === "failed" ? "text-clay" : "text-highland"}`}>{words}</p>
    </div>
  );
}
