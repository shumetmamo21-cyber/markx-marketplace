"use client";

import { useEffect } from "react";

import { dropOldDrafts } from "@/lib/listing-draft";

/** What was typed for a product and never published goes after a day (D-147), whichever
 * page of the Seller centre is opened. */
export function OldDrafts() {
  useEffect(() => dropOldDrafts(), []);
  return null;
}
