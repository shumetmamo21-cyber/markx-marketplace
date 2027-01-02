import { EmptyState } from "@/components/EmptyState";
import { Older } from "@/components/Older";
import { PageLink } from "@/components/PageLink";
import { StatusBadge } from "@/components/StatusBadge";
import type { components } from "@/lib/api/schema";
import { formatDateTime, formatPrice } from "@/lib/format";
import { fill, listed, type Locale, type Messages } from "@/lib/i18n";
import { statusLabel } from "@/lib/labels";
import { BUTTON_QUIET, CARD, CHIP, CHIP_CHOSEN, HEADING, LINK } from "@/lib/ui";
import { howMany } from "@/lib/units";

type Orders = components["schemas"]["DeskOrdersOut"];
type Row = Orders["orders"][number];
export const SHOWS = ["needs", "on_the_way", "all", "dear_delivery"] as const;
export type Show = (typeof SHOWS)[number];

/** Why an order needs somebody, in one line. */
function why(row: Row, lang: Locale, w: Messages["desk"]): string | null {
  if (!row.reason) return null;
  if (row.buyer_got_it) return w.reason_got_it;
  const time = { unanswered: row.answer_until, not_sent: row.accepted_at, not_picked_up: row.since, not_paid: row.handed_over_at, failed: null, on_the_road: null }[row.reason];
  // One that its buyer collects is packed, and not sent.
  const words = row.reason === "not_sent" && row.delivery_method === "shop_collection" ? w.reason_not_packed : w[`reason_${row.reason}`];
  return fill(words, { time: time ? formatDateTime(time, lang) : "" });
}

/** The orders desk begins with this (D-165): what needs somebody first, what is on its way, or every
 * order. A card for each shop's part. Nothing about the buyer stands here. */
export function OrdersList({ show, before, found, lang, t }: { show: Show; before: boolean; found: Orders; lang: Locale; t: Messages }) {
  const w = t.desk;
  const at = `/${lang}/admin/orders`;
  const last = found.orders.at(-1);
  return (
    <section aria-label={w[show]} className="space-y-3" data-orders={show}>
      <nav aria-label={w.which} className="flex flex-wrap gap-x-1.5 gap-y-2">
        {SHOWS.map((one) => (
          <PageLink key={one} href={one === "needs" ? at : `${at}?show=${one}`} aria-current={one === show ? "page" : undefined} className={`${one === show ? CHIP_CHOSEN : CHIP} max-md:px-3`}>
            {w[one]}
            {one === "needs" && found.need_somebody ? <span className={`rounded-full px-1.5 py-0.5 text-xs font-bold ${one === show ? "bg-white text-pine" : "bg-mint text-pine"}`}>{found.need_somebody}</span> : null}
          </PageLink>
        ))}
      </nav>
      {show === "dear_delivery" && found.orders.length ? <p className="text-sm text-slate">{w.dearLead}</p> : null}
      {found.orders.length === 0 ? <EmptyState title={w[`none_${show}`]} lead={show === "needs" ? w.none_needsLead : undefined} /> : (
        <ul className="grid gap-3 md:grid-cols-2">
          {found.orders.map((row) => (
            <li key={row.seller_order_id} className={`${CARD} space-y-2 p-4`} data-order={row.order_code} data-reason={row.reason ?? undefined}>
              <div className="flex flex-wrap items-center justify-between gap-2">
                <h2 className={HEADING}><PageLink href={`${at}?code=${row.order_code}`} className={`${LINK} underline`}>{row.order_code}</PageLink></h2>
                <StatusBadge status={row.status} delivery={row.delivery_method} t={t} />
              </div>
              {show === "needs" ? <p className="font-semibold text-clay wrap-anywhere">{why(row, lang, w)}</p> : null}
              <p className="font-semibold wrap-anywhere">{row.store_name}</p>
              {show === "dear_delivery" ? <p className="font-semibold text-clay">{fill(w.dearLine, { goods: formatPrice(row.total_santim - row.delivery_fee_santim, lang), delivery: formatPrice(row.delivery_fee_santim, lang) })}</p> : null}
              <p className="text-sm">{row.amounts.every(({ unit }) => unit === "piece") ? (row.pieces === 1 ? w.piece : fill(w.pieces, { count: row.pieces })) : listed(row.amounts.map(({ quantity, unit }) => (unit === "piece" ? (quantity === 1 ? w.piece : fill(w.pieces, { count: quantity })) : howMany(quantity, unit, t.units))), lang)} · <span className="font-semibold">{formatPrice(row.total_santim, lang)}</span></p>
              <p className="text-sm text-slate">{fill(w.placed, { time: formatDateTime(row.placed_at, lang) })}</p>
              <p className="text-sm text-slate">{statusLabel(t, row.status, row.delivery_method)} {fill(w.since, { time: formatDateTime(row.since, lang) })}</p>
              {show === "needs" ? <a href={`tel:${row.shop_phone}`} className={`${BUTTON_QUIET} max-w-full`}><span className="min-w-0 text-center wrap-anywhere">{w.call} <bdi dir="ltr">{row.shop_phone}</bdi></span></a> : null}
            </li>
          ))}
        </ul>
      )}
      {show === "needs" && found.more ? <p className="text-sm text-slate">{fill(w.more, { count: found.need_somebody })}</p> : null}
      {show !== "needs" ? <Older list={w[show]} newest={before ? `${at}?show=${show}` : null} older={found.more && last ? `${at}?show=${show}&before=${last.seller_order_id}` : null} words={t.orders} /> : null}
    </section>
  );
}
