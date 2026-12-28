// MarkX's own small drawings (D-123), made here and borrowed from no one: one
// picture for each broad category, and for the two that MarkX began with. Each is a few filled shapes on a 64 by 64
// grid, `[colour, path]`, in the greens of the theme. A category staff add
// later shows the present box until it has a drawing of its own.

export type Shape = readonly ["pine" | "highland" | "sage" | "mint" | "white", string];

const circle = (x: number, y: number, r: number) => `M${x - r} ${y}a${r} ${r} 0 1 0 ${2 * r} 0a${r} ${r} 0 1 0 ${-2 * r} 0z`;

const GIFT: readonly Shape[] = [
  ["pine", "M14 31h36v19a3 3 0 01-3 3H17a3 3 0 01-3-3z"],
  ["highland", "M12 21h40a2 2 0 012 2v6a2 2 0 01-2 2H12a2 2 0 01-2-2v-6a2 2 0 012-2z"],
  ["sage", "M28.5 21h7v32h-7z"],
  ["sage", "M32 21C27 9 15 9 17 15.5c1 3.5 7 5.5 15 5.5zM32 21c5-12 17-12 15-5.5-1 3.5-7 5.5-15 5.5z"],
];

export const CATEGORY_DRAWINGS: Readonly<Record<string, readonly Shape[]>> = {
  electronics: [
    ["pine", "M12 15h32a3 3 0 013 3v22H9V18a3 3 0 013-3z"],
    ["mint", "M13 19h30v17H13z"],
    ["highland", "M5 40h44v2.5a3.5 3.5 0 01-3.5 3.5h-37A3.5 3.5 0 015 42.5z"],
    ["mint", "M41 23h15a4 4 0 014 4v24a4 4 0 01-4 4H41a4 4 0 01-4-4V27a4 4 0 014-4z"],
    ["highland", "M42 25h13a3 3 0 013 3v22a3 3 0 01-3 3H42a3 3 0 01-3-3V28a3 3 0 013-3z"],
    ["white", "M41.5 29h14v16.5h-14z"],
    ["sage", circle(48.5, 49.2, 1.6)],
  ],
  phones: [
    ["pine", "M21 6h22a5 5 0 015 5v42a5 5 0 01-5 5H21a5 5 0 01-5-5V11a5 5 0 015-5z"],
    ["highland", "M20 11.5h24v41H20z"],
    ["sage", "M20 41c7-6.5 14 3 24-4v15.5H20z"],
    ["mint", `M28.5 7.8h7v1.8h-7z${circle(32, 25, 6.5)}`],
    ["highland", circle(32, 25, 3.6)],
    ["mint", "M28 54.2h8V56h-8z"],
  ],
  "phone-accessories": [
    ["pine", "M12 34a20 20 0 0140 0v4h-5v-4a15 15 0 00-30 0v4h-5z"],
    ["highland", "M11 34h6a4 4 0 014 4v12a4 4 0 01-4 4h-4a5 5 0 01-5-5V37a3 3 0 013-3zM47 34h6a3 3 0 013 3v12a5 5 0 01-5 5h-4a4 4 0 01-4-4V38a4 4 0 014-4z"],
    ["sage", "M17 37h4v14h-4zM43 37h4v14h-4z"],
    ["highland", "M29.5 40h5v6h-5z"],
    ["pine", "M27 45h10a2 2 0 012 2v6a7 7 0 01-14 0v-6a2 2 0 012-2z"],
    ["sage", "M30.8 59h2.4v4h-2.4z"],
  ],
  fashion: [
    ["highland", "M23 10L9 17.5l5 12 6-2.5v26h24V27l6 2.5 5-12L41 10c-1 3.8-4.5 6-9 6s-8-2.2-9-6z"],
    ["sage", "M23 10c1 3.8 4.5 6 9 6s8-2.2 9-6l3 1.6C42.5 17 38 19.8 32 19.8S21.5 17 20 11.6z"],
    ["pine", "M20 41h24v7H20z"],
    ["sage", "M20 44.5l3-3.5 3 3.5-3 3.5zM26 44.5l3-3.5 3 3.5-3 3.5zM32 44.5l3-3.5 3 3.5-3 3.5zM38 44.5l3-3.5 3 3.5-3 3.5z"],
  ],
  home: [
    ["highland", "M14 21a6 6 0 016-6h24a6 6 0 016 6v14H14z"],
    ["sage", "M17 29h14v9H17zM33 29h14v9H33z"],
    ["pine", "M7 31.5a4.5 4.5 0 019 0V38h32v-6.5a4.5 4.5 0 019 0V45a2 2 0 01-2 2H9a2 2 0 01-2-2zM12 47h5v5h-5zM47 47h5v5h-5z"],
  ],
  beauty: [
    ["highland", "M13 26h20a3 3 0 013 3v21a3 3 0 01-3 3H13a3 3 0 01-3-3V29a3 3 0 013-3z"],
    ["pine", "M19 19h8v7h-8z"],
    ["sage", "M17 11h12v8H17z"],
    ["white", "M16 34h14v11H16z"],
    ["highland", "M44 27v-9l7-4v13z"],
    ["sage", "M43 27h9v8h-9z"],
    ["pine", "M41 35h13v16a2 2 0 01-2 2h-9a2 2 0 01-2-2z"],
  ],
  "vehicles-and-parts": [
    ["highland", "M7 35l5.5-13a5 5 0 014.6-3H40a5 5 0 014 2l8.5 11.5 4.5 2a3 3 0 012 3V45a2 2 0 01-2 2H7a2 2 0 01-2-2v-7.5A3 3 0 017 35z"],
    ["mint", "M17.5 23H28v10H13.5zM31.5 23H40l7 10H31.5z"],
    ["pine", `${circle(18, 47, 6.5)}${circle(46, 47, 6.5)}`],
    ["sage", `${circle(18, 47, 2.5)}${circle(46, 47, 2.5)}`],
  ],
  "handmade-and-crafts": [
    ["pine", "M36 15.5c13-1 18.5 9.5 10.5 22.5l-3.8-2.2c5.8-9.8 2.3-16-6.7-15.6zM19 33L7.5 23l3.3-3.7L23 29z"],
    ["highland", "M26.5 10h9.5v5c0 6 1 9 4 12.5a16.5 16.5 0 01-8.7 26.5h-.6a16.5 16.5 0 01-8.2-26.5c3-3.5 4-6.5 4-12.5z"],
    ["sage", "M24.5 8h13.5v4H24.5zM18 36.5h26l-.6 5H18.6zM24 53h15v3H24z"],
    ["white", "M22 39l2-2 2 2-2 2zM29 39l2-2 2 2-2 2zM36 39l2-2 2 2-2 2z"],
  ],
  "books-and-stationery": [
    ["pine", "M8 42h36v11H8a2 2 0 01-2-2v-7a2 2 0 012-2z"],
    ["white", "M12 45h32v5H12z"],
    ["highland", "M12 29h36v11H12a2 2 0 01-2-2v-7a2 2 0 012-2z"],
    ["white", "M16 32h32v5H16z"],
    ["sage", "M7 16h36v11H7a2 2 0 01-2-2v-7a2 2 0 012-2z"],
    ["white", "M11 19h32v5H11z"],
    ["highland", "M52 20h7v28h-7z"],
    ["sage", "M52 14h7v6h-7z"],
    ["pine", "M52 48h7l-3.5 7z"],
  ],
  "sports-and-outdoors": [
    ["highland", circle(32, 32, 22)],
    ["white", "M32 22.5l9 6.6L37.6 39.8H26.4L23 29.1z"],
    ["white", "M30.7 10.1h2.6v13h-2.6zM40.3 28.1l11.9-3.9.8 2.5-11.9 3.9zM38.3 38.3l7.4 10.2-2.1 1.5-7.4-10.2zM25.7 38.3l2.1 1.5-7.4 10.2-2.1-1.5zM23.7 28.1l-.8 2.5L11 26.7l.8-2.5z"],
  ],
  "baby-and-kids": [
    ["highland", `${circle(17, 18, 8)}${circle(47, 18, 8)}`],
    ["sage", `${circle(17, 18, 3.8)}${circle(47, 18, 3.8)}`],
    ["highland", circle(32, 33, 20)],
    ["mint", "M22 41a10 8 0 1020 0 10 8 0 10-20 0z"],
    ["pine", `${circle(24, 29, 2.4)}${circle(40, 29, 2.4)}M28.5 37.5h7L32 41.5z`],
    ["pine", "M31.2 41h1.6v3.5h-1.6zM27.5 44h9a4.7 3 0 01-9 0z"],
  ],
  "digital-products": [
    ["highland", "M17 8h21l11 11v34a3 3 0 01-3 3H17a3 3 0 01-3-3V11a3 3 0 013-3z"],
    ["sage", "M38 8l11 11H40a2 2 0 01-2-2z"],
    ["white", "M29.5 24h5v11h6.5L32 44.5 23 35h6.5z"],
    ["sage", "M22 47.5h20v3H22z"],
  ],
  other: GIFT,
};

