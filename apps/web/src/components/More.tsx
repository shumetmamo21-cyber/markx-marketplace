import type { Messages } from "@/lib/i18n";

import { ShowMore } from "./ShowMore";

/** The end of a list that goes on (D-193, `lib/more.ts`): the same address with one press more. `there`:
 * whether others follow. `list`: the id of the list. */
export function More({ path, query = {}, list, shown, many, step, there, t }: { path: string; query?: Record<string, string | undefined>; list: string; shown: number; many: number; step: number; there: boolean; t: Pick<Messages, "home"> }) {
  const next = new URLSearchParams(Object.entries(query).filter((one): one is [string, string] => Boolean(one[1])));
  next.set("more", String(many / step));
  return <ShowMore href={there ? `${path}?${next}` : null} list={list} shown={shown} t={{ showMore: t.home.showMore, showingMore: t.home.showingMore }} />;
}
