import type { ReactNode } from "react";

import type { Messages } from "@/lib/i18n";
import { statusLabel } from "@/lib/labels";
import { type StatusTone, statusTone } from "@/lib/order-progress";

const LOOKS: Record<StatusTone | "plain", string> = {
  waiting: "border-highland bg-white text-pine",
  moving: "border-mint bg-mint text-pine",
  good: "border-highland bg-highland text-white",
  ended: "border-line bg-white text-slate",
  problem: "border-clay bg-white text-clay",
  plain: "border-line bg-white",
};

/** Where something stands, in words on a small pill (D-124). The colour only
 * repeats what the words say. */
export function Mark({ tone = "plain", children }: { tone?: keyof typeof LOOKS; children: ReactNode }) {
  return <span className={`max-w-full rounded-full border px-3 py-1 text-sm font-semibold ${LOOKS[tone]}`}>{children}</span>;
}

/** Where an order is, for its buyer. `delivery`: how it reaches them. */
export function StatusBadge({ status, delivery, t }: { status: string; delivery?: string; t: Messages }) {
  return <Mark tone={statusTone(status)}>{statusLabel(t, status, delivery)}</Mark>;
}

/** The same for its shop: what waits for the shop is the loudest, and what is
 * over the quietest. */
export function ShopStatusBadge({ status, delivery, t }: { status: string; delivery: string; t: Messages }) {
  const waits = status === "placed";
  const tone = { placed: "good", delivered: "moving", completed: "ended" } as const;
  return <Mark tone={tone[status as keyof typeof tone] ?? statusTone(status)}>{waits ? t.seller.waitsForYou : statusLabel(t, status, delivery)}</Mark>;
}
