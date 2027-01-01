"use client";

import { useEffect, useLayoutEffect } from "react";

import { awake, wake } from "@/lib/early-awake";

/** What was typed and pressed before this page could answer is taken in now (D-136). */
export function EarlyPress() {
  useLayoutEffect(() => wake(window), []);
  useEffect(() => {
    // After the effects of everything else on the page.
    const id = setTimeout(() => awake(window, () => import("@/lib/early-wake")), 0);
    return () => clearTimeout(id);
  }, []);
  return null;
}
