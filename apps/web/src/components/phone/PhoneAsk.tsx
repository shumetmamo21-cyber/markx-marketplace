import type { components } from "@/lib/api/schema";
import type { Messages } from "@/lib/i18n";
import { BUTTON, HEADING } from "@/lib/ui";

import { Note } from "../Note";

/** The question whether news may come to this phone (D-203), as the server writes it: `PhoneLate` does
 * the rest. `by`: how news reach this person now. */
export function PhoneAsk({ who, by, t: { phone: p } }: { who: "buyer" | "shop"; by: components["schemas"]["NewsOut"]["by"]; t: Pick<Messages, "phone"> }) {
  return (
    <Note role="region" tone="ask" aria-labelledby="on-this-phone" className="space-y-3" data-on-this-phone="off">
      <h2 id="on-this-phone" className={HEADING}>{p.title}</h2>
      <p>{p[who]}</p>
      {by === "telegram" ? <p className="text-sm">{who === "shop" ? p.telegramShop : p.telegramFirst}</p> : null}
      <button type="button" className={BUTTON}>{p.yes}</button>
    </Note>
  );
}