/** Nothing here yet: a magnifying glass over an open box, on 120 by 90. */
export const EMPTY_DRAWING: readonly Shape[] = [
  ["sage", "M22 44h60v34a4 4 0 01-4 4H26a4 4 0 01-4-4z"],
  ["highland", "M22 44l-9 13h28l11-13zM82 44l9 13H63L52 44z"],
  ["white", "M34 66h20v5H34z"],
  ["pine", "M87.3 37.3l4.2-4.2L108 49.6a3 3 0 010 4.2 3 3 0 01-4.2 0z"],
  ["pine", "M56 22a19 19 0 1038 0 19 19 0 10-38 0z"],
  ["mint", "M61.5 22a13.5 13.5 0 1027 0 13.5 13.5 0 10-27 0z"],
  ["white", "M66 20a10 10 0 018-7.5l.6 3A7 7 0 0069 20.7z"],
];

/** Phones, and what belongs to them, by the words in a category's link name: staff made the first
 * categories by hand, and may have called them "mobile-phones". */
function byItsWords(slug: string): readonly Shape[] | undefined {
  const words = slug.split("-");
  if (!words.some((word) => /^(phones?|smartphones?|mobiles?)$/.test(word))) return undefined;
  return CATEGORY_DRAWINGS[words.some((word) => word.startsWith("accessor")) ? "phone-accessories" : "phones"];
}

/** The drawing of a category, by its own link name or that of the broad
 * category it sits in; the present box for one without a drawing. */
export function categoryDrawing(...slugs: string[]): readonly Shape[] {
  for (const slug of slugs) {
    const own = Object.hasOwn(CATEGORY_DRAWINGS, slug) ? CATEGORY_DRAWINGS[slug] : byItsWords(slug);
    if (own) return own;
  }
  return GIFT;
}
