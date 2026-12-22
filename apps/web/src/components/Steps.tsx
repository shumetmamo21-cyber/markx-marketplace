import { CHECK } from "@/lib/icons";
import type { StepState } from "@/lib/order-progress";

import { Icon } from "./Icon";

export type Step = { id: string; name: string; state: StepState; note?: string | null };

const POINTS: Record<StepState, string> = {
  done: "border-highland bg-highland text-white",
  now: "border-highland bg-mint text-pine",
  next: "border-line bg-white text-slate",
};

/** Side by side from the width their names need: a little for checkout's
 * four short ones, more for an order's five. */
const ROOM = {
  checkout: {
    list: "@min-[13rem]:flex",
    item: "@min-[13rem]:flex-1 @min-[13rem]:flex-col @min-[13rem]:items-center @min-[13rem]:gap-1 @min-[13rem]:pb-0 @min-[13rem]:text-center",
    line: "@min-[13rem]:left-1/2 @min-[13rem]:top-3.5 @min-[13rem]:h-0.5 @min-[13rem]:w-full @min-[13rem]:translate-x-0",
    name: "@min-[13rem]:pt-0 @min-[13rem]:text-xs @xl:text-sm",
  },
  order: {
    list: "@min-[18rem]:flex",
    item: "@min-[18rem]:flex-1 @min-[18rem]:flex-col @min-[18rem]:items-center @min-[18rem]:gap-1 @min-[18rem]:pb-0 @min-[18rem]:text-center",
    line: "@min-[18rem]:left-1/2 @min-[18rem]:top-3.5 @min-[18rem]:h-0.5 @min-[18rem]:w-full @min-[18rem]:translate-x-0",
    name: "@min-[18rem]:pt-0 @min-[18rem]:text-xs @xl:px-1 @xl:text-sm",
  },
} as const;

/** Steps joined by a line (D-124): those of checkout, and those of an order
 * with the time of each. They stand side by side where there is room for
 * their names, as on a phone, and one under the other where there is not, as
 * with very large letters: the room decides (`@container`), not the screen. A
 * row too narrow for every time says the time of the step it stands at, under
 * the row. A done step has a tick, the one it stands at is ringed in green,
 * and a screen reader hears both, and every time. */
export function Steps({ of, label, steps, done }: { of: keyof typeof ROOM; label: string; steps: Step[]; done: string }) {
  const now = steps.findIndex((step) => step.state === "now");
  const room = ROOM[of];
  const reached = steps[now < 0 ? steps.length - 1 : now];
  return (
    <div className="@container">
      <ol aria-label={label} className={room.list}>
        {steps.map((step, index) => (
          <li key={step.id} aria-current={index === now ? "step" : undefined} className={`relative flex min-w-0 gap-3 pb-4 last:pb-0 ${room.item}`}>
            {index < steps.length - 1 ? <span aria-hidden="true" className={`absolute left-3.5 top-0 h-full w-0.5 -translate-x-1/2 ${room.line} ${step.state === "done" ? "bg-highland" : "bg-line"}`} /> : null}
            <div aria-hidden="true" className={`relative grid h-7 w-7 shrink-0 place-items-center rounded-full border-2 text-xs font-bold ${POINTS[step.state]}`}>
              {step.state === "done" ? <Icon d={CHECK} className="h-4 w-4" /> : index + 1}
            </div>
            <span className={`min-w-0 pt-0.5 text-sm ${room.name} ${step.state === "next" ? "text-slate" : "font-semibold"}`}>
              {step.name}
              {step.state === "done" ? <span className="sr-only"> ({done})</span> : null}
              {step.note ? <span className="block text-sm font-normal text-slate @min-[18rem]:sr-only @xl:not-sr-only">{step.note}</span> : null}
            </span>
          </li>
        ))}
      </ol>
      {reached?.note ? (
        <p aria-hidden="true" className="mt-2 hidden text-center text-sm @min-[18rem]:block @xl:hidden">
          <span className="font-semibold">{reached.name}</span> · {reached.note}
        </p>
      ) : null}
    </div>
  );
}
