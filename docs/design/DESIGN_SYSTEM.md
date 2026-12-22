# MarkX's design system

One set of colours, type sizes, spacing, corners, shadows, icons and parts for
every page of MarkX, in the founder's white and green (D-113, D-123). It
follows the layouts people know from the big shopping apps, and copies no
company's logo, icons, pictures or exact design: every line and shape here was
drawn for MarkX.

| What | Where in the code |
| --- | --- |
| Colours, type sizes, corners, shadows, moving parts | `apps/web/src/app/globals.css` |
| The same colours for code that draws | `apps/web/src/lib/theme.ts` |
| Buttons, fields, cards, badges, chips, the product grids | `apps/web/src/lib/ui.ts` |
| Icons | `apps/web/src/lib/icons.ts`, drawn by `components/Icon.tsx` |
| Pictures of the categories, the banner, the empty box | `apps/web/src/lib/drawings.ts`, drawn by `components/Drawing.tsx` |
| The mark | `components/Wordmark.tsx` (blueprint I.3) |

**It cannot drift.** Tailwind's own type sizes, corners and shadows are
switched off, so a size outside this list draws nothing, and
`design-system.test.ts` fails when any page uses a colour, size, corner,
shadow or icon that is not on it. `theme.test.ts` keeps the two lists of
colours equal and measures the contrast of words.

## Colours

| Name | Code | Used for | Contrast |
| --- | --- | --- | --- |
| Paper | `#ffffff` | The page, cards, fields | |
| Ink | `#10251c` | Words | 16.1 to 1 on paper, 14.2 on mint |
| Slate | `#4f5f57` | Quieter words | 6.8 to 1 on paper, 6.3 on mist |
| Highland | `#11694e` | The green: buttons, links, chosen things, success | 6.7 to 1 with white |
| Pine | `#0b4f3a` | The header, the footer, a button under the pointer | 9.6 to 1 with white |
| Mint | `#e7f4ee` | Notes, badges, the banner, the round frames of pictures, the shapes of a page on its way | 8.5 to 1 with pine words |
| Mist | `#f3f9f6` | The faintest green: every second line of a table | 15.1 to 1 with ink |
| Sage | `#8fc4ae` | Only inside MarkX's drawings, never for words | |
| Line | `#d3e3da` | Borders and dividers | |
| Clay | `#b93a26` | Danger and errors only | 5.7 to 1 on paper |

There is no yellow. Colour is never the only sign of anything: a chosen thing
also has a tick, a filled shape or a word. **Photos stand on white**, with a
thin line around their card, so that a photo with a white background has no
edge; where a browser turns pages dark by itself, they stay as they are.

## Type

The phone's own fonts, so nothing is downloaded; Android carries Noto Sans
Ethiopic. Amharic lines stand a little further apart, by themselves: no page
sets the height of a line.

| Size | Pixels | Used for |
| --- | --- | --- |
| `text-xs` | 12 | The words of the bottom bar, badges, the shop on a card |
| `text-sm` | 14 | A product's name on its card, notes |
| `text-base` | 16 | Words, fields, buttons |
| `text-lg` | 18 | The heading of a part of a page |
| `text-xl` | 20 | On a phone: the title of a page of products, a product's name |
| `text-2xl` | 24 | A page's title |
| `text-3xl` | 30 | The price on the product page |
| `text-4xl` | 36 | The handover code |

Prices are bold, with digits of equal width (`price`).

## Spacing, corners, shadows

- **Spacing** goes in steps of 4 pixels; only the smallest things, such as a
  badge or the words under an icon, have 2 or 10. The page has 16 pixels at
  each side, cards stand 12 pixels apart, parts of a page 20 pixels apart on a
  phone and 32 on a wide screen.
- **Corners:** 12 pixels for everything drawn as a box; 20 for the top of the
  panel that slides up; chips, badges and round buttons are fully round.
