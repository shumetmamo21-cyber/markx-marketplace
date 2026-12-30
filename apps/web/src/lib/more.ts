import { one } from "./browse";

/** Lists that go on with "more" (D-193): how many rows are asked for. Each press brings `step` more, and
 * all of them stand on the page, so that nothing is missed when a row goes away between two presses. One
 * more than is shown says whether others follow. */
export function askedMore(more: string | string[] | undefined, step: number): number {
  const presses = Math.max(0, Number.parseInt(one(more), 10) || 0);
  return Math.min(Math.floor(AT_MOST / step), presses + 1) * step;
}

/** What the API gives at once at the most (`core/paging.py`), and one more is asked for. */
const AT_MOST = 19_999;
