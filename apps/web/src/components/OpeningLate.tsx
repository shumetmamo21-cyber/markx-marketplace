"use client";

import { type ComponentProps, type ComponentType, useEffect, useState } from "react";

import type { OpeningLine } from "./OpeningLine";

type Props = ComponentProps<typeof OpeningLine>;

/** The same line at the last step of a checkout, whose page stands at the limit of what it may
 * weigh: the days and the clock come only then. Until they have, or when the line breaks off just
 * now, it says the short of it. */
export function OpeningLate(props: Props) {
  const [Line, setLine] = useState<ComponentType<Props> | null>(null);
  useEffect(() => {
    let there = true;
    import("./OpeningLine").then(({ OpeningLine: line }) => there && setLine(() => line), () => {});
    return () => {
      there = false;
    };
  }, []);
  const { opening, t } = props;
  if (!opening) return null;
  if (Line) return <Line {...props} />;
  return <p className={`text-sm font-semibold ${opening.state === "open" ? "text-highland" : "text-clay"}`}>{opening.state === "open" ? t.open : opening.state === "away" ? t.awayNoDay : t.closed}</p>;
}
