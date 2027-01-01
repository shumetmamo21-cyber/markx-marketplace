"use client";

import { useState } from "react";

import { useActing } from "@/lib/acting";
import { browserApi, errorCode } from "@/lib/api/browser";
import type { components } from "@/lib/api/schema";
import { apiErrorText, fill, listed, type Messages } from "@/lib/i18n";
import type { ListingErrors } from "@/lib/listing-errors";
import { NO_SIZES, type Sizes, sizesOf, sizesRequest } from "@/lib/sizes";
import { BUTTON, BUTTON_QUIET, CARD, FIELD, HEADING } from "@/lib/ui";

import { DoneLine } from "../DoneLine";
import { ProblemNotice } from "../Resilience";
import { SizeCounts } from "./SizeCounts";
import { SizesField } from "./SizesField";

type Listing = components["schemas"]["SellerListingDetailOut"];

// The sizes and colours of a product that is there (D-209): how many of each, in a few presses; which ones
// it comes in, also for a product that had none; and back to one kind again.
export function SizesEditor({ lang, sellerId, listing, t }: { lang: "am" | "en"; sellerId: string; listing: Listing; t: Pick<Messages, "sizes"> & { apiErrors: ListingErrors } }) {
  const s = t.sizes;
  const choices = listing.choices ?? [];
  const madeToOrder = listing.made_to_order_days !== null;
  const [open, setOpen] = useState(false);
  const [done, setDone] = useState(0);
  const cameBack = (listing.came_back ?? []).map((one) => (one.label ? fill(s.countAndWhich, { count: one.pieces, which: one.label }) : fill(s.before, { count: one.pieces })));
  return (
    <section aria-labelledby="listing-sizes" className={`${CARD} space-y-3 p-4`}>
      <h2 id="listing-sizes" className={HEADING}>{s.title}</h2>
      {done ? <DoneLine key={done} words={s.saved} /> : null}
      {cameBack.length ? <p data-came-back="" className="rounded-card bg-mint p-3 font-semibold">{fill(s.cameBack, { which: listed(cameBack, lang) })}</p> : null}
      {!choices.length ? <p className="text-sm text-slate">{s.none}</p>
        : madeToOrder ? <p className="font-semibold">{listed(choices.map((one) => one.label), lang)}</p>
        : <SizeCounts lang={lang} sellerId={sellerId} productId={listing.product_id} choices={choices} t={t} />}
      {open ? (
        // Drawn anew for what the product comes in now.
        <Change
          lang={lang}
          sellerId={sellerId}
          listing={listing}
          t={t}
          onDone={() => {
            setOpen(false);
            setDone((count) => count + 1);
          }}
        />
      ) : <button type="button" onClick={() => setOpen(true)} className={BUTTON_QUIET}>{choices.length ? s.change : s.give}</button>}
    </section>
  );
}

function Change({ lang, sellerId, listing, t, onDone }: { lang: "am" | "en"; sellerId: string; listing: Listing; t: Pick<Messages, "sizes"> & { apiErrors: ListingErrors }; onDone: () => void }) {
  const s = t.sizes;
  const madeToOrder = listing.made_to_order_days !== null;
  const had = Boolean(listing.choices?.length);
  const [began] = useState<Sizes>(() => (had ? sizesOf(listing) : { ...NO_SIZES, on: true }));
  const [sizes, setSizes] = useState(began);
  const [one, setOne] = useState("");
  const [problem, setProblem] = useState("");
  const { busy, act } = useActing();
  const save = () => act(async () => {
    setProblem("");
    const asked = sizesRequest(sizes, madeToOrder);
    // A number that nobody has touched is not sent: a pair may have been sold since the page came.
    const choices = asked.choices.map((choice) => {
      const key = choice.words.join("\u001f");
      return had && key in began.counts && began.counts[key] === sizes.counts[key] ? { ...choice, quantity: null } : choice;
    });
    const { error } = await browserApi.PUT("/api/v1/seller/{seller_id}/listings/{product_id}/choices", {
      params: { path: { seller_id: sellerId, product_id: listing.product_id }, query: { lang } },
      body: { differs_in: asked.differs_in, choices, quantity: sizes.on || madeToOrder ? null : Number(one), price_santim: null },
    });
    if (error) setProblem(errorCode(error));
    else onDone();
    return !error;
  });
  return (
    <form
      className="space-y-3 border-t border-line pt-3"
      onSubmit={(event) => {
        event.preventDefault();
        void save();
      }}
    >
      <p className="text-sm text-slate">{s.changeLead}</p>
      <SizesField value={sizes} onChange={setSizes} madeToOrder={madeToOrder} t={s} price={t.apiErrors} />
      {sizes.on || madeToOrder ? null : (
        <label className="block space-y-1"><span className="text-sm font-semibold">{s.oneCount}</span><input type="number" required min={0} step={1} inputMode="numeric" value={one} onChange={(event) => setOne(event.target.value)} className={FIELD} /></label>
      )}
      <button type="submit" disabled={busy || (!had && !sizes.on)} className={BUTTON}>{s.save}</button>
      {problem ? <ProblemNotice code={problem} text={problem === "stock_below_reserved" ? s.keptMore : apiErrorText(t, problem)} retry="submit" busy={busy} /> : null}
    </form>
  );
}
