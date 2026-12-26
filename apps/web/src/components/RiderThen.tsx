import type { ReactNode } from "react";

import { fill, type Messages } from "@/lib/i18n";

/** Who took the parcel, the name before the number; empty when nobody was named. */
export const riderWho = (rider: { rider_name?: string | null; rider_phone?: string | null }) => [rider.rider_name, rider.rider_phone].filter(Boolean).join(" · ");

/** In the history that the shop and staff read (D-164): with whom the parcel went out that time. */
export function RiderThen({ event, t }: { event: Parameters<typeof riderWho>[0]; t: Pick<Messages["orders"], "riderThen"> }): ReactNode {
  const who = riderWho(event);
  return who ? <span className="block wrap-anywhere text-slate">{fill(t.riderThen, { who })}</span> : null;
}
