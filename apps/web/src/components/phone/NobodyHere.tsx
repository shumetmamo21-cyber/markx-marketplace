"use client";

import { useEffect } from "react";

import { MINE_KEY } from "@/lib/phone/names";

/** Nobody is signed in: the page that asks for it was reached from another one, whose sign-in has ended
 * since (D-203). The codes that were kept for that account go. */
export function NobodyHere() {
  useEffect(() => {
    if ("caches" in window) void caches.delete(MINE_KEY).catch(() => undefined);
  }, []);
  return null;
}
