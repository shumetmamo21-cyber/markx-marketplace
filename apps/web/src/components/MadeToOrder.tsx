import { fill } from "@/lib/i18n";

/** An ordered item made to order (D-114): the days the shop said it needs,
 * and the buyer's note, as they were when the order was placed. Nothing for
 * an item sold from stock. */
export function MadeToOrderLine({ days, note, words }: { days?: number | null; note?: string | null; words: { madeToOrder: string; note: string } }) {
  if (days == null && !note) return null;
  return (
    <>
      {days != null ? <span className="block text-pine">{fill(words.madeToOrder, { days })}</span> : null}
      {note ? <span className="block whitespace-pre-line text-slate">{fill(words.note, { note })}</span> : null}
    </>
  );
}
