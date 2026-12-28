import type { components } from "@/lib/api/schema";
import type { Messages } from "@/lib/i18n";
import { HEADING, LINK } from "@/lib/ui";

import { Note } from "../Note";
import { PageLink } from "../PageLink";

/** Goods of this shop go by bus, and nobody has written where buyers pay it (D-181): each buyer would
 * read that they have to call and ask. */
export function WhereToPay({ said, base, t }: { said: components["schemas"]["ShopDeliveryOut"] | null | undefined; base: string; t: Pick<Messages, "sending"> }) {
  const byBus = (said?.other_towns !== "none" && said?.carrier === "transport") || said?.own?.carrier === "transport";
  if (!said || !byBus || said.buyers_can_pay) return null;
  return (
    <Note tone="ask" as="section" aria-labelledby="where-to-pay" className="space-y-1">
      <h2 id="where-to-pay" className={HEADING}>{t.sending.payTitle}</h2>
      <p className="text-sm">{t.sending.payLead}</p>
      <PageLink href={`${base}/buyers-pay`} className={LINK}>{t.sending.payTitle}</PageLink>
    </Note>
  );
}
