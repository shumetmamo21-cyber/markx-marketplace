"use client";

import { useEffect, useState } from "react";

import { fill } from "@/lib/i18n";
import { justDone, tellNextPage } from "@/lib/next-page";

import { DoneLine } from "./DoneLine";

/** `words` on top of the page that an action has just led to (`tellNextPage`),
 * with the name it told in the place of `{name}`; nothing when the page is
 * opened again. */
export function JustDone({ what, words, className }: { what: string; words: string; className?: string }) {
  const [name] = useState(() => justDone(what));
  useEffect(() => tellNextPage(null), []);
  return name === null ? null : <DoneLine words={fill(words, { name })} className={className} />;
}
