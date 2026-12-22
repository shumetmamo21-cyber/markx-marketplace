"use client";

import { useEffect, useRef, useState } from "react";

import { countLabel, followCartCount, tellOtherTabs } from "@/lib/cart-count";
import { fill } from "@/lib/i18n";

/** What the server counted when it drew the page: a new object every time. */
export type CountedCart = { items: number };

/** The number of items in the cart, on the cart's icon (D-123). `counted` is
 * the server's number with this page; changes made since are followed. */
export function CartBadge({ counted, words }: { counted: CountedCart; words: { one: string; many: string } }) {
  const [drawn, setDrawn] = useState(counted);
  const [count, setCount] = useState(counted.items);
  if (drawn !== counted) {
    // The server drew the page again, after a sign-in or a sign-out: its number
    // holds, also when it is the one it drew before (nothing, one item added
    // since, then signed out: nothing again).
    setDrawn(counted);
    setCount(counted.items);
  }
  useEffect(() => followCartCount(setCount), []);
  const told = useRef(counted);
  useEffect(() => {
    if (told.current === counted) return;
    told.current = counted;
    tellOtherTabs(counted.items);
  }, [counted]);
  if (count < 1) return null;
  return (
    <>
      <span aria-hidden="true" data-cart-count="" className="absolute right-0 top-0.5 flex h-5 min-w-5 items-center justify-center rounded-full bg-white px-1 text-xs font-bold text-pine shadow-card">
        {countLabel(count)}
      </span>
      <span className="sr-only">{count === 1 ? words.one : fill(words.many, { count })}</span>
    </>
  );
}
