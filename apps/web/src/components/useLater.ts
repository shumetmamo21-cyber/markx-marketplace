"use client";

import { useCallback, useEffect, useState } from "react";

type Later = typeof import("./Later");

// Once it has come it is there for the rest of the visit.
let here: Later | null = null;

export const bringLater = () => import("./Later").then((it) => (here = it));

/** Fetched beside something else that takes a moment; whoever needs it asks again. */
export const bringAlong = () => void bringLater().catch(() => undefined);

/** What the fullest pages load only once somebody needs it (`Later.tsx`). `now`: as soon as this
 * stands on the page; otherwise with `bring`, which says whether it came. */
export function useLater(now: boolean) {
  const [later, setLater] = useState(here);
  const [failed, setFailed] = useState(false);
  const bring = useCallback(
    () =>
      bringLater().then(
        (it) => {
          setFailed(false);
          setLater(it);
          return true;
        },
        () => {
          setFailed(true);
          return false;
        },
      ),
    [],
  );
  useEffect(() => {
    if (now) void bring();
  }, [now, bring]);
  return { later, failed, bring };
}
