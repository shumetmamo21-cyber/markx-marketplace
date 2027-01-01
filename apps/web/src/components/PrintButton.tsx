"use client";

import { BUTTON_QUIET } from "@/lib/ui";

/** Prints the page with all of its pictures: those that come only when they are near
 * (`loading="lazy"`) are fetched first. */
export function PrintButton({ label }: { label: string }) {
  const print = async () => {
    if (window.markxTg) return window.markxTg.print();
    const pictures = [...document.querySelectorAll<HTMLImageElement>('main img[loading="lazy"]')];
    for (const picture of pictures) picture.loading = "eager";
    // One that does not come is not waited for longer than this.
    await Promise.race([Promise.all(pictures.map((picture) => picture.decode().catch(() => undefined))), new Promise((go) => setTimeout(go, 8_000))]);
    window.print();
  };
  return <button type="button" onClick={() => void print()} className={BUTTON_QUIET}>{label}</button>;
}
