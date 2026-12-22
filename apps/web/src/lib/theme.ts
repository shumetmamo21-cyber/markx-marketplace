// The founder's colours: white and green (D-113). Defined here once for code
// that draws (share cards, the price chart, the browser bar) and in
// `app/globals.css` for every class name; `theme.test.ts` keeps the two equal
// and checks every pairing used for words meets WCAG AA (4.5:1).
//
// Green is every positive action and every success message. Clay red is for
// danger and errors only. There is no yellow and no dark accent any more:
// text is a green-black, the page is white.
export const COLOURS = {
  ink: "#10251c", // words: a green-black
  paper: "#ffffff", // the page
  card: "#ffffff", // cards and fields
  highland: "#11694e", // the green: buttons, links, chosen chips, success
  pine: "#0b4f3a", // darker green: hover, the footer, the shop and staff bars
  mint: "#e7f4ee", // light green: notes, badges, highlighted panels
  mist: "#f3f9f6", // the faintest green: behind photos and placeholders (D-123)
  sage: "#8fc4ae", // a middle green for MarkX's own drawings, never for words (D-123)
  clay: "#b93a26", // danger and errors only
  slate: "#4f5f57", // quieter words
  line: "#d3e3da", // borders and dividers
} as const;

export type ColourName = keyof typeof COLOURS;

function channel(value: number): number {
  const c = value / 255;
  return c <= 0.04045 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4;
}

/** Relative luminance of a #rrggbb colour (WCAG 2). */
export function luminance(hex: string): number {
  const n = Number.parseInt(hex.replace("#", ""), 16);
  return 0.2126 * channel((n >> 16) & 255) + 0.7152 * channel((n >> 8) & 255) + 0.0722 * channel(n & 255);
}

/** The contrast ratio of two #rrggbb colours, from 1 to 21 (WCAG 2). */
export function contrast(a: string, b: string): number {
  const [x, y] = [luminance(a), luminance(b)];
  return (Math.max(x, y) + 0.05) / (Math.min(x, y) + 0.05);
}
