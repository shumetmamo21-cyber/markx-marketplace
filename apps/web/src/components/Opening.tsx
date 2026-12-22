"use client";

import { useLinkStatus } from "next/link";
import { useEffect } from "react";

import type { Shape } from "@/lib/opening";

/** While `pending`, the screen shows the shape of the page that is on its way
 * (`OpeningScreen`) instead of standing still (D-123). Pages are not streamed
 * in pieces instead, because a page that turns out not to exist must still
 * answer 404. */
export function useOpening(pending: boolean, page: Shape) {
  useEffect(() => {
    if (!pending) return;
    const root = document.documentElement;
    root.dataset.opening = page;
    return () => {
      delete root.dataset.opening;
    };
  }, [pending, page]);
}

/** The same, inside a link: from the tap until its page is there. */
export function Opening({ page }: { page: Shape }) {
  useOpening(useLinkStatus().pending, page);
  return null;
}
