"use client";

import { useEffect, useRef } from "react";

/** What an action has led to, said where its button stood (D-124). The place
 * of the keyboard and of a screen reader, which went away with the button,
 * moves here, so that the words are read out; not away from someone who is
 * typing in another form by now. */
export function DoneLine({ words, className = "font-semibold text-highland" }: { words: string; className?: string }) {
  const line = useRef<HTMLParagraphElement>(null);
  useEffect(() => {
    const at = document.activeElement;
    if (at?.matches("input, select, textarea") && !at.closest("form")?.contains(line.current)) return;
    line.current?.focus();
  }, [words]);
  return <p ref={line} tabIndex={-1} role="status" className={className}>{words}</p>;
}
