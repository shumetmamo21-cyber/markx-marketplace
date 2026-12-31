"use client";

import { useRouter } from "next/navigation";
import { useEffect, useEffectEvent, useRef, useState } from "react";

import { browserApi, errorCode } from "@/lib/api/browser";
import type { components } from "@/lib/api/schema";
import { apiErrorText, type Locale } from "@/lib/i18n";
import type { PhoneWords } from "@/lib/phone/words";
import { offeredNow, sayYes, subscriptionHere, wasOffered, ways } from "@/lib/phone/here";
import { BUTTON, BUTTON_QUIET, HEADING } from "@/lib/ui";

import { Note } from "../Note";

type Keep = components["schemas"]["KeepOut"];
/** An order without an account, by its own link. */
export type GuestOrder = { id: string; expires: number; signature: string; key: string | null; now: (keep: Keep) => void };
type T = PhoneWords;
type Stand = { key: string; on: boolean; first: "telegram" | "phone" | "email" | "none" };

/** News on this very phone (D-203): asked for after an order, on the account page and on a shop's first
 * page, and never on arrival. `home`: an icon for the home screen too, offered once. Nothing of it
 * stands on a page inside Telegram, which tells its reader itself. */
export function OnThisPhone({ who, guest, home = false, pressed = false, lang, t }: { who: "buyer" | "shop" | "guest"; guest?: GuestOrder; home?: boolean; /** The person has pressed yes already. */ pressed?: boolean; lang: Locale; t: T }) {
  return (
    <>
      <NewsHere who={who} guest={guest} pressed={pressed} lang={lang} t={t} />
      {home ? <HomeScreen t={t.phone} /> : null}
    </>
  );
}

const byLink = ({ id, expires, signature }: GuestOrder) => ({ params: { path: { order_id: id }, query: { expires, signature } } });

function NewsHere({ who, guest, pressed, lang, t }: { who: "buyer" | "shop" | "guest"; guest?: GuestOrder; pressed: boolean; lang: Locale; t: T }) {
  const p = t.phone;
  const router = useRouter();
  const [stand, setStand] = useState<Stand | null>(null);
  const [can] = useState(() => ways());
  const [state, setState] = useState<"" | "asking" | "refused" | "failed" | "stopped">("");
  const [problem, setProblem] = useState("");
  const key = guest?.key;
  const { id = "", expires = 0, signature = "" } = guest ?? {};
  const done = useRef(false);
  const go = useEffectEvent((found: Stand) => (found.on ? null : yes(found)));

  function ended(error: unknown, good: "" | "stopped" = "") {
    setState(error ? "" : good);
    if (error) setProblem(apiErrorText(t, errorCode(error)));
  }
  async function yes(now: Stand) {
    setState("asking");
    setProblem("");
    const given = await sayYes(now.key);
    if (typeof given === "string") return setState(given);
    const body = { ...given, language: lang };
    if (guest) {
      const { data, error } = await browserApi.POST("/api/v1/track/{order_id}/keep/phone", { ...byLink(guest), body });
      if (data) {
        guest.now(data);
        setStand({ ...now, on: data.on_this_phone });
      }
      return ended(error);
    }
    const { data, error } = await browserApi.POST("/api/v1/phone/yes", { body });
    if (data?.key) setStand({ key: data.key, on: data.on, first: data.first });
    ended(error);
    if (data) router.refresh(); // the words above, that nobody is told
  }

  useEffect(() => {
    let here = true;
    const read = async () => {
      if (key === null) return null;
      const has = can.able ? await subscriptionHere() : null;
      if (key !== undefined) {
        // Of this very phone: the news of the order may go to another one.
        const { data } = has ? await browserApi.POST("/api/v1/track/{order_id}/keep/phone/here", { params: { path: { order_id: id }, query: { expires, signature } }, body: { endpoint: has.endpoint } }) : {};
        return { key, on: data?.on_this_phone ?? false, first: "none" as const };
      }
      const { data } = has ? await browserApi.POST("/api/v1/phone/here", { body: { endpoint: has.endpoint } }) : await browserApi.GET("/api/v1/phone", {});
      return data?.key ? { key: data.key, on: data.on, first: data.first } : null;
    };
    void read().then((found) => {
      if (!here) return;
      setStand(found);
      // The press that brought all this here is a yes, and not a question more.
      if (found && pressed && !done.current) {
        done.current = true;
        void go(found);
      }
    });
    return () => {
      here = false;
    };
  }, [can, key, id, expires, signature, pressed]);

  if (!stand) return null;
  // An iPhone shows news of a site only once it stands on the home screen; and a guest's order is not
  // there, because its link opens in the browser: Telegram or an email brings the news.
  if (!can.able && !(can.iphone && !can.standing && who !== "guest")) return null;

  const no = async () => {
    setState("asking");
    const has = await subscriptionHere();
    if (guest) {
      const { data, error } = await browserApi.POST("/api/v1/track/{order_id}/keep/phone/no", { ...byLink(guest), body: { endpoint: has?.endpoint ?? "https://none.invalid/" } });
      if (data) {
        guest.now(data);
        setStand({ ...stand, on: data.on_this_phone });
      }
      return ended(error, "stopped");
    }
    const { data, error } = await browserApi.POST("/api/v1/phone/no", { body: { endpoint: has?.endpoint ?? "https://none.invalid/" } });
    if (data) setStand({ ...stand, on: data.on, first: data.first });
    ended(error, "stopped");
    if (data) router.refresh();
  };

  const busy = state === "asking";
  const wrong = state === "refused" ? p.refused : state === "failed" ? p.failed : problem;
  return (
    <Note role="region" tone={stand.on ? "good" : "ask"} aria-labelledby="on-this-phone" className="space-y-3" data-on-this-phone={stand.on ? "on" : "off"}>
      <h2 id="on-this-phone" className={HEADING}>{p.title}</h2>
      <p>{p[who]}</p>
      {stand.first === "telegram" ? <p className="text-sm">{who === "shop" ? p.telegramShop : p.telegramFirst}</p> : null}
      {can.able ? null : <p>{p.iphone}</p>}
      <p role="status" className="font-semibold text-highland empty:hidden">{busy ? p.asking : stand.on ? p.on : state === "stopped" ? p.stopped : ""}</p>
      {wrong ? <p role="alert" className="font-semibold text-clay">{wrong}</p> : null}
      {!can.able ? null : stand.on ? (
        <button type="button" disabled={busy} onClick={() => void no()} className={BUTTON_QUIET}>{p.no}</button>
      ) : (
        <button type="button" disabled={busy} onClick={() => void yes(stand)} className={BUTTON}>{p.yes}</button>
      )}
    </Note>
  );
}

