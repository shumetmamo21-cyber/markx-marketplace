import { BRAND, SIGN } from "@/lib/brand";

// The sign and the name (D-196), both from the one place: until the founder has chosen a
// logo the sign is the tick alone, which says "checked" (blueprint I.3), and the name
// stands beside it in the letters of the site. The sign is green (D-113): the founder's
// green on a white page, light mint on the dark green bars. On the shop's dark green
// header all of it is white (D-118). Drawn here, borrowed from no one.

/** A name of two words stands on two lines where there is little room; so the longest
 * word says how large the letters can be beside the buttons of the smallest phone. */
export function sizeOf(name: string): string {
  const words = name.split(" ").map((word) => word.length);
  const longest = Math.max(...words);
  if (longest <= 6 && words.length === 1) return "text-xl";
  if (longest <= 9) return words.length === 1 ? "text-base wide:text-xl" : "text-sm wide:text-xl";
  return "text-xs wide:text-xl";
}

export function Wordmark({ label, onDark = false, white = false, name = BRAND }: { label: string; onDark?: boolean; white?: boolean; name?: string }) {
  const colour = white ? "currentColor" : onDark ? "var(--color-mint)" : "var(--color-highland)";
  const words = name.split(" ");
  return (
    <span className={`inline-flex items-center gap-1 font-extrabold tracking-tight ${sizeOf(name)}`}>
      <svg aria-hidden="true" viewBox="0 0 24 24" className="h-6 w-6 shrink-0" focusable="false">
        {SIGN.map(({ d, width }) => width
          ? <path key={d} d={d} fill="none" stroke={colour} strokeWidth={width} strokeLinecap="round" strokeLinejoin="round" />
          : <path key={d} d={d} fill={colour} />)}
      </svg>
      {words.length > 1
        ? <span className="flex flex-col -space-y-1.5 wide:flex-row wide:gap-1.5 wide:space-y-0">{words.map((word, at) => <span key={at}>{at ? ` ${word}` : word}</span>)}</span>
        : <span>{name}</span>}
      <span className="sr-only">, {label}</span>
    </span>
  );
}
