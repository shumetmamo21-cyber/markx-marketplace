"use client";

import { useEffect } from "react";

import { pressEarly } from "@/lib/early-press";

/** What was pressed before this page could answer is done now (D-136). */
export function EarlyPress() {
  useEffect(() => {
    // After the effects of everything else on the page.
    const id = setTimeout(() => pressEarly(window), 0);
    return () => clearTimeout(id);
  }, []);
  return null;
}
