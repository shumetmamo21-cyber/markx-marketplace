import type { Messages } from "@/lib/i18n";

import { Note } from "./Note";

type Words = Messages["digital"];

/** How a digital order works (D-115), as the shop does it: the buyer orders,
 * the shop accepts, the buyer pays the shop directly, the shop records the
 * payment and MarkX releases the item at once. */
export function DigitalSteps({ t }: { t: Pick<Words, "howTitle" | "how0" | "how1" | "how2" | "how3" | "how4"> }) {
  return (
    <Note tone="good" as="section" aria-label={t.howTitle} className="space-y-2 text-sm">
      <h3 className="font-bold">{t.howTitle}</h3>
      <ol className="list-decimal space-y-1 pl-5">
        <li>{t.how0}</li>
        <li>{t.how1}</li>
        <li>{t.how2}</li>
        <li>{t.how3}</li>
        <li>{t.how4}</li>
      </ol>
    </Note>
  );
}

/** The same, as the buyer does it, before ordering: on the product page and
 * in the cart. Checkout repeats it in the order notice. */
export function DigitalBuyerSteps({ t }: { t: Words }) {
  return (
    <Note tone="good" as="section" aria-label={t.buyerHowTitle} className="space-y-2 text-sm">
      <h3 className="font-bold">{t.buyerHowTitle}</h3>
      <ol className="list-decimal space-y-1 pl-5">
        <li>{t.buyer1}</li>
        <li>{t.buyer2}</li>
        <li>{t.buyer3}</li>
      </ol>
    </Note>
  );
}
