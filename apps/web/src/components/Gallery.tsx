"use client";

import { useEffect, useRef, useState, useSyncExternalStore } from "react";

import { fill } from "@/lib/i18n";
import { BACK, NEXT } from "@/lib/icons";
import { SHOW_PHOTO } from "@/lib/photo-of";

import { Icon } from "./Icon";

export type GalleryPicture = { id: string; main: string; thumb: string; alt: string; width?: number; height?: number };
type Words = { title: string; of: string; before: string; after: string; picture: string };

const WIDE = "(min-width: 48rem)";
const watchWidth = (change: () => void) => {
  const query = window.matchMedia(WIDE);
  query.addEventListener("change", change);
  return () => query.removeEventListener("change", change);
};
const ROUND = "absolute top-1/2 hidden min-h-12 min-w-12 -translate-y-1/2 items-center justify-center rounded-full bg-white text-pine shadow-raised hover:bg-mint disabled:opacity-0 md:inline-flex";

/** A product's photos, one at a time, swiped sideways (D-123). Only the first
 * is fetched with the page; the others when the person touches, points at or
 * moves the strip, so a buyer who only reads the price does not pay for them.
 * Small pictures to choose from stand below on a wide screen. Without script
 * the strip still scrolls, with a link to each other picture. */
export function Gallery({ pictures, t }: { pictures: GalleryPicture[]; t: Words }) {
  const strip = useRef<HTMLUListElement>(null);
  const [shown, setShown] = useState(0);
  const [reached, setReached] = useState(false);
  const wide = useSyncExternalStore(watchWidth, () => window.matchMedia(WIDE).matches, () => false);
  const reach = () => setReached(true);
  const show = (index: number) => {
    reach();
    strip.current?.scrollTo({ left: index * strip.current.clientWidth });
  };
  const many = pictures.length > 1;
  // A colour was chosen beside the photos (D-209).
  useEffect(() => {
    const look = (event: Event) => {
      const index = pictures.findIndex((picture) => picture.id === (event as CustomEvent<string>).detail);
      if (index < 0) return;
      setReached(true);
      strip.current?.scrollTo({ left: index * strip.current.clientWidth });
    };
    window.addEventListener(SHOW_PHOTO, look);
    return () => window.removeEventListener(SHOW_PHOTO, look);
  }, [pictures]);
  return (
    <section aria-label={t.title} className="space-y-2">
      <div className="relative" onPointerEnter={reach} onTouchStart={reach} onFocus={reach}>
        <ul
          ref={strip}
          onScroll={(event) => {
            const { scrollLeft, clientWidth } = event.currentTarget;
            reach();
            setShown(Math.round(scrollLeft / Math.max(clientWidth, 1)));
          }}
          className="gallery aspect-square max-h-104 w-full rounded-card border border-line bg-white"
        >
          {pictures.map((picture, index) => (
            <li key={picture.id}>
              <a href={picture.main} className="flex h-full w-full items-center justify-center p-2 text-sm text-slate underline">
                {index === 0 || reached ? (
                  // eslint-disable-next-line @next/next/no-img-element -- rendered by the worker within 1,200 px and 150 KB (D-062)
                  <img src={picture.main} alt={picture.alt} width={picture.width} height={picture.height} fetchPriority={index === 0 ? "high" : "auto"} className="h-full w-full object-contain" />
                ) : fill(t.picture, { number: index + 1 })}
              </a>
            </li>
          ))}
        </ul>
        {many ? (
          <>
            <p className="pointer-events-none absolute bottom-3 right-3 rounded-full bg-white px-3 py-1 text-xs font-semibold shadow-card">{fill(t.of, { number: shown + 1, count: pictures.length })}</p>
            <button type="button" aria-label={t.before} disabled={shown === 0} onClick={() => show(shown - 1)} className={`left-2 ${ROUND}`}><Icon d={BACK} /></button>
            <button type="button" aria-label={t.after} disabled={shown === pictures.length - 1} onClick={() => show(shown + 1)} className={`right-2 ${ROUND}`}><Icon d={NEXT} /></button>
          </>
        ) : null}
      </div>
      {many ? (
        // Its place is kept from the start: nothing below moves when it comes.
        <ul className="hidden min-h-16 flex-wrap gap-2 md:flex">
          {wide ? pictures.map((picture, index) => (
            <li key={picture.id}>
              <button type="button" aria-label={picture.alt} aria-current={index === shown} onClick={() => show(index)} className={`h-16 w-16 overflow-hidden rounded-card border bg-white p-1 ${index === shown ? "border-highland ring-1 ring-highland" : "border-line"}`}>
                {/* eslint-disable-next-line @next/next/no-img-element -- a thumbnail within 320 px and 30 KB (D-062) */}
                <img src={picture.thumb} alt="" width={64} height={64} loading="lazy" className="h-full w-full object-contain" />
              </button>
            </li>
          )) : null}
        </ul>
      ) : null}
    </section>
  );
}
