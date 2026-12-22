import type { ReactNode } from "react";

import type { Shape } from "@/lib/opening";
import { PRODUCT_GRID, RESULTS_GRID } from "@/lib/ui";

const CARDS = Array.from({ length: 6 }, (_, index) => index);
const ROWS = CARDS.slice(0, 4);

const Cards = ({ columns }: { columns: string }) => (
  <div className={columns}>
    {CARDS.map((card) => (
      <div key={card} className="space-y-2">
        <div className="skeleton aspect-square" />
        <div className="skeleton h-4" />
        <div className="skeleton h-5 w-2/3" />
      </div>
    ))}
  </div>
);

const Page = ({ shape, children, wide = true }: { shape: Shape; children: ReactNode; wide?: boolean }) => (
  <div data-page={shape} aria-hidden="true" className={`mx-auto space-y-4 px-4 ${wide ? "max-w-6xl" : "max-w-3xl"}`}>{children}</div>
);

const PLACE = {
  shop: "pt-32 md:pt-24",
  /** Under a lower bar, and from a tablet on beside the centre's screens. */
  seller: "pt-20 md:left-[14.5rem] md:pt-24 md:pr-4 md:*:mx-0 md:*:px-0 lg:left-[max(17rem,50%-19rem)]",
} as const;

/** The placeholders behind `Opening`: each has the outline of the page that is
 * coming, on a phone and on a wide screen. Drawn once in the layout of the
 * shop and of the seller centre, hidden until a page is asked for. */
export function OpeningScreen({ label, place = "shop" }: { label: string; place?: keyof typeof PLACE }) {
  return (
    <div className={`opening fixed inset-0 z-10 overflow-hidden bg-white ${PLACE[place]}`}>
      <p role="status" className="sr-only">{label}</p>
      <Page shape="list">
        <div className="skeleton h-28 md:h-52" />
        <div className="skeleton h-6 w-40" />
        <Cards columns={PRODUCT_GRID} />
      </Page>
      <Page shape="results">
        <div className="skeleton h-4 w-40" />
        <div className="skeleton h-7 w-2/3 max-w-sm" />
        <div className="lg:grid lg:grid-cols-[15rem_1fr] lg:gap-8">
          <div className="skeleton h-120 max-lg:hidden" />
          <div className="space-y-4">
            <div className="skeleton h-12 w-40 lg:hidden" />
            <Cards columns={RESULTS_GRID} />
          </div>
        </div>
      </Page>
      <Page shape="product">
        <div className="skeleton h-4 w-32" />
        <div className="grid gap-4 lg:grid-cols-2 lg:gap-8">
          <div className="skeleton aspect-square max-h-104 w-full" />
          <div className="space-y-3 lg:pt-4">
            <div className="skeleton h-7" />
            <div className="skeleton h-9 w-1/2" />
            <div className="skeleton h-4 w-2/3" />
            <div className="skeleton h-12" />
          </div>
        </div>
      </Page>
      <Page shape="rows" wide={false}>
        <div className="skeleton h-7 w-1/2 max-w-xs" />
        {ROWS.map((row) => <div key={row} className="skeleton h-24" />)}
      </Page>
    </div>
  );
}
