"use client";

import { useEffect, useRef } from "react";

/** Inside the chosen one of a row that is swiped on a phone (D-124): swipes
 * the row so far that it stands in the middle. Only the row moves, never the
 * page. Without a script the row begins at its first. */
export function BringIntoView() {
  const mark = useRef<HTMLSpanElement>(null);
  useEffect(() => {
    const chosen = mark.current?.closest("li");
    const row = chosen?.parentElement;
    if (!chosen || !row) return;
    const [at, of] = [chosen.getBoundingClientRect(), row.getBoundingClientRect()];
    row.scrollLeft += at.left + at.width / 2 - (of.left + of.width / 2);
  }, []);
  return <span ref={mark} hidden />;
}
