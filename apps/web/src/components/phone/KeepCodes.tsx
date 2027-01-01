"use client";

import { useEffect } from "react";

import { KEPT_KEY, type KeptOrder, MINE_KEY } from "@/lib/phone/names";

/** The code for the door stays on the phone, so that it can be seen at the door where there is no
 * network (D-203, `lib/phone/worker.ts`). Only that, the shop and how the order stands: no name, no
 * number and no place. `mine`: of somebody who is signed in, and then it goes when they sign out. When
 * the page shows no code any more, the phone keeps none. */
export function KeepCodes({ mine, order }: { mine: boolean; order: Omit<KeptOrder, "at"> }) {
  const said = JSON.stringify(order);
  useEffect(() => {
    if (!("caches" in window) || !navigator.serviceWorker) return;
    const path = location.pathname + location.search;
    const read = JSON.parse(said) as Omit<KeptOrder, "at">;
    void (async () => {
      const box = await caches.open(mine ? MINE_KEY : KEPT_KEY);
      if (read.parts.length) await box.put(path, new Response(JSON.stringify({ ...read, at: Date.now() })));
      else await box.delete(path);
    })().catch(() => undefined);
  }, [mine, said]);
  return null;
}
