"use client";

// How a page inside Telegram talks with Telegram's app (D-202). Telegram has a small program of its
// own for this, of 100 KB, which has to come from Telegram's site or be kept here. What it does for
// MarkX is this: one call to send something, and one that Telegram calls with the answer. So this
// stands in its place; the names of the events and what they carry are Telegram's.
import { browserApi, errorCode, isConnectionProblem } from "./api/browser";
import { cookieLine, isHttps, readCookie } from "./cookies";

type Proxy = { postEvent: (event: string, data: string) => void };
type Heard = (data: Record<string, unknown>) => void;
type TelegramWindow = Window & {
  TelegramWebviewProxy?: Proxy;
  Telegram?: { WebView?: { receiveEvent?: (event: string, data: unknown) => void } };
  TelegramGameProxy?: { receiveEvent?: (event: string, data: unknown) => void };
  TelegramGameProxy_receiveEvent?: (event: string, data: unknown) => void;
};

const listeners = new Map<string, Set<Heard>>();
const here = () => window as TelegramWindow;

/** Whether this very page is open inside Telegram's app, whatever a cookie says. */
export const inTelegram = (): boolean => typeof window !== "undefined" && here().TelegramWebviewProxy !== undefined;

/** Whether Telegram itself opened this page. One that another page led to, of this site or of any
 * other, is not opened by it, and what its address says of a Telegram counts for nothing. (A page that is loaded once
 * more, as the first one is for its cookie, was led to by itself.) */
export const openedByTelegram = (): boolean => inTelegram() && ["", location.href.split("#")[0]].includes(document.referrer);

/** Telegram in a browser shows the page inside its own. */
export const inFrame = (): boolean => {
  try {
    return window.parent !== window;
  } catch {
    return true;
  }
};

/** Tells Telegram something. In a frame it goes to Telegram's own page and to no other. */
export function post(event: string, data: object | "" = ""): void {
  const proxy = here().TelegramWebviewProxy;
  if (proxy) return proxy.postEvent(event, JSON.stringify(data));
  if (inFrame()) window.parent.postMessage(JSON.stringify({ eventType: event, eventData: data }), "https://web.telegram.org");
}

function receive(event: string, data: unknown): void {
  let read = data;
  // Some of its apps give the answer as a text.
  if (typeof data === "string") {
    try {
      read = JSON.parse(data);
    } catch {
      read = {};
    }
  }
  const told = typeof read === "object" && read !== null ? (read as Record<string, unknown>) : {};
  for (const one of [...(listeners.get(event) ?? [])]) one(told);
}

/** From here on Telegram's answers are heard. */
export function listen(): void {
  const w = here();
  w.Telegram = { ...w.Telegram, WebView: { ...w.Telegram?.WebView, receiveEvent: receive } };
  w.TelegramGameProxy = { receiveEvent: receive };
  w.TelegramGameProxy_receiveEvent = receive;
}

export function on(event: string, heard: Heard): () => void {
  const all = listeners.get(event) ?? new Set<Heard>();
  listeners.set(event, all.add(heard));
  return () => void all.delete(heard);
}

/** Asks for something and waits for the answer; null when none comes in time. */
export function ask(event: string, answer: string, data: object | "" = "", ms = 60_000): Promise<Record<string, unknown> | null> {
  return new Promise((done) => {
    const end = (value: Record<string, unknown> | null) => {
      off();
      clearTimeout(late);
      done(value);
    };
    const off = on(answer, end);
    const late = setTimeout(() => end(null), ms);
    post(event, data);
  });
}

/** Written by the page that Telegram opened first: "8.0-android". */
export function rememberInside(version: string, platform: string): void {
  const said = `${version}-${platform}`.replace(/[^\w.-]/g, "").slice(0, 40);
  document.cookie = cookieLine("in_tg", said, null, isHttps());
}
export const forgetInside = (): void => void (document.cookie = cookieLine("in_tg", "", 0, isHttps()));

/** Whether Telegram's app is new enough for something, by the number that Telegram gives it. */
export function knows(needed: string): boolean {
  const [has] = (readCookie("in_tg") ?? "").split("-");
  const [a, b] = [has ?? "", needed].map((version) => version.split(".").map(Number));
  for (let at = 0; at < Math.max(a!.length, b!.length); at++) {
    const [mine, wanted] = [a![at] || 0, b![at] || 0];
    if (mine !== wanted) return mine > wanted;
  }
  return true;
}
export const onAPhone = (): boolean => /-(android|android_x|ios)$/.test(readCookie("in_tg") ?? "");

/** Opens an address outside: a chat or a bot in Telegram itself, anything else in the browser. */
export function openOutside(address: string): void {
  const url = new URL(address, location.href);
  if (url.hostname === "t.me") return post("web_app_open_tg_link", { path_full: url.pathname + url.search });
  if (url.protocol === "https:" || url.protocol === "http:") post("web_app_open_link", { url: url.href });
}

/** Telegram could not say who opened this page: whoever was signed in here goes, for the phone may
 * have another Telegram account open now. Says why that did not work, or nothing. */
export async function nobodyStays(): Promise<string> {
  if (readCookie("csrf") === undefined) return "";
  const { error } = await browserApi.POST("/api/v1/auth/sign-out", {});
  const code = error ? errorCode(error) : "";
  // Signed out already is what was wanted.
  return isConnectionProblem(code) ? code : "";
}
