import type { ReactNode } from "react";

const SUMS = {
  /** What one shop's part comes to. */
  part: "font-bold",
  /** What everything comes to. */
  whole: "border-t border-line pt-2 text-lg font-bold",
} as const;

/** One line of a total (D-124): what it is, and the amount, its digits under
 * each other. `sum`: the sum of the lines above it. */
export function AmountLine({ label, amount, sum }: { label: string; amount: string; sum?: keyof typeof SUMS }) {
  return (
    <p className={`flex flex-wrap items-baseline justify-between gap-x-3 ${sum ? SUMS[sum] : "text-sm"}`}>
      <span className="min-w-0">{label}</span>
      <span className="price ml-auto">{amount}</span>
    </p>
  );
}

/** Words with an amount beside them, in a row that may begin with a photo or
 * a round button. Where there is no room for both (a long amount, very large
 * letters) the amount goes below, and the words keep the whole line; in a row
 * that may wrap both go below the photo. */
export function WithAmount({ amount, children }: { amount: string | null; children: ReactNode }) {
  return (
    <span className="flex min-w-0 flex-1 basis-40 flex-wrap items-center gap-x-3">
      <span className="min-w-0 flex-1 basis-24">{children}</span>
      {amount ? <span className="price ml-auto">{amount}</span> : null}
    </span>
  );
}
