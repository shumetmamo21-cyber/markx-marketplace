"use client";

import { useEffect, useRef, useState } from "react";

import { browserApi } from "@/lib/api/browser";
import { BUTTON } from "@/lib/ui";

/** What the API says with the refusal (`markx/orders/limits.py`): the number of this order, and the words.
 * No number: nothing is typed yet, and whichever Telegram gives is the one (D-215). */
export type Confirm = { phone: string | null; button: string; waiting: string; asking: string; confirmed: string; another: string; failed: string };
type State = "ready" | "asking" | "waiting" | "confirmed" | "another" | "failed";

// How often the page asks whether the number has come, and for how long: as long as the link lives.
const EVERY = 3_000;
const LIVES = 30 * 60_000;

/** Very many orders came from this network address, which strangers share (D-208), or somebody new orders
 * more than without a confirmed number (D-215). The own number, confirmed in Telegram, takes the order
 * through: the cart and everything typed stay as they are.
 * Inside Telegram it is one press; elsewhere a link opens the bot, and this page waits for it. */
export function ConfirmNumber({ confirm: w, onConfirmed }: { confirm: Confirm; onConfirmed?: () => void }) {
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
    void browserApi.POST("/api/v1/checkout/number", { body: { phone: w.phone, again: round > 0 } }).then(({ data }) => {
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
      else if (data?.state === "another_number") over(w.phone === null ? "failed" : "another");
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
    setState(!phone ? "failed" : w.phone === null || phone === w.phone ? "confirmed" : "another");
  };
  const words = { ready: "", asking: w.asking, waiting: w.waiting, confirmed: w.confirmed, another: w.another, failed: w.failed }[state];
  // The button goes, or is another one: whoever goes by keyboard or by ear stands on what is said.
  const said = useRef<HTMLParagraphElement>(null);
  const began = useRef(state);
  useEffect(() => {
    if (began.current === state) return;
    began.current = state;
    if (state === "confirmed") onConfirmed?.();
    if (state === "confirmed" || state === "another") said.current?.focus({ preventScroll: true });
  }, [state, onConfirmed]);
  return (
    <div className="space-y-2" data-confirm-number={state}>
      {/* Then the page's own button, right below, sends the order again. */}
      {state === "confirmed" ? null : inside ? (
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
      ) : (
        // Its link is on the way: the place of the button is there from the start.
        <button type="button" disabled className={`${BUTTON} w-full`}>{w.button}</button>
      )}
      <p ref={said} tabIndex={-1} role="status" className={`text-sm font-semibold empty:hidden ${state === "another" || state === "failed" ? "text-clay" : "text-highland"}`}>{words}</p>
    </div>
  );
}
