"use client";

import { createContext, type ReactNode, useContext, useState } from "react";

import { DoneLine } from "./DoneLine";

// Where the words of an action stand that takes its own form off the page
// (D-104, D-124): an item just rated is not offered for rating any more, an
// address just removed is gone, and words kept inside went away with it. The
// holder around the list says them above it, so they stay and are read.
// `plain`: not a success, only how things stand now (D-128).
type Say = (words: string, plain?: boolean) => void;
const Say = createContext<Say | null>(null);

/** `head`: what stands above the words, such as the heading. */
export function Notices({ head, children }: { head?: ReactNode; children?: ReactNode }) {
  const [said, setSaid] = useState({ words: "", plain: false });
  const [say] = useState<Say>(() => (words: string, plain?: boolean) => setSaid({ words, plain: plain === true }));
  return (
    <Say.Provider value={say}>
      {head}
      {said.words ? <DoneLine words={said.words} className={said.plain ? "font-semibold" : undefined} /> : null}
      {children}
    </Say.Provider>
  );
}

/** Says `words` above the list this stands in; "" takes the last ones away.
 * Null where there is no holder. */
export function useSay(): Say | null {
  return useContext(Say);
}
