import type { ReactNode } from "react";

import { EMPTY_DRAWING } from "@/lib/drawings";

import { Drawing } from "./Drawing";

/** Nothing to show (D-123): never a bare line or a blank space, but a small
 * drawing, what it means in words, and the way on (`children`). `as="h1"`
 * where it is all the page has. */
export function EmptyState({ title, lead, as: Title = "p", children }: { title: string; lead?: string; as?: "p" | "h1"; children?: ReactNode }) {
  return (
    <div className="mx-auto max-w-md space-y-3 py-6 text-center">
      <Drawing shapes={EMPTY_DRAWING} viewBox="0 0 120 90" className="mx-auto h-28 max-w-full" />
      <Title className="text-lg font-bold">{title}</Title>
      {lead ? <p className="text-slate">{lead}</p> : null}
      {children ? <div className="flex flex-wrap justify-center gap-3 pt-2">{children}</div> : null}
    </div>
  );
}
