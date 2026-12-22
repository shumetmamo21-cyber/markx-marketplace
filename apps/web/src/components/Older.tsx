import { BUTTON_QUIET } from "@/lib/ui";

import { PageLink } from "./PageLink";

/** Under one page of a long list (`list` names it): on to the older ones, and
 * from there back to the newest (D-124). */
export function Older({ list, newest, older, words }: { list: string; newest: string | null; older: string | null; words: { newest: string; older: string } }) {
  if (!newest && !older) return null;
  return (
    <nav aria-label={list} className="flex flex-wrap justify-center gap-3">
      {newest ? <PageLink href={newest} className={BUTTON_QUIET}>{words.newest}</PageLink> : null}
      {older ? <PageLink href={older} className={BUTTON_QUIET}>{words.older}</PageLink> : null}
    </nav>
  );
}
