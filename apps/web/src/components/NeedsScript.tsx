import { Note } from "./Note";

/** What a browser without JavaScript is told where a page cannot work without
 * it (D-124): the cart, checkout and the buttons of an order. */
export function NeedsScript({ words }: { words: string }) {
  return (
    <noscript>
      <Note tone="problem"><p className="font-semibold">{words}</p></Note>
    </noscript>
  );
}
