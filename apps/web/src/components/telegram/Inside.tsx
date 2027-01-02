"use client";

import { useRouter } from "next/navigation";
import { useCallback, useEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";

import { browserApi, errorCode, isConnectionProblem, sendForm } from "@/lib/api/browser";
import { readCookie } from "@/lib/cookies";
import { apiErrorText, type ErrorTexts, fill, type Locale, type Messages } from "@/lib/i18n";
import { firstName, insidePage, readLaunch } from "@/lib/inside";
import { ask, forgetInside, inTelegram, knows, listen, nobodyStays, on, openedByTelegram, openOutside, post, rememberInside } from "@/lib/telegram-bridge";
import { COLOURS } from "@/lib/theme";
import { BUTTON, BUTTON_QUIET } from "@/lib/ui";

import { copyHere, picture, theirPlace } from "./ways";

// What a page needs inside Telegram, and only there (D-202): the root layout puts this on a page only
// while the cookie of the entry says so. It gives the page Telegram's own Back button, takes over what
// does not work in a page inside Telegram on every phone (saving, printing, copying, sharing, the
// place, links that lead out), and offers what only Telegram can: the number with one press, and
// its own question whether MarkX may write.

type Words = ErrorTexts & Pick<Messages, "telegramApp">;
/** `at`: each one that opens is a new one. */
type Sheet = { at: number } & ({ is: "file"; href: string; name: string; browser: string; /** What the page has drawn is gone soon after. */ drawn: Promise<Blob | null> | null } | { is: "print" | "bought" });
type Said = { text: string; bad?: boolean } | null;

declare global {
  interface Window {
    /** What a page may ask for, where it is open inside Telegram. */
    markxTg?: {
      /** Telegram's own question, whether MarkX may write: before the first order, and before a shop's
       * application, whose answer comes there (D-207). */
      mayWrite: (about: "order" | "shop", busy?: (now: boolean) => void) => Promise<void>;
      /** The number of whoever has this Telegram in hand, with one press and Telegram's own yes: MarkX
       * knows then that it is confirmed (D-208). Null: it did not come. */
      number?: () => Promise<string | null>;
      open: (address: string) => void;
      /** What was bought and is fetched in the browser alone. */
      outside: () => void;
      print: () => void;
      /** Opens this page anew from Telegram, which then says again who somebody is. */
      again: (path: string) => void;
    };
  }
}

const TEL = 'input[type="tel"][autocomplete="tel"]';

/** `old`: the browser does not say whether another site led here, as on an iPhone older than iOS 16.4. Then a
 * person says first that they go on as the one whose Telegram this is (D-211). */
export function Inside({ lang, t, bot, chat, old }: { lang: Locale; t: Words; bot: string | null; chat: string | null; old: boolean }) {
  const a = t.telegramApp;
  const router = useRouter();
  const [sheet, setSheet] = useState<Sheet | null>(null);
  const [said, setSaid] = useState<Said>(null);
  const [first, setFirst] = useState<{ name: string; yes: () => void } | null>(null);
  const [fields, setFields] = useState<{ input: HTMLInputElement; place: HTMLElement }[]>([]);
  const say = useCallback((text: string, bad = false) => setSaid({ text, bad }), []);

  useEffect(() => {
    // A browser inside Telegram has the same cookies as a page that Telegram opened, and is an
    // ordinary browser: there the site is as everywhere.
    if (!inTelegram()) {
      forgetInside();
      return router.refresh();
    }
    listen();
    // A page that a button of the bot opened directly: an order without an account.
    const launch = readLaunch(location.hash, location.search);
    if (launch) history.replaceState(null, "", location.pathname + location.search);
    if (launch && openedByTelegram()) {
      rememberInside(launch.version, launch.platform);
      const open = async (): Promise<void> => {
        const { data, error } = await browserApi.POST("/api/v1/telegram-app/open", { body: { init_data: launch.data } });
        if (error && isConnectionProblem(errorCode(error))) return void setTimeout(open, 3_000);
        const left = error && readCookie("csrf") !== undefined;
        if (left) await nobodyStays();
        // The page was made for whoever was signed in here before.
        if (left || data?.changed) location.reload();
      };
      if (old) setTimeout(() => setFirst({ name: firstName(launch.data), yes: () => void open() }), 0);
      else void open();
    }
    post("web_app_ready");
    post("web_app_expand");
    if (knows("6.1")) post("web_app_setup_back_button", { is_visible: true });
    if (knows("6.9")) post("web_app_set_header_color", { color: COLOURS.pine });
    // Scrolling up to the top of a page does not close it.
    if (knows("7.7")) post("web_app_setup_swipe_behavior", { allow_vertical_swipe: false });
    return on("back_button_pressed", () => {
      // Nothing is behind the first page: then it closes, as the button of a phone would. A step back
      // says so itself, also one that stays on the same address: a menu that closes, or a tap that is
      // taken back while its page is still on the way (D-118, D-123).
      let went = false;
      const step = () => void (went = true);
      window.addEventListener("popstate", step, { capture: true, once: true });
      window.addEventListener("pagehide", step, { once: true });
      history.back();
      setTimeout(() => {
        window.removeEventListener("popstate", step, true);
        window.removeEventListener("pagehide", step);
        if (!went) post("web_app_close");
      }, 700);
    });
  }, [router, old]);

  useEffect(() => {
    if (!inTelegram()) return;
    // MarkX knows of a yes before the page goes on, and with it what the next page says (D-207).
    let noted: Promise<unknown> | undefined;
    const heard = on("write_access_requested", ({ status }) => {
      if (status === "allowed") noted = browserApi.POST("/api/v1/telegram-app/may-write", {});
    });
    const undo = [copyHere(), theirPlace(), heard];
    window.markxTg = {
      number: knows("6.9") ? async () => (await numberFromTelegram()).phone ?? null : undefined,
      open: openOutside,
      print: () => setSheet({ at: performance.now(), is: "print" }),
      again: (path) => {
        // Until the bot is prepared for such links its chat has the buttons that open this site.
        const link = insidePage(bot, path) ?? (chat ? `https://t.me/${chat}` : null);
        if (link) openOutside(link);
        setTimeout(() => post("web_app_close"), link ? 400 : 0);
      },
      mayWrite: async (about, busy) => {
        if (!knows("6.9")) return;
        busy?.(true);
        const { data } = await browserApi.GET("/api/v1/telegram-app", {});
        if (!(about === "order" ? data?.ask_to_write : data?.ask_for_shop)) return;
        say(about === "order" ? a.mayWrite : a.mayWriteShop);
        // An order does not wait for long. A yes that comes later counts all the same (`heard`).
        await ask("web_app_request_write_access", "write_access_requested", "", 15_000);
        await Promise.race([noted, new Promise((go) => setTimeout(go, 3_000))]);
        setSaid(null);
      },
      outside: () => setSheet({ at: performance.now(), is: "bought" }),
    };
    const pressed = (event: MouseEvent) => {
      const link = (event.target as Element | null)?.closest?.("a[href]") as HTMLAnchorElement | null;
      if (!link || event.defaultPrevented) return;
      const url = new URL(link.href, location.href);
      const away = url.origin !== location.origin;
      if (link.hasAttribute("download")) {
        event.preventDefault();
        // A card that the page has drawn is nowhere else: the page that draws it is.
        const drawn = url.protocol === "blob:";
        return setSheet({ at: performance.now(), is: "file", href: link.href, name: link.download || (url.pathname.split("/").at(-2) ?? "file"), browser: drawn ? location.href : link.href, drawn: drawn ? picture(link.href) : null });
      }
      if (url.protocol === "tel:" || url.protocol === "sms:") {
        // Not every one of Telegram's apps calls from a page. The number is copied beside it.
        const number = decodeURIComponent(url.pathname);
        return void navigator.clipboard.writeText(number).then(() => say(fill(a.copied, { what: number })), () => undefined);
      }
      if (url.protocol === "geo:") {
        event.preventDefault();
        const at = url.pathname.split(",");
        return openOutside(`https://www.openstreetmap.org/?mlat=${at[0]}&mlon=${at[1]}#map=18/${at[0]}/${at[1]}`);
      }
      const staff = /^\/(am|en)\/admin(\/|$)/.test(url.pathname);
      if (/^https?:$/.test(url.protocol) && (away || staff || link.target === "_blank")) {
        event.preventDefault();
        openOutside(url.href);
      }
    };
    document.addEventListener("click", pressed, true);
    return () => {
      document.removeEventListener("click", pressed, true);
      undo.forEach((one) => one());
      delete window.markxTg;
    };
  }, [a, bot, chat, say]);

  // "Take my number from Telegram" under every field for one's own number, wherever it is.
  useEffect(() => {
    if (!inTelegram()) return;
    const look = () =>
      setFields((before) => {
        const now = [...document.querySelectorAll<HTMLInputElement>(TEL)].filter((input) => !input.closest("[hidden]"));
        if (now.length === before.length && now.every((input, at) => before[at]?.input === input && before[at].place.isConnected)) return before;
        for (const { input, place } of before) if (!now.includes(input)) place.remove();
        return now.map((input) => {
          const has = before.find((one) => one.input === input && one.place.isConnected);
          if (has) return has;
          const place = document.createElement("div");
          (input.closest("label") ?? input).after(place);
          return { input, place };
        });
      });
    const watch = new MutationObserver(look);
    watch.observe(document.body, { childList: true, subtree: true, attributes: true, attributeFilter: ["hidden"] });
    const first = setTimeout(look, 0);
    return () => {
      clearTimeout(first);
      watch.disconnect();
    };
  }, []);

  return (
    <>
      {fields.map(({ input, place }, at) => createPortal(<PhoneFromTelegram input={input} a={a} />, place, String(at)))}
      {first ? <WhoFirst name={first.name} a={a} yes={first.yes} close={() => setFirst(null)} /> : null}
      {sheet ? <OtherWays key={sheet.at} sheet={sheet} lang={lang} t={t} close={() => setSheet((now) => (now === sheet ? null : now))} /> : null}
      <p role="status" aria-live="polite" className={said ? "fixed inset-x-4 bottom-24 z-40 mx-auto max-w-md rounded-card border border-highland bg-white p-3 text-center font-semibold shadow-raised" : "sr-only"} data-telegram-says="">
        {said?.text}
        {said ? <button type="button" onClick={() => setSaid(null)} className="ml-3 min-h-12 min-w-12 underline">{a.close}</button> : null}
      </p>
    </>
  );
}

/** "Go on as …?" before anybody is signed in. Whoever closes it goes on as nobody. */
function WhoFirst({ name, a, yes, close }: { name: string; a: Messages["telegramApp"]; yes: () => void; close: () => void }) {
  const dialog = useRef<HTMLDialogElement>(null);
  const said = useRef(false);
  useEffect(() => {
    dialog.current?.showModal();
  }, []);
  const closed = async () => {
    close();
    if (said.current) return yes();
    if (readCookie("csrf") === undefined) return;
    await nobodyStays();
    location.reload();
  };
  return (
    <dialog ref={dialog} onClose={() => void closed()} aria-labelledby="who-first" className="m-auto w-[min(26rem,calc(100vw-2rem))] rounded-card border border-line bg-white p-5 text-ink" data-who-first="">
      <div className="space-y-3">
        <h2 id="who-first" className="text-lg font-bold">{name ? fill(a.askTitle, { name }) : a.askTitleNoName}</h2>
        <p>{a.askLead}</p>
        <button type="button" onClick={() => { said.current = true; dialog.current?.close(); }} className={`${BUTTON} w-full`}>{a.askYes}</button>
        <button type="button" onClick={() => dialog.current?.close()} className={`${BUTTON_QUIET} w-full`}>{a.goOn}</button>
      </div>
    </dialog>
  );
}

/** Says to a field what stands in it, as if it were typed: React hears it then. */
function write(input: HTMLInputElement, value: string): void {
  Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value")?.set?.call(input, value);
  input.dispatchEvent(new Event("input", { bubbles: true }));
}

/** Telegram's own question for the number, and what MarkX got of it from the bot. */
async function numberFromTelegram(asked?: () => void): Promise<{ state: "here" | "none" | "no"; phone?: string; another?: boolean }> {
  const { error } = await browserApi.POST("/api/v1/telegram-app/phone/ask", {});
  const answer = error ? null : await ask("web_app_request_phone", "phone_requested");
  if (answer?.status !== "sent") return { state: error ? "none" : "no" };
  asked?.();
  for (let tries = 0; tries < 15; tries++) {
    const { data } = await browserApi.POST("/api/v1/telegram-app/phone", {});
    if (data?.state === "here" && data.phone) return { state: "here", phone: data.phone, another: data.of_another };
    if (data?.state === "none") break;
    await new Promise((go) => setTimeout(go, 1_000));
  }
  return { state: "none" };
}

/** The number that Telegram has, with one press and Telegram's own yes (D-202). It goes to the bot,
 * and MarkX gives it to this page: a page alone could say any number. */
function PhoneFromTelegram({ input, a }: { input: HTMLInputElement; a: Messages["telegramApp"] }) {
  const [state, setState] = useState<"" | "asking" | "waiting" | "here" | "another" | "none" | "old">("");
  const take = async () => {
    if (!knows("6.9")) return setState("old");
    setState("asking");
    const { state: came, phone, another } = await numberFromTelegram(() => setState("waiting"));
    if (!phone) return setState(came === "none" ? "none" : "");
    write(input, phone.replace(/^\+251/, "0"));
    input.focus();
    setState(another ? "another" : "here");
  };
  const busy = state === "asking" || state === "waiting";
  const words = { "": "", asking: a.phoneAsking, waiting: a.phoneWaiting, here: a.phoneHere, another: a.phoneAnother, none: a.phoneNone, old: a.phoneOld }[state];
  return (
    <div className="space-y-1 pt-2">
      <button type="button" disabled={busy} onClick={() => void take()} className={BUTTON_QUIET} data-phone-from-telegram="">{a.phone}</button>
      <p role="status" className="text-sm font-semibold text-highland">{words}</p>
    </div>
  );
}

/** Where a page inside Telegram cannot save or print: into the chat, or in the browser. */
function OtherWays({ sheet, lang, t, close }: { sheet: Sheet; lang: Locale; t: Words; close: () => void }) {
  const a = t.telegramApp;
  const dialog = useRef<HTMLDialogElement>(null);
  const [state, setState] = useState<{ busy: boolean; done?: boolean; problem?: string }>({ busy: false });
  useEffect(() => {
    dialog.current?.showModal();
  }, []);
  const send = async () => {
    if (sheet.is !== "file") return;
    setState({ busy: true });
    const file = await (sheet.drawn ?? picture(sheet.href));
    const [kind, slug] = document.querySelector("[data-share]")?.getAttribute("data-share")?.split(" ") ?? [];
    const form = new FormData();
    if (file) form.append("file", file, `${sheet.name.replace(/\.\w+$/, "")}.png`);
    form.append("as_photo", String(sheet.drawn !== null));
    form.append("lang", lang);
    if (kind && slug) for (const [name, value] of [["kind", kind], ["slug", slug]] as const) form.append(name, value);
    const deliver = () => sendForm("/api/v1/telegram-app/send-file", form);
    let answer = file ? await deliver() : { ok: false, body: null };
    if (!answer.ok && errorCode(answer.body) === "telegram_may_not_write" && (await ask("web_app_request_write_access", "write_access_requested"))?.status === "allowed") {
      await browserApi.POST("/api/v1/telegram-app/may-write", {});
      answer = await deliver();
    }
    setState(answer.ok ? { busy: false, done: true } : { busy: false, problem: apiErrorText(t, errorCode(answer.body)) });
  };
  const browser = () => {
    openOutside(sheet.is === "file" ? sheet.browser : location.href);
    close();
  };
  // Whoever is not signed in has no chat that MarkX knows.
  const chat = sheet.is === "file" && readCookie("csrf") !== undefined && !state.done;
  return (
    <dialog ref={dialog} onClose={close} aria-labelledby="other-ways" className="m-auto w-[min(26rem,calc(100vw-2rem))] rounded-card border border-line bg-white p-5 text-ink" data-other-ways={sheet.is}>
      <div className="space-y-3">
        <h2 id="other-ways" className="text-lg font-bold">{{ file: a.fileTitle, print: a.printTitle, bought: a.fileTitle }[sheet.is]}</h2>
        <p>{{ file: a.fileLead, print: a.printLead, bought: a.boughtLead }[sheet.is]}</p>
        {chat ? <button type="button" disabled={state.busy} onClick={() => void send()} className={`${BUTTON} w-full`}>{state.busy ? a.fileSending : a.fileChat}</button> : null}
        {state.done ? <p role="status" className="font-semibold text-highland">{a.fileSent}</p> : null}
        {state.problem ? <p role="alert" className="font-semibold text-clay">{state.problem}</p> : null}
        <button type="button" onClick={browser} className={`${chat || state.done ? BUTTON_QUIET : BUTTON} w-full`}>{a.fileBrowser}</button>
        <button type="button" onClick={() => dialog.current?.close()} className={`${BUTTON_QUIET} w-full`}>{a.close}</button>
      </div>
    </dialog>
  );
}
