"use client";

import { useRouter } from "next/navigation";
import { useEffect, useRef, useState, useSyncExternalStore, useTransition } from "react";

/** How long a page, or a part of it, that has just changed takes no new action. */
export const PAUSE_MS = 1_000;
/** The longest it waits for a page that does not come. */
const GIVE_UP_MS = 15_000;

let settling = false;
let timer: ReturnType<typeof setTimeout> | undefined;
const buttons = new Set<() => void>();
function settle(value: boolean) {
  settling = value;
  for (const tell of buttons) tell();
}
function settledIn(ms: number) {
  clearTimeout(timer);
  timer = setTimeout(() => settle(false), ms);
}
function subscribe(tell: () => void) {
  buttons.add(tell);
  return () => void buttons.delete(tell);
}

/** The way back for someone who goes by keyboard or by ear. A button is
 * switched off while it works, and may be gone afterwards; the browser then
 * forgets where they were. They are put back on it, or, where it is gone or
 * folded away, on the heading of its part of the page. Whoever has moved on
 * is left alone. */
function wayBack(): (() => void) | null {
  const at = document.activeElement;
  if (!(at instanceof HTMLElement) || at === document.body) return null;
  const parts = [at.closest("section"), at.closest("main")];
  return () => {
    if (document.activeElement && document.activeElement !== document.body) return;
    if (at.isConnected) at.focus({ preventScroll: true });
    if (document.activeElement === at) return;
    // The nearest part that has one: a card may have none of its own (D-127).
    const heading = parts.map((part) => (part?.isConnected ? part.querySelector<HTMLElement>("h1, h2, h3") : null)).find(Boolean);
    if (!heading) return;
    heading.tabIndex = -1;
    heading.focus({ preventScroll: true });
  };
}

/** False for the first moment of what has just come onto the page: it stands
 * where something else stood, and a second tap was meant for that. */
export function useStill(): boolean {
  const [still, setStill] = useState(false);
  useEffect(() => {
    const later = setTimeout(() => setStill(true), PAUSE_MS);
    return () => clearTimeout(later);
  }, []);
  return still;
}

/** One action at a time (D-124). `act` runs one, which answers whether it was
 * done; then the page is read again (not where `reads` is false: what changed
 * stands in the component itself). `busy` is true for every button of the page
 * that uses this, from the tap until the page has come and a second longer:
 * another action, or the next one of a list, may now stand where the finger
 * is, and a second tap was meant for the first. `coming`: this part of the
 * page still waits for it. */
export function useActing({ reads = true }: { reads?: boolean } = {}): { busy: boolean; coming: boolean; act: (run: () => Promise<boolean>) => Promise<void> } {
  const router = useRouter();
  const [sending, setSending] = useState(false);
  const [coming, start] = useTransition();
  const resting = useSyncExternalStore(subscribe, () => settling, () => false);
  const back = useRef<(() => void) | null>(null);
  // Whether this part of the page is still there when the answer comes.
  const here = useRef(false);
  useEffect(() => {
    here.current = true;
    return () => {
      here.current = false;
    };
  }, []);
  const busy = sending || resting;
  useEffect(() => {
    if (!coming) return;
    // The page has come, or this part of it went away with the old one.
    return () => settledIn(PAUSE_MS);
  }, [coming]);
  useEffect(() => {
    if (!busy) return;
    return () => {
      // Also when this part of the page is gone.
      back.current?.();
      back.current = null;
    };
  }, [busy]);
  return {
    busy,
    coming,
    act: async (run) => {
      back.current = wayBack();
      setSending(true);
      let done = false;
      try {
        done = await run();
      } finally {
        setSending(false);
      }
      if (!done) return;
      settle(true);
      // Someone who has gone on to another page waits for nothing there.
      settledIn(reads && here.current ? GIVE_UP_MS : PAUSE_MS);
      if (reads) start(() => router.refresh());
    },
  };
}
