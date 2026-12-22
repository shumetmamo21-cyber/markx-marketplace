import type { ReactNode } from "react";

import { DOWN } from "@/lib/icons";

import { Icon } from "./Icon";

/** The words that open and close a part of a page (`<details>`, D-124), with
 * an arrow that turns: without one they looked like a plain heading. */
export function FoldTitle({ children, className = "" }: { children: ReactNode; className?: string }) {
  return (
    <summary className={`flex min-h-12 cursor-pointer items-center justify-between gap-2 font-semibold [&::-webkit-details-marker]:hidden ${className}`}>
      <span className="min-w-0">{children}</span>
      <Icon d={DOWN} className="h-5 w-5 transition-transform [details[open]>summary_&]:rotate-180" />
    </summary>
  );
}
