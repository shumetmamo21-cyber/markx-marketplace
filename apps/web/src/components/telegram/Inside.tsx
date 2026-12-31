"use client";

import { useRouter } from "next/navigation";
import { useCallback, useEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";

import { browserApi, errorCode, sendForm } from "@/lib/api/browser";
import { readCookie } from "@/lib/cookies";
import { apiErrorText, type ErrorTexts, fill, type Locale, type Messages } from "@/lib/i18n";
import { insidePage, readLaunch } from "@/lib/inside";
import { ask, forgetInside, inTelegram, knows, listen, on, openOutside, post, rememberInside } from "@/lib/telegram-bridge";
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
type Sheet = { at: number } & ({ is: "file"; href: string; name: string; browser: string } | { is: "print" });
type Said = { text: string; bad?: boolean } | null;

declare global {
  interface Window {
    /** What a page may ask for, where it is open inside Telegram. */
    markxTg?: {
      /** Before the first order: Telegram's own question, whether MarkX may write. */
      beforeOrder: (busy: (now: boolean) => void) => Promise<void>;
      open: (address: string) => void;
      print: () => void;
      /** Opens this page anew from Telegram, which then says again who somebody is. */
      again: (path: string) => void;
    };
  }
}

const TEL = 'input[type="tel"][autocomplete="tel"]';

export function Inside({ lang, t, bot }: { lang: Locale; t: Words; bot: string | null }) {
  const a = t.telegramApp;
  const router = useRouter();
  const [sheet, setSheet] = useState<Sheet | null>(null);
  const [said, setSaid] = useState<Said>(null);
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
    if (launch) {
      history.replaceState(null, "", location.pathname + location.search);
      rememberInside(launch.version, launch.platform);
      void browserApi.POST("/api/v1/telegram-app/open", { body: { init_data: launch.data } });
    }
    post("web_app_ready");
    post("web_app_expand");
    if (knows("6.1")) post("web_app_setup_back_button", { is_visible: true });
    if (knows("6.9")) post("web_app_set_header_color", { color: COLOURS.pine });
    // Scrolling up to the top of a page does not close it.
    if (knows("7.7")) post("web_app_setup_swipe_behavior", { allow_vertical_swipe: false });
    return on("back_button_pressed", () => {
      const before = location.href;
      history.back();
      // Nothing is behind the first page: then it closes, as the button of a phone would.
      setTimeout(() => location.href === before && post("web_app_close"), 500);
    });
  }, [router]);

  useEffect(() => {
    if (!inTelegram()) return;
    const undo = [copyHere(), theirPlace()];
    window.markxTg = {
      open: openOutside,
      print: () => setSheet({ at: performance.now(), is: "print" }),
      again: (path) => {
        const link = insidePage(bot, path);
        if (link) openOutside(link);
        setTimeout(() => post("web_app_close"), link ? 400 : 0);
      },
      beforeOrder: async (busy) => {
        if (!knows("6.9")) return;
        busy(true);
        const { data } = await browserApi.GET("/api/v1/telegram-app", {});
        if (!data?.ask_to_write) return;
        say(a.mayWrite);
        const answer = await ask("web_app_request_write_access", "write_access_requested");
        setSaid(null);
        if (answer?.status === "allowed") await browserApi.POST("/api/v1/telegram-app/may-write", {});
      },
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
        return setSheet({ at: performance.now(), is: "file", href: link.href, name: link.download || (url.pathname.split("/").at(-2) ?? "file"), browser: drawn ? location.href : link.href });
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
  }, [a, bot, say]);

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
      {sheet ? <OtherWays key={sheet.at} sheet={sheet} lang={lang} t={t} close={() => setSheet((now) => (now === sheet ? null : now))} /> : null}
      <p role="status" aria-live="polite" className={said ? "fixed inset-x-4 bottom-24 z-40 mx-auto max-w-md rounded-card border border-highland bg-white p-3 text-center font-semibold shadow-raised" : "sr-only"} data-telegram-says="">
        {said?.text}
        {said ? <button type="button" onClick={() => setSaid(null)} className="ml-3 min-h-12 min-w-12 underline">{a.close}</button> : null}
      </p>
    </>
  );
}

/** Says to a field what stands in it, as if it were typed: React hears it then. */
function write(input: HTMLInputElement, value: string): void {
  Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value")?.set?.call(input, value);
  input.dispatchEvent(new Event("input", { bubbles: true }));
}

/** The number that Telegram has, with one press and Telegram's own yes (D-202). It goes to the bot,
 * and MarkX gives it to this page: a page alone could say any number. */
function PhoneFromTelegram({ input, a }: { input: HTMLInputElement; a: Messages["telegramApp"] }) {
  const [state, setState] = useState<"" | "asking" | "waiting" | "here" | "none" | "old">("");
  const take = async () => {
    if (!knows("6.9")) return setState("old");
    setState("asking");
    const { error } = await browserApi.POST("/api/v1/telegram-app/phone/ask", {});
    const answer = error ? null : await ask("web_app_request_phone", "phone_requested");
    if (answer?.status !== "sent") return setState(error ? "none" : "");
    setState("waiting");
    for (let tries = 0; tries < 15; tries++) {
      const { data } = await browserApi.POST("/api/v1/telegram-app/phone", {});
      if (data?.state === "here" && data.phone) {
        write(input, data.phone.replace(/^\+251/, "0"));
        input.focus();
        return setState("here");
      }
      if (data?.state === "none") break;
      await new Promise((go) => setTimeout(go, 1_000));
    }
    setState("none");
  };
  const busy = state === "asking" || state === "waiting";
  const words = { "": "", asking: a.phoneAsking, waiting: a.phoneWaiting, here: a.phoneHere, none: a.phoneNone, old: a.phoneOld }[state];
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
    const drawn = sheet.href.startsWith("blob:");
    const file = await picture(sheet.href);
    const [kind, slug] = document.querySelector("[data-share]")?.getAttribute("data-share")?.split(" ") ?? [];
    const form = new FormData();
    if (file) form.append("file", file, `${sheet.name.replace(/\.\w+$/, "")}.png`);
    form.append("as_photo", String(drawn));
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
        <h2 id="other-ways" className="text-lg font-bold">{sheet.is === "file" ? a.fileTitle : a.printTitle}</h2>
        <p>{sheet.is === "file" ? a.fileLead : a.printLead}</p>
        {chat ? <button type="button" disabled={state.busy} onClick={() => void send()} className={`${BUTTON} w-full`}>{state.busy ? a.fileSending : a.fileChat}</button> : null}
        {state.done ? <p role="status" className="font-semibold text-highland">{a.fileSent}</p> : null}
        {state.problem ? <p role="alert" className="font-semibold text-clay">{state.problem}</p> : null}
        <button type="button" onClick={browser} className={`${chat || state.done ? BUTTON_QUIET : BUTTON} w-full`}>{a.fileBrowser}</button>
        <button type="button" onClick={() => dialog.current?.close()} className={`${BUTTON_QUIET} w-full`}>{a.close}</button>
      </div>
    </dialog>
  );
}