/** MarkX beside the apps of the phone (D-203). Where the browser can put it there itself, one press; on
 * an iPhone the two presses that do it. Said once in a phone's life. */
function HomeScreen({ t: p }: { t: PhoneWords["phone"] }) {
  const [shows, setShows] = useState<"" | "ask" | "words" | "done">("");
  useEffect(() => {
    const { iphone, standing } = ways();
    if (standing || wasOffered()) return;
    // The browser says after a while whether it can.
    const look = () => {
      const can = window.markxHome ? "ask" : iphone ? "words" : "";
      if (!can) return;
      offeredNow();
      setShows(can);
    };
    const first = setTimeout(look, 0);
    window.addEventListener("beforeinstallprompt", look);
    return () => {
      clearTimeout(first);
      window.removeEventListener("beforeinstallprompt", look);
    };
  }, []);
  if (!shows) return null;
  if (shows === "done") return <p role="status" className="font-semibold text-highland">{p.homeDone}</p>;
  const put = async () => {
    const asks = window.markxHome;
    delete window.markxHome;
    if (!asks) return setShows("");
    const answer = (await asks.prompt()) as { outcome?: string } | undefined;
    setShows(answer?.outcome === "dismissed" ? "" : "done");
  };
  return (
    <Note role="region" tone="ask" aria-labelledby="home-screen" className="space-y-3" data-home-screen={shows}>
      <h2 id="home-screen" className={HEADING}>{p.homeTitle}</h2>
      <p>{p.homeLead}</p>
      {shows === "words" ? (
        <ol className="list-decimal space-y-1 pl-5">
          <li>{p.homeIphone1}</li>
          <li>{p.homeIphone2}</li>
        </ol>
      ) : null}
      <div className="flex flex-wrap gap-3">
        {shows === "ask" ? <button type="button" onClick={() => void put()} className={BUTTON}>{p.homeYes}</button> : null}
        <button type="button" onClick={() => setShows("")} className={BUTTON_QUIET}>{p.homeNo}</button>
      </div>
    </Note>
  );
}
