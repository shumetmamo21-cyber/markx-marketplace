// The shapes every page shares (D-123): the site's buttons, fields, cards,
// badges and chips, each written once, from the tokens in `app/globals.css`.
// Everything a person taps is at least 48 px high (blueprint I.4).
//
// The space beside the words of a button or a choice does not grow with the
// letters ("min(…)", D-124): at twice their size the words need it, or a
// telephone number stands in three lines where the phone's letters are wide.

/** The one thing to do here: green, with white words. */
export const BUTTON = "inline-flex min-h-12 items-center justify-center gap-2 rounded-card border border-transparent bg-highland px-[min(1.25rem,20px)] py-1.5 font-bold text-white hover:bg-pine disabled:opacity-60";
/** Something else that can be done here. */
export const BUTTON_QUIET = "inline-flex min-h-12 items-center justify-center gap-2 rounded-card border border-highland bg-white px-[min(1.25rem,20px)] py-1.5 font-semibold text-pine hover:bg-mint disabled:opacity-60";
/** Something that cannot be taken back, or ends something: red words and border. */
export const BUTTON_DANGER = "inline-flex min-h-12 items-center justify-center gap-2 rounded-card border border-clay bg-white px-[min(1.25rem,20px)] py-1.5 font-semibold text-clay hover:bg-mist disabled:opacity-60";
/** The last yes before something ends for good: red, with white words (D-113). */
export const BUTTON_FINAL = "inline-flex min-h-12 items-center justify-center gap-2 rounded-card border border-transparent bg-clay px-[min(1.25rem,20px)] py-1.5 font-bold text-white disabled:opacity-60";
/** A link that stands on its own line. */
export const LINK = "inline-flex min-h-12 min-w-12 items-center gap-1 font-semibold text-highland hover:underline";
export const FIELD = "min-h-12 w-full rounded-card border border-line bg-white px-3";
/** A field of several lines. */
export const AREA = "min-h-12 w-full rounded-card border border-line bg-white p-3";
/** A file to choose: its button like the quiet one. */
export const FILE = "block min-h-12 w-full max-w-full text-sm file:mr-3 file:min-h-12 file:rounded-card file:border file:border-highland file:bg-white file:px-4 file:font-semibold file:text-pine";
export const CARD = "rounded-card border border-line bg-white shadow-card";
/** A short note on something: "Handmade", "Best offer". */
export const BADGE = "inline-flex items-center gap-1 rounded-full bg-mint px-2 py-0.5 text-xs font-bold text-pine";
/** One of a few choices, side by side. */
export const CHIP = "inline-flex min-h-12 items-center gap-1 rounded-full border border-line bg-white px-4 py-1.5 text-sm font-semibold hover:border-highland";
export const CHIP_CHOSEN = "inline-flex min-h-12 items-center gap-1 rounded-full border border-highland bg-highland px-4 py-1.5 text-sm font-semibold text-white";
/** The heading of a part of a page. */
export const HEADING = "text-lg font-extrabold";
/** Product cards side by side: two across on a phone (the founder, D-123),
 * one where the letters are so large that half a screen cannot hold a price; four on a
 * phone held sideways, where one of two would be taller than the screen (D-179); not on one held
 * upright whose keyboard has made its screen low. */
export const PRODUCT_GRID = "grid grid-cols-2 gap-x-3 gap-y-6 max-[16rem]:grid-cols-1 max-md:landscape:min-[30rem]:grid-cols-4 md:grid-cols-4 lg:grid-cols-6";
/** The same beside the filters. */
export const RESULTS_GRID = "grid grid-cols-2 gap-x-3 gap-y-6 max-[16rem]:grid-cols-1 max-md:landscape:min-[30rem]:grid-cols-4 md:grid-cols-3 xl:grid-cols-4";
/** A place to go, one of a list of them: its icon, its name, what stands
 * there now, an arrow (D-124). */
export const ROW = "group flex min-h-12 items-center gap-3 px-4 py-3";
/** One of a few numbers at the top of a page, each the way to what it counts.
 * Its frame has no colour here: `border-line`, or green where something waits. */
export const TILE = "group flex min-h-12 flex-col gap-1 rounded-card border bg-white p-3 shadow-card hover:border-highland";
/** One of a few answers to choose from, with its round button. */
export const CHOICE = "flex min-h-12 cursor-pointer items-center gap-[min(0.75rem,12px)] rounded-card border border-line bg-white px-[min(0.75rem,12px)] py-2 has-checked:border-highland has-checked:bg-mint";
