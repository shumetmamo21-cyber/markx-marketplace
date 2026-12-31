import "server-only";

import { BRAND } from "../brand";
import { getMessages } from "../messages";
import { COLOURS } from "../theme";
import { gone } from "./gone";
import { KEPT_CODES_DAYS, KEPT_KEY, MINE_KEY } from "./names";
import { releaseName } from "./server";
import { type Given, off, worker, type Words } from "./worker";

// The programs of a phone as they are sent (D-203): text that runs by itself, with the words in both
// languages in it.

/** Never kept on the way: a phone has the newest one as soon as it asks. */
export const PROGRAM = { headers: { "Content-Type": "text/javascript; charset=utf-8", "Cache-Control": "no-cache, no-store, must-revalidate" } };

const STYLE = `body{margin:0;font:1rem/1.5 system-ui,"Noto Sans","Noto Sans Ethiopic",sans-serif;color:${COLOURS.ink};background:${COLOURS.paper}}header{background:${COLOURS.pine};color:${COLOURS.paper};padding:14px 16px;font-weight:800;font-size:1.25rem}main{max-width:36rem;margin:0 auto;padding:20px 16px}h1{font-size:1.5rem;line-height:1.3;margin:0 0 8px}h2{font-size:1.15rem;margin:0 0 8px}section,.note{border:1px solid ${COLOURS.line};border-radius:12px;padding:14px;margin:0 0 14px}.note{background:${COLOURS.mint}}.b{font-weight:700;margin-bottom:0}.code{font-size:2.4rem;font-weight:800;letter-spacing:.3em;text-align:center;margin:4px 0;font-variant-numeric:tabular-nums;overflow-wrap:anywhere}a{color:${COLOURS.highland};font-weight:600;display:inline-block;padding:10px 0}hr{border:0;border-top:1px solid ${COLOURS.line};margin:18px 0}ul{padding-left:20px}button{font:inherit;font-weight:700;min-height:48px;padding:10px 20px;border-radius:12px;border:1px solid ${COLOURS.highland};background:${COLOURS.highland};color:${COLOURS.paper};width:100%}a:focus-visible,button:focus-visible{outline:3px solid ${COLOURS.pine};outline-offset:3px}`;

/** What a page runs when its network goes, or when there is a new version (`gone.ts`). */
export async function goneProgram(): Promise<string> {
  const [am, en] = await Promise.all([getMessages("am"), getMessages("en")]);
  const bar = ({ phone: p }: typeof am) => ({ gone: p.gone, back: p.back });
  return `(${gone.toString()})(window,document,${JSON.stringify({ am: bar(am), en: bar(en) })},${JSON.stringify({ ink: COLOURS.ink, mint: COLOURS.mint, line: COLOURS.line })})`;
}

/** The phone's own program; or, switched off, the one that takes it away. */
export async function phoneProgram(on: boolean): Promise<string> {
  if (!on) return `(${off.toString()})(self,${JSON.stringify([MINE_KEY, KEPT_KEY])})`;
  const [am, en] = await Promise.all([getMessages("am"), getMessages("en")]);
  const words = ({ phone: p, orders: o, errors }: typeof am): Words => ({
    title: p.goneTitle, lead: p.goneLead, again: errors.tryAgain, orders: p.goneOrders, order: o.code, asOf: p.goneAsOf, handover: o.handoverTitle, warning: o.handoverWarning,
  });
  const given: Given = {
    release: releaseName(), brand: BRAND, mine: MINE_KEY, kept: KEPT_KEY, days: KEPT_CODES_DAYS,
    words: { am: words(am), en: words(en) }, gone: await goneProgram(), style: STYLE,
  };
  return `(${worker.toString()})(self,${JSON.stringify(given)})`;
}
