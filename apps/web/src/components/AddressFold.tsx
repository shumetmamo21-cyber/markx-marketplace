"use client";

import { type ComponentProps, useEffect, useRef } from "react";

import { NETWORK_FAILED } from "@/lib/api/browser";
import { CARD } from "@/lib/ui";

import { FoldTitle } from "./Fold";
import type { NewAddress } from "./NewAddress";
import { useSay } from "./Notices";
import { ProblemNotice } from "./Resilience";
import { useLater } from "./useLater";

/** "Add an address" on the account page: the form comes when it is opened, because the page is nearly
 * full (D-180). `open`: there is no address yet. */
export function AddressFold({ title, open, ...form }: { title: string; open: boolean } & ComponentProps<typeof NewAddress>) {
  const { later, failed, bring } = useLater(false);
  const say = useSay();
  const fold = useRef<HTMLDetailsElement>(null);
  const opened = () => {
    if (fold.current?.open) void bring();
  };
  // Open from the start, or opened before the scripts had come.
  useEffect(() => {
    if (fold.current?.open) void bring();
  }, [bring]);
  return (
    <details ref={fold} open={open} onToggle={opened} className={`${CARD} px-4 pb-4 pt-2`}>
      <FoldTitle>{title}</FoldTitle>
      {later ? <later.NewAddress {...form} say={say} /> : failed ? <ProblemNotice code={NETWORK_FAILED} retry={() => void bring()} /> : <p role="status" className="text-sm text-slate">{form.t.town.loading}</p>}
    </details>
  );
}
