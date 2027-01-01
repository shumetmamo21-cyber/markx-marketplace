"use client";

import { useEffect, useState } from "react";

import { browserApi, errorCode } from "@/lib/api/browser";
import { readCookie } from "@/lib/cookies";
import { apiErrorText, type ErrorTexts, fill, type Messages } from "@/lib/i18n";
import { firstName, goesOnTo, type Launch, readLaunch } from "@/lib/inside";
import { inFrame, nobodyStays, openedByTelegram, post, rememberInside } from "@/lib/telegram-bridge";
import { BUTTON, BUTTON_QUIET, CARD } from "@/lib/ui";

import { ProblemNotice } from "../Resilience";

type Shown = { is: "opening" } | { is: "ask"; to: string } | { is: "frame"; to: string } | { is: "failed"; code: string; text: string; to: string };

/** The page that Telegram opens first (D-202): it gives MarkX the signed start-up data, once, and goes
 * on to the page that was meant. Whoever has connected this Telegram account is signed in by then;
 * for anybody else nothing was made, and they look around. `ask`: the browser does not say whether another site
 * led here, as on an iPhone older than iOS 16.4. Then nobody is signed in before a press: else a link from
 * somebody else could sign a person in to an account that is not theirs (D-211). */
export function Entry({ ask, t }: { ask: boolean; t: ErrorTexts & Pick<Messages, "telegramApp"> }) {
  const a = t.telegramApp;
  const [shown, setShown] = useState<Shown>({ is: "opening" });
  const [launch, setLaunch] = useState<Launch | null>(null);
  const [busy, setBusy] = useState(false);

  const open = async (from: Launch, to: string) => {
    setBusy(true);
    const { error } = await browserApi.POST("/api/v1/telegram-app/open", { body: { init_data: from.data } });
    setBusy(false);
    if (!error) return location.replace(to);
    const code = errorCode(error);
    setShown({ is: "failed", code, text: code === "telegram_signature_invalid" ? a.notConfirmed : apiErrorText(t, code), to });
  };

  /** Without signing in, and without whoever was signed in here before: that may be somebody else. */
  const goOn = async (to: string) => {
    setBusy(true);
    const code = await nobodyStays();
    if (!code) return location.replace(to);
    setBusy(false);
    setShown({ is: "failed", code, text: apiErrorText(t, code), to });
  };

  useEffect(() => {
    const found = readLaunch(location.hash, location.search);
    const to = goesOnTo({ start: found?.start ?? new URLSearchParams(location.search).get("startapp"), to: new URLSearchParams(location.search).get("to"), chosen: readCookie("lang"), language: found?.language });
    // Nobody who looks at this page's address, or copies it, has the data.
    if (found) history.replaceState(null, "", location.pathname + location.search);
    // Telegram in a browser shows this page inside its own. There the cookies of this site do not
    // hold, and a page of another site around it could mislead somebody: it opens beside it.
    if (inFrame()) {
      post("web_app_ready");
      return void setTimeout(() => setShown({ is: "frame", to }), 0);
    }
    // Opened in an ordinary browser, as by a link that was copied: the page that was meant. What the
    // address says of a Telegram counts for nothing there: whoever made the link wrote it.
    if (!found || !openedByTelegram()) return location.replace(to);
    rememberInside(found.version, found.platform);
    post("web_app_ready");
    post("web_app_expand");
    const begin = setTimeout(() => {
      setLaunch(found);
      if (ask) setShown({ is: "ask", to });
      else void open(found, to);
    }, 0);
    return () => clearTimeout(begin);
    // Once, for the address that Telegram opened.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  if (shown.is === "opening") return <p role="status" className="py-16 text-center font-semibold" data-entry="opening">{a.opening}</p>;
  if (shown.is === "frame") {
    return (
      <section className={`${CARD} space-y-4 p-5`} data-entry="frame">
        <h1 className="text-2xl font-extrabold">{a.frameTitle}</h1>
        <p>{a.frameLead}</p>
        <a
          href={shown.to}
          target="_blank"
          rel="noopener"
          className={BUTTON}
          onClick={(event) => {
            // Telegram opens it. Its own frame may not let a page open another one.
            event.preventDefault();
            post("web_app_open_link", { url: new URL(shown.to, location.href).href });
          }}
        >
          {a.frameOpen}
        </a>
      </section>
    );
  }
  if (shown.is === "ask" && launch) {
    const name = firstName(launch.data);
    return (
      <section className={`${CARD} space-y-4 p-5`} data-entry="ask">
        <h1 className="text-2xl font-extrabold">{name ? fill(a.askTitle, { name }) : a.askTitleNoName}</h1>
        <p>{a.askLead}</p>
        <div className="flex flex-wrap gap-3">
          <button type="button" disabled={busy} onClick={() => void open(launch, shown.to)} className={BUTTON}>{a.askYes}</button>
          <button type="button" disabled={busy} onClick={() => void goOn(shown.to)} className={BUTTON_QUIET}>{a.goOn}</button>
        </div>
      </section>
    );
  }
  if (shown.is !== "failed") return null;
  return (
    <section className={`${CARD} space-y-4 p-5`} data-entry="failed">
      <h1 className="text-2xl font-extrabold">{a.failedTitle}</h1>
      <ProblemNotice code={shown.code} text={shown.text} retry={launch ? () => void open(launch, shown.to) : undefined} busy={busy} />
      <div className="flex flex-wrap gap-3">
        <button type="button" disabled={busy} onClick={() => void goOn(shown.to)} className={BUTTON_QUIET}>{a.goOn}</button>
      </div>
    </section>
  );
}
