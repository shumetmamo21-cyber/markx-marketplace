"use client";

// Ways that work inside Telegram for what does not on every phone (D-202). Each puts something of this
// site's own in the place of what the browser offers, and gives back what takes it away again.
import { COLOURS } from "@/lib/theme";
import { ask, knows, onAPhone, openOutside } from "@/lib/telegram-bridge";

/** Copying: as the browser does it, and where it refuses, as pages did before. And "share", which
 * Telegram's page on Android has not: Telegram's own list of chats, for a link. */
export function copyHere(): () => void {
  const own = navigator.clipboard;
  const usual = own?.writeText?.bind(own);
  const byHand = (text: string): boolean => {
    const area = document.createElement("textarea");
    area.value = text;
    area.readOnly = true;
    area.style.cssText = "position:fixed;top:0;opacity:0";
    // Inside an open panel only what stands in it can be marked.
    (document.querySelector("dialog[open]") ?? document.body).append(area);
    const before = document.activeElement as HTMLElement | null;
    area.select();
    const done = document.execCommand("copy");
    area.remove();
    before?.focus?.({ preventScroll: true });
    return done;
  };
  const writeText = async (text: string) => {
    try {
      if (usual) return await usual(text);
    } catch {
      // refused: by hand
    }
    if (!byHand(text)) throw new Error("not copied");
  };
  const undo = [set(navigator, "clipboard", { ...pick(own), writeText })];
  if (typeof navigator.share !== "function") {
    const share = async ({ url, text }: ShareData = {}) => {
      // Telegram's list of chats takes a link, and a few words beside it.
      if (!url) throw new Error("nothing to share");
      openOutside(`https://t.me/share/url?url=${encodeURIComponent(url)}${text ? `&text=${encodeURIComponent(text)}` : ""}`);
    };
    undo.push(set(navigator, "share", share));
  }
  return () => undo.forEach((one) => one());
}

const pick = (own: Clipboard | undefined) => (own?.readText ? { readText: own.readText.bind(own) } : {});

function set(on: object, name: string, value: unknown): () => void {
  const before = Object.getOwnPropertyDescriptor(on, name);
  try {
    Object.defineProperty(on, name, { value, configurable: true, writable: true });
  } catch {
    return () => undefined;
  }
  return () => {
    if (before) Object.defineProperty(on, name, before);
    else delete (on as Record<string, unknown>)[name];
  };
}

/** Where the phone is: Telegram's own question for it, on a phone whose Telegram is new enough; else,
 * and when Telegram gives none, that of the browser. */
export function theirPlace(): () => void {
  const own = navigator.geolocation as Geolocation | undefined;
  if (!knows("8.0") || !onAPhone()) return () => undefined;
  const usual = new Map<number, number>();
  let last = 0;
  const watchPosition: Geolocation["watchPosition"] = (found, failed, options) => {
    const mine = ++last;
    usual.set(mine, -1);
    void ask("web_app_request_location", "location_requested").then((answer) => {
      if (!usual.has(mine)) return;
      const { available, latitude, longitude, horizontal_accuracy: near } = answer ?? {};
      if (available === true && typeof latitude === "number" && typeof longitude === "number") {
        // How near it is Telegram does not always say: then the phone's own answer is asked for as well.
        if (typeof near === "number") return found({ coords: { latitude, longitude, accuracy: near }, timestamp: Date.now() } as GeolocationPosition);
      }
      if (own) usual.set(mine, own.watchPosition(found, failed, options));
      else failed?.({ code: 2, message: "" } as GeolocationPositionError);
    });
    return mine;
  };
  const clearWatch = (id: number) => {
    const theirs = usual.get(id);
    usual.delete(id);
    if (own && theirs !== undefined && theirs >= 0) own.clearWatch(theirs);
  };
  const getCurrentPosition: Geolocation["getCurrentPosition"] = (found, failed, options) => {
    const id = watchPosition((position) => { clearWatch(id); found(position); }, (error) => { clearWatch(id); failed?.(error); }, options);
  };
  return set(navigator, "geolocation", { watchPosition, clearWatch, getCurrentPosition });
}

const SIDE = 1024;

/** A picture of this site, or one that the page has drawn, as a PNG: what every chat shows. A sign is
 * drawn large enough to be printed. */
export async function picture(address: string): Promise<Blob | null> {
  const image = new Image();
  image.src = address;
  try {
    await image.decode();
  } catch {
    return null;
  }
  const drawn = address.startsWith("blob:");
  const [width, height] = drawn ? [image.naturalWidth, image.naturalHeight] : [SIDE, SIDE];
  const canvas = document.createElement("canvas");
  [canvas.width, canvas.height] = [width, height];
  const pen = canvas.getContext("2d");
  if (!pen) return null;
  pen.fillStyle = COLOURS.paper;
  pen.fillRect(0, 0, width, height);
  pen.drawImage(image, 0, 0, width, height);
  return new Promise((done) => canvas.toBlob(done, "image/png"));
}
