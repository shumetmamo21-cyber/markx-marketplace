import type { ComponentProps } from "react";

const LOOKS = {
  /** Something to know. */
  plain: "border-line bg-mint",
  /** Good news, or something to keep. */
  good: "border-highland bg-mint",
  /** Something to do here. */
  ask: "border-highland bg-white shadow-card",
  /** Something that went wrong or ends something. */
  problem: "border-clay bg-white",
} as const;

/** A few words that stand apart from the page around them (D-124), with the
 * measures of a card. `strong`: the one that matters most here now. */
export function Note({ tone = "plain", strong = false, as: Box = "div", className = "", ...rest }: { tone?: keyof typeof LOOKS; strong?: boolean; as?: "div" | "section" } & ComponentProps<"div">) {
  return <Box className={`rounded-card p-4 ${strong ? "border-2" : "border"} ${LOOKS[tone]} ${className}`} {...rest} />;
}
