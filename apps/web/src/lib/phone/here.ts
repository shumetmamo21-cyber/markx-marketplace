"use client";

// This phone and its browser (D-203): what it can, and saying yes to news in it.
import { HOME_KEY } from "./names";

type Ways = { able: boolean; iphone: boolean; standing: boolean };

/** `standing`: MarkX was opened from the home screen, in a window of its own. */
export function ways(w: Window = window): Ways {
  const { navigator: n } = w;
  const standing = w.matchMedia("(display-mode: standalone)").matches || (n as Navigator & { standalone?: boolean }).standalone === true;
  // An iPad says that it is a Mac, and has fingers.
  const iphone = /iPhone|iPad|iPod/.test(n.userAgent) || (/Macintosh/.test(n.userAgent) && n.maxTouchPoints > 1);
  return { able: "serviceWorker" in n && "PushManager" in w && "Notification" in w, iphone, standing };
}

const ready = async (): Promise<ServiceWorkerRegistration | null> => {
  // The worker is started by every page (`start.ts`); on a poor network that takes a while.
  const late = new Promise<null>((go) => setTimeout(() => go(null), 15_000));
  return Promise.race([navigator.serviceWorker.ready, late]);
};

export async function subscriptionHere(): Promise<PushSubscription | null> {
  try {
    return (await (await navigator.serviceWorker.getRegistration())?.pushManager.getSubscription()) ?? null;
  } catch {
    return null;
  }
}

const bytes = (key: string) => Uint8Array.from(atob(key.replace(/-/g, "+").replace(/_/g, "/")), (one) => one.charCodeAt(0));
const same = (a: ArrayBuffer | null | undefined, b: Uint8Array) => {
  const has = a ? new Uint8Array(a) : null;
  return has !== null && has.length === b.length && has.every((one, at) => one === b[at]);
};

export type PhoneGiven = { endpoint: string; point: string; secret: string };

/** The browser asks its owner, and says where this phone is reached. `refused`: they said no, now or
 * long ago. */
export async function sayYes(key: string): Promise<PhoneGiven | "refused" | "failed"> {
  try {
    if ((await Notification.requestPermission()) !== "granted") return "refused";
    const worker = await ready();
    if (!worker) return "failed";
    const wanted = bytes(key);
    let has = await worker.pushManager.getSubscription();
    // It said yes to another key of the server: with that one nothing arrives any more.
    if (has && !same(has.options.applicationServerKey, wanted)) {
      await has.unsubscribe();
      has = null;
    }
    has ??= await worker.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: wanted });
    const { keys } = has.toJSON();
    return keys?.p256dh && keys.auth ? { endpoint: has.endpoint, point: keys.p256dh, secret: keys.auth } : "failed";
  } catch {
    return "failed";
  }
}

/** Whether the icon was offered here already: once is enough. */
export const wasOffered = (): boolean => {
  try {
    return localStorage.getItem(HOME_KEY) !== null;
  } catch {
    return true; // it could not be kept, and would be asked each time
  }
};
export const offeredNow = (): void => {
  try {
    localStorage.setItem(HOME_KEY, "1");
  } catch {
    // no storage
  }
};
