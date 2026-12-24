"use client";

import type { ReactNode } from "react";

import { browserApi } from "@/lib/api/browser";

import { CardSaved } from "../ShareCards";

/** The shop's sign on its own page (S-10): once its QR code or a card with it is saved from
 * here, the step "your sign" is done (D-147). A link alone is no sign. */
export function SignTaken({ sellerId, children }: { sellerId: string; children: ReactNode }) {
  const taken = () => void browserApi.POST("/api/v1/seller/{seller_id}/first-steps", { params: { path: { seller_id: sellerId } }, body: { what: "sign_taken" } });
  return (
    <CardSaved value={taken}>
      <div onClickCapture={(event) => { if ((event.target as Element).closest("a[download]")) taken(); }}>{children}</div>
    </CardSaved>
  );
}
