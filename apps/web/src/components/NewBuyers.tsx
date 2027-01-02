import { fill, type Locale, type Messages } from "@/lib/i18n";
import { serverApi } from "@/lib/api/server";
import { formatPrice } from "@/lib/price";
import { LINK } from "@/lib/ui";

import { Note } from "./Note";
import { PageLink } from "./PageLink";
import type { Room } from "./RoomNotice";

/** What whoever reads this page may order (D-215), before anything is typed: so many of one offer, or what
 * is in the cart. Null: staff, or it could not be asked; then the order itself says it. */
export const roomHere = async (lang: Locale, offer?: string): Promise<Room | null> =>
  (await (await serverApi()).GET("/api/v1/checkout/room", { params: { query: { lang, offer_id: offer } } }))?.data ?? null;

/** The same where the page has no room for the button (both checkouts): the cart has it. */
export function RoomWords({ room, lang }: { room: Room | null; lang: Locale }) {
  if (!room?.words.length && !room?.confirmed) return null;
  return (
    <div data-room="">
      <Note tone={room.words.length ? "ask" : "good"} className="space-y-1 text-sm">
        {room.words.map((words) => <p key={words}>{words}</p>)}
        {room.words.length && room.confirm ? <p><PageLink href={`/${lang}/cart#confirm`} className={LINK}>{room.confirm.button}</PageLink></p> : null}
        {room.confirmed ? <p className="font-semibold text-highland">{room.confirmed}</p> : null}
      </Note>
    </div>
  );
}

export type NewLimits = { most: number; more: number };
/** The most that somebody new may order for at once (P-108-2), and once the own number is confirmed (D-215). */
export const atMostAtFirst = async (): Promise<NewLimits | null> => {
  const rules = (await (await serverApi()).GET("/api/v1/help", {}))?.data;
  return rules ? { most: rules.guest_order_at_most_santim, more: rules.confirmed_order_at_most_santim } : null;
};

/** For the shop: who can order what costs as much, or more, said where it stands (D-212). The delivery
 * counts too. */
export function NewBuyers({ santim, limits, lang, t }: { santim: number; limits: NewLimits | null; lang: Locale; t: Pick<Messages, "cart"> }) {
  if (!limits || santim < limits.most) return null;
  const words = fill(santim < limits.more ? t.cart.newBuyers : t.cart.newBuyersNever, { amount: formatPrice(limits.most, lang), more: formatPrice(limits.more, lang) });
  return <div data-above-new-buyers=""><Note><p>{words}</p></Note></div>;
}
