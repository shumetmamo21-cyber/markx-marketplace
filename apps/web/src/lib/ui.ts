// The shapes every page shares (D-123): the site's buttons, fields, cards,
// badges and chips, each written once, from the tokens in `app/globals.css`.
// Everything a person taps is at least 48 px high (blueprint I.4).

/** The one thing to do here: green, with white words. */
export const BUTTON = "inline-flex min-h-12 items-center justify-center gap-2 rounded-card border border-transparent bg-highland px-5 font-bold text-white hover:bg-pine disabled:opacity-60";
/** Something else that can be done here. */
export const BUTTON_QUIET = "inline-flex min-h-12 items-center justify-center gap-2 rounded-card border border-highland bg-white px-5 font-semibold text-pine hover:bg-mint disabled:opacity-60";
/** A link that stands on its own line. */
export const LINK = "inline-flex min-h-12 min-w-12 items-center gap-1 font-semibold text-highland hover:underline";
export const FIELD = "min-h-12 w-full rounded-card border border-line bg-white px-3";
export const CARD = "rounded-card border border-line bg-white shadow-card";
/** A short note on something: "Handmade", "Best offer". */
export const BADGE = "inline-flex items-center gap-1 rounded-full bg-mint px-2 py-0.5 text-xs font-bold text-pine";
/** One of a few choices, side by side. */
export const CHIP = "inline-flex min-h-12 items-center gap-1 rounded-full border border-line bg-white px-4 text-sm font-semibold hover:border-highland";
export const CHIP_CHOSEN = "inline-flex min-h-12 items-center gap-1 rounded-full border border-highland bg-highland px-4 text-sm font-semibold text-white";
/** The heading of a part of a page. */
export const HEADING = "text-lg font-extrabold";
/** Product cards side by side: two across on a phone (the founder, D-123),
 * one where the letters are so large that half a screen cannot hold a price. */
export const PRODUCT_GRID = "grid grid-cols-2 gap-3 max-[16rem]:grid-cols-1 md:grid-cols-4 lg:grid-cols-6";
/** The same beside the filters. */
export const RESULTS_GRID = "grid grid-cols-2 gap-3 max-[16rem]:grid-cols-1 md:grid-cols-3 xl:grid-cols-4";
