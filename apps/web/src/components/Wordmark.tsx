import { BRAND, SIGN } from "@/lib/brand";

// The sign and the name (D-196), both from the one place: until the founder has chosen a
// logo the sign is the tick alone, which says "checked" (blueprint I.3), and the name
// stands beside it in the letters of the site. The sign is green (D-113): the founder's
// green on a white page, light mint on the dark green bars. On the shop's dark green
// header all of it is white (D-118). Drawn here, borrowed from no one.

/** How wide a word is in bold letters, as a part of their size: nearly right for every font
 * that a phone may have. */
const widthOf = (word: string) => [...word].reduce((sum, letter) => sum + (/[MWmw]/.test(letter) ? 0.93 : /[iljtfrI1]/.test(letter) ? 0.4 : /[A-Z]/.test(letter) ? 0.72 : 0.62), 0);

/** The classes for the letters, and for the way to the account beside them. The smallest phone
 * (320 pixels) has 58 pixels for the letters between the menu and the buttons, and an ordinary one
 * 98. A name that needs more gets smaller letters, and on such a phone the way to the account
 * makes room: it stands in the menu and in the bar at the bottom too. A name of two words stands on
 * two lines there, so its longer word counts. */
export function sizeOf(name: string): { letters: string; account: string } {
  const words = name.split(" ");
  const wide = Math.max(...words.map(widthOf));
  if (wide * 18 <= 60 && words.length === 1) return { letters: "text-lg min-[360px]:text-xl", account: "inline-flex" };
  if (wide * 16 <= 60) return { letters: "text-base wide:text-xl", account: "inline-flex" };
  if (wide * 16 <= 98) return { letters: "text-base wide:text-xl", account: "hidden min-[360px]:inline-flex" };
  if (wide * 14 <= 98) return { letters: "text-sm wide:text-xl", account: "hidden min-[360px]:inline-flex" };
  return { letters: "text-xs wide:text-xl", account: "hidden min-[390px]:inline-flex" };
}

export function Wordmark({ label, onDark = false, white = false, name = BRAND }: { label: string; onDark?: boolean; white?: boolean; name?: string }) {
  const colour = white ? "currentColor" : onDark ? "var(--color-mint)" : "var(--color-highland)";
  const words = name.split(" ");
  return (
    <span className={`inline-flex items-center gap-0.5 font-extrabold tracking-tight min-[360px]:gap-1 ${sizeOf(name).letters}`}>
      <svg aria-hidden="true" viewBox="0 0 24 24" className="h-5 w-5 shrink-0 min-[360px]:h-6 min-[360px]:w-6" focusable="false">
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
