"use client";

import type { ReactNode } from "react";

import { browserApi } from "@/lib/api/browser";

/** The shop's sign on its own page (S-10): once it is saved or sent from here, the step
 * "your sign" is done (D-147). What the links and buttons do is not touched. */
export function SignTaken({ sellerId, children }: { sellerId: string; children: ReactNode }) {
  return (
    <div
      onClickCapture={(event) => {
        if (!(event.target as Element).closest("a, button")) return;
        void browserApi.POST("/api/v1/seller/{seller_id}/first-steps", { params: { path: { seller_id: sellerId } }, body: { what: "sign_taken" } });
      }}
    >
      {children}
    </div>
  );
}