- **Shadows:** a faint one under a card, a clear one under something that
  stands above the page (the panel, the search's suggestions), and one along a
  bar at the edge of the screen. All in ink, never black.
- **The tibeb line**, a thin woven border in the two greens and white, stands
  under the header and above the footer, and nowhere as a background.

## Icons and drawings

- Every icon is one line on a grid of 24 by 24, with round ends. A new icon is
  one more line in `icons.ts`, drawn for MarkX and not taken from a set. The
  ones there now were compared with 52,241 pictures of sixteen well-known free
  sets, and none is the same line; a cross, an arrow, a tick or three lines
  look much alike everywhere.
- An icon has its words beside it, or its button has a name that a screen
  reader reads: the three lines are called "Menu", the cart "Cart 3 items".
- Each of the eleven broad categories has its own drawing, in the greens. A
  category that staff add later shows the present box until it gets one.

## Parts

| Part | What it is |
| --- | --- |
| `BUTTON` | The one thing to do here: green with white words |
| `BUTTON_QUIET` | Something else that can be done: white with a green border |
| `LINK` | A link on a line of its own, as wide as a thumb even when it is one short word |
| `FIELD` | A field to fill in or choose from |
| `CARD` | A white box with a border and the faint shadow |
| `BADGE` | A short note: "Handmade", "Best offer" |
| `CHIP`, `CHIP_CHOSEN` | One of a few choices side by side |
| `HEADING` | The heading of a part of a page |
| `PRODUCT_GRID`, `RESULTS_GRID` | Product cards side by side: two across on a phone; six on a wide screen, four beside the filters |
| `PageLink`, `PageForm` | A link and a form to another page of MarkX. While the page is on its way they show its shape, and the phone's Back button takes back the tap. Pages for finding a product use no other |
| `ProductCard` | A product as one shop offers it: photo, name in up to two lines, that shop's price, the total to the door once the buyer has chosen an area, the rating if there is one, the shop, and how many more have it. The same everywhere |
| `ProductList` | Product cards side by side, two across on a phone; or one row that a finger swipes (`row`) |
| `FilterPanel` | Filters and sorting. It slides up on a phone (`.sheet`, with the panel itself in `.sheet-box`) and stands beside the results on a wide screen. A tap beside it closes it (`PanelManners`) |
| `ProductResults` | A page of products: the panel, what is chosen now, the cards, the pages |
| `Gallery` | A product's photos, one at a time, swiped sideways |
| `AddToCart` | "Add to cart". On a phone's product page it stays at the bottom of the screen, with the price; there it also says what went wrong, and why |
| `EmptyState` | Nothing to show: a drawing, words, and a way on. `PageNotFound` is the same for a page that is not there |
| `OpeningScreen` | The shape of the next page while it is on its way: a product, a page of products, products with their filters, or lines one below the other (`lib/opening.ts` says which) |
| `SearchForm`, `SearchBox` | The header's search. It suggests products from two letters on, which a finger and the keyboard reach, and keeps the words on the page of results |
| `CartBadge` | The number of items on the cart |

## Every page

- **The header** is dark green: the three lines, the mark, the language, the
  account and the cart as icons, and a large search box, on a phone on a line
  of its own. On a wide screen the icons have their words below them. It stays
  at the top (`top-bar`) where there is room for it; on a phone held sideways,
  or with very large letters, it goes away with the page, which would otherwise
  be hidden behind it.
- **The bottom bar** of a phone has Home, Categories, Cart, Orders and Account,
  each with its word; the page shown has its icon on a filled green shape.
- **The price and "Add to cart"** stay at the bottom of a phone's screen
  (`.buy-bar`), in the place of the bottom bar. On a low screen, such as a phone
  held sideways, and with very large letters they stand where they belong on
  the page, so that nothing is hidden behind them.
- **A word longer than the screen** (a name, a review, opening hours) goes on in
  the next line. In a grid this comes by itself (`globals.css`); words that
  stand beside something need `min-w-0`, or `wrap-anywhere` where they stand
  in the row themselves.
- **Words beside a picture, a button or a choice** move below it where very
  large letters leave them no room: the row may wrap (`flex-wrap`), and the
  words ask for a width in letters (`basis-40`) instead of taking what is left.
- **Waiting:** when a page takes longer than a moment, pale green shapes stand
  where its photos and words will be. Nothing jumps when they arrive, because
  every photo has its place from the start.
- **A link to a part of the page**, and the keyboard, stop below the header and
  above the bars at the bottom, not under them (`scroll-padding` in
  `globals.css`).
- **Trouble** is said in words, with a way to try again. A page never says
  "nothing here" when the truth is that it could not be read.

## For everyone

- Drawn first for a phone 360 pixels wide. No page for finding a product is
  wider than the screen from 320 pixels up, nor at 360 pixels with letters twice
  as large as usual; `e2e/browsing.mjs` measures it.
- Everything a person taps is at least 48 pixels high (on a wide screen, with
  a mouse, the chips of the filter panel are 36).
- The keyboard's place is always visible: a dark green ring, white on the
  green bars.
- In the contrast themes of Windows, buttons, fields and the search box keep a
  frame, and what is chosen is marked in the theme's own colours.
- Search, the filter panel, the photos and every link work before any script
  has loaded, and without it.
- Someone who asked their phone for less movement gets none.
- Every page is checked in English and Amharic by axe (WCAG 2.1 A and AA) on
  every change.

## Weight

A page may weigh 210 KB before its pictures, 170 KB of it script
(`e2e/page-weight.mjs`, the limit of D-084). Icons and drawings are lines of
text, so a page carries only the ones it uses. Photos on cards are the small
ones (at most 320 pixels and 30 KB, D-062), and each is fetched only when it
comes near the screen. Lite mode shows no photo on a card at all.

## What it changes in the blueprint

The blueprint stays as it was; D-123 is the record. The founder's design
replaces these of its points:

- the yellow and dark colours (I.3, since D-113);
- "no shadows in lists" (I.3): cards have a faint one;
- "a text label on every icon" (I.2): the three lines have no word beside them,
  nor have the account and the cart on a phone, but each has a name for screen
  readers and the bottom bar keeps its words;
- words of 16 pixels or more (I.3): on a card, two across on a phone, the name
  has 14 and the shop 12;
- the seller's level and a freshness mark on every card (I.5), and "confirmed 3
  hours ago" on every price (I.8): a card shows a tick for a shop of level 2 or
  higher, whose level a screen reader reads out, and says only when a price has
  **not** been confirmed lately. The product's own page says both in full,
  beside every offer.

"No banner carousel" (I.5) stays: the banner stands still. So do the 48 pixels,
the system fonts, the page's width from 320 pixels, one main action per screen,
and no stock photography.
