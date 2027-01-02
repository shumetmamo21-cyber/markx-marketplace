"use client";

import { type ComponentProps, useState } from "react";

import { AddToCart } from "./AddToCart";
import { type Count, HowMany } from "./HowMany";

/** "Add to cart" where the buyer says how many (D-215): on the page of a product. In a file of its own: the
 * page of an order, which has the button alone, has no room for the rest. `santim`: what one costs. */
export function BuyMany({ count, santim, ...buy }: Omit<ComponentProps<typeof AddToCart>, "quantity" | "above"> & { count: Count; santim: number }) {
  const [many, setMany] = useState(1);
  return <AddToCart {...buy} quantity={many} above={<HowMany count={count} offerId={buy.offerId} santim={santim} value={many} onPick={setMany} />} />;
}
