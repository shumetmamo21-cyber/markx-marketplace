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
| Pictures of the categories, the empty box | `apps/web/src/lib/drawings.ts`, drawn by `components/Drawing.tsx` |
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
| Mint | `#e7f4ee` | Notes, badges, the round frames of pictures, the shapes of a page on its way | 8.5 to 1 with pine words |
| Mist | `#f3f9f6` | The faintest green: every second line of a table | 15.1 to 1 with ink |
| Sage | `#8fc4ae` | Only inside MarkX's drawings, never for words | |
| Line | `#d3e3da` | Borders and dividers | |
| Clay | `#b93a26` | Danger and errors only | 5.7 to 1 on paper |

There is no yellow. Colour is never the only sign of anything: a chosen thing
also has a tick, a filled shape or a word. **Photos stand on white**, with a
thin line around the photo alone, so that one with a white background still has
its place; where a browser turns pages dark by itself, they stay as they are.

## Type

The phone's own fonts, so nothing is downloaded; Android carries Noto Sans
Ethiopic. Amharic lines stand a little further apart, by themselves: no page
sets the height of a line.

| Size | Pixels | Used for |
| --- | --- | --- |
| `text-xs` | 12 | Only signs and side notes: the words under the icons of the bars and of a wide header, the language's letters, badges, small counts and the numbers of the steps, the steps' names where they stand side by side, the small lines of a product card, the chips of the filter panel, the figures of the price chart, whose photo it is and whether it is ready |
| `text-sm` | 14 | A product's name on its card, notes, the lines of a total |
| `text-base` | 16 | Words, fields, buttons |
| `text-lg` | 18 | The heading of a part of a page, the price on a card |
| `text-xl` | 20 | On a phone: the title of a page of products, a product's name |
| `text-2xl` | 24 | A page's title |
| `text-3xl` | 30 | The price on the product page |
| `text-4xl` | 36 | The handover code |

Prices are bold, with digits of equal width (`price`).

## Spacing, corners, shadows

- **Spacing** goes in steps of 4 pixels; only the smallest things, such as a
  badge or the words under an icon, have 2 or 10. The page has 16 pixels at
  each side, cards stand 12 pixels apart and their lines 24, parts of a page 20
  to 24 pixels apart on a phone and 32 on a wide screen.
- **Corners:** 12 pixels for everything drawn as a box; 20 for the top of the
  panel that slides up; chips, badges and round buttons are fully round.
- **Shadows:** a faint one under a card, a clear one under something that
  stands above the page (the panel, the search's suggestions), and one along a
  bar at the edge of the screen. All in ink, never black.
- **No woven line** (D-179): the thin tibeb border under the header and above the
  footer is gone. On a phone it was four pixels of dashes, which looked like an
  error.

## Icons and drawings

- Every icon is one line on a grid of 24 by 24, with round ends. A new icon is
  one more line in `icons.ts`, drawn for MarkX and not taken from a set. The
  ones there now were compared with 52,241 pictures of sixteen well-known free
  sets, and none is the same line; a cross, an arrow, a tick or three lines
  look much alike everywhere.
- An icon has its words beside it, or its button has a name that a screen
  reader reads: the three lines are called "Menu", the cart "Cart 3 items".
- Each of the eleven broad categories has its own drawing, in the greens, and so
  have phones and phone accessories, which are broad ones on the live site. A
  category that staff add later shows the present box until it gets one.

## Parts

| Part | What it is |
| --- | --- |
| `BUTTON` | The one thing to do here: green with white words |
| `BUTTON_QUIET` | Something else that can be done: white with a green border |
| `BUTTON_DANGER`, `BUTTON_FINAL` | Something that ends something: red words and border; and the last yes before it, red with white words |
| `LINK` | A link on a line of its own, as wide as a thumb even when it is one short word |
| `FIELD`, `AREA`, `FILE` | A field to fill in or choose from; one of several lines; a file to choose |
| `CHOICE` | One of a few answers with its round button; the chosen one has a green frame on mint |
| `CARD` | A white box with a border and the faint shadow |
| `BADGE` | A short note: "Handmade", "Best offer" |
| `CHIP`, `CHIP_CHOSEN` | One of a few choices side by side |
| `HEADING` | The heading of a part of a page |
| `Rows` (`ROW`) | Places to go, one below the other in one card: an icon, the name, what stands there now, an arrow |
| `TILE` | A number at the top of a page, which is the way to what it counts |
| `Tabs` | The views of one list side by side, the one shown in green; on a narrow phone a finger swipes them |
| `Steps` | Steps joined by a line, the done ones with a tick and the present one ringed in green: checkout's four side by side, an order's one below the other on a phone, each with its time |
| `StatusBadge` | Where an order is, in its own words; the colour only helps: green for what is well, red for a problem |
| `AmountLine`, `WithAmount` | One line of a total: what it is, and the amount at the right; the sum of a shop's part is bold, that of everything larger, below a line. Words with an amount beside them: where there is no room for both, the amount goes below |
| `Note` | A few words that stand apart from the page: to know, good news, something to do here, or something that went wrong |
| `DoneLine` | What an action has led to, said where its button stood, and read out |
| `AskFirst` | The question before what cannot be taken back. "No" has the place of the keyboard, and "yes" waits a second, so that a double tap never answers it |
| `ShopReply` | What a shop answered to a review, set apart from the buyer's words |
| `CheckoutFrame`, `CheckoutStep`, `ReviewStep` | Checkout: its steps, a card for each, and the order so far beside them on a wide screen; the same for a buyer and a guest. The last step comes with the press that asks for it |
| `DeliverTo` | "Deliver to Hawassa" on a line under the search box, only where people look for goods (D-180). It leads to the page where a place is chosen, and nobody has to |
| `PlaceFinder`, `PlaceField` | A place, found by typing a few letters in either language: the name, and where it lies. The list is fetched when somebody turns to the field. Who does not find the town chooses the region and types its name. In a form the chosen place stands there with "Change" |
| `ShopDelivery` | Where a shop stands and where it sends, with who carries it, the price and the days, on its page and on a product's |
| `OrderPart` | One shop's part of an order: its steps, the code, the contact, the items |
| `FoldTitle` | Words that open and close a part of a page, with an arrow that turns |
| `SellerSummary`, `QuickActions` | What the shop's owner reads first, and what a shop does most; only what the member's role and the shop's state allow |
| `SellerNav` | The shop's screens: beside the page from a tablet's width on (768 pixels); on a phone the four most used at the bottom and, as the fifth place, "More" with the list of all |
| `PRODUCT_GRID`, `RESULTS_GRID` | Product cards side by side: two across on a phone; four, and six on a wide screen; three or four beside the filters |
| `PageLink`, `PageForm` | A link and a form to another page of MarkX. While the page is on its way they show its shape, and the phone's Back button takes back the tap. Only the staff's pages, the two that open from an email, the side menu (which shows the shape itself), the notices of trouble, the other language, "Show more" and what leads out of the page or down it have the plain kind |
| `ProductCard` | A product as one shop offers it (D-179): the photo, large and square with round corners, and below it, with no frame around them, the name in up to two lines, that shop's price in bold, the stars if there are any, the shop with its tick, and what bringing it costs once the buyer's place is known. That it is sold out, or its shop is away, stands there too; how old the price is and how many more shops have it stand on the product's own page. The same everywhere |
| `ProductList` | Product cards side by side, two across on a phone |
| `ShowMore` | "Show more" under a list: the same page with 24 more in their place. It works without a script, and "back" from a product finds as many as before |
| `SiteFooter` | The foot of every page: Buy, Your orders, Sell and MarkX. Every link leads to the page, or the place on a page, that answers what its words promise |
| `FilterPanel` | Filters and sorting. It slides up on a phone (`.sheet`, with the panel itself in `.sheet-box`) and stands beside the results on a wide screen. A tap beside it closes it (`PanelManners`) |
| `ProductResults` | A page of products: the panel, what is chosen now, the cards, the pages |
| `Gallery` | A product's photos, one at a time, swiped sideways |
| `AddToCart` | "Add to cart". On a phone's product page it stays at the bottom of the screen, with the price; there it also says what went wrong, and why |
| `EmptyState` | Nothing to show: a drawing, words, and a way on. `PageNotFound` is the same for a page that is not there |
| `NotLoaded`, `NotAllowed`, `NotForStaff` | One part of a page that could not be read; a screen of a shop that this member's role does not open; a buyer's page for someone signed in as MarkX staff |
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
- **The account** opens as a short menu of places, each with what stands there
  now; every place is a page of its own with a way back. No page is a long list
  of settings.
- **A shop's screens** (the seller centre) have a header with the shop's name
  instead of the search box, and the shop's own bar at the bottom of a phone.
- **The home page** is products from its first line to its last (D-179): popular,
  newly added, best prices, twelve each, then all the others; below 36 products
  one group with all of them. No product stands twice, no line but the last ends
  in a hole, and on a phone of 360 by 640 pixels the first two photos are whole
  before anybody scrolls. Whatever comes above them has to leave that room.
- **Where the goods should go** (D-180) is said once and remembered. What comes
  there has its price and its days on the card; what is only fetched, or not sent
  there, stands after it and says so in words, never in a colour alone.
- **A phone that asks for the computer version** lays the page out 980 pixels
  wide and shows it 360 wide. The letters, and all that is measured by them, are
  larger there (`globals.css`), and the header has its two lines (`wide:` is a
  wide screen that is not such a phone); the rest has its wide form.
- **The bottom bar** of a phone has Home, Categories, Cart, Orders and Account,
  each with its word; the page shown has its icon on a filled green shape.
- **What a page comes to and its one button** ("Add to cart", "Continue to
  checkout", "Review") stay at the bottom of a phone's screen (`.buy-bar`), in
  the place of the bottom bar. On a low screen, such as a phone held sideways,
  and with very large letters they stand where they belong on the page, so that
  nothing is hidden behind them.
- **One action at a time** (`lib/acting.ts`): from the tap until the page has
  been read again, and a second longer, no other button of the page that
  changes something works. The next one may stand where the finger is.
- **A word longer than the screen** (a name, a review, opening hours) goes on in
  the next line. In a grid this comes by itself (`globals.css`); words that
  stand beside something need `min-w-0`, or `wrap-anywhere` where they stand
  in the row themselves.
- **Words beside a picture, a button or a choice** move below it where very
  large letters leave them no room: the row may wrap (`flex-wrap`), and the
  words ask for a width in letters (`basis-40`) instead of taking what is left.
- **The space beside the words of a button or a choice** stays as it is when
  the letters grow (`px-[min(1.25rem,20px)]`), so that the words have the room.
- **Questions that belong together** stand in one frame with their name on top,
  inside it (a `fieldset` with a border; `globals.css` puts its `legend` there).
- **Waiting:** when a page takes longer than a moment, pale green shapes stand
  where its photos and words will be. Nothing jumps when they arrive, because
  every photo has its place from the start.
- **A link to a part of the page**, and the keyboard, stop below the header and
  above the bars at the bottom, not under them (`scroll-padding` in
  `globals.css`).
- **Trouble** is said in words, with a way to try again. A page never says
  "nothing here" when the truth is that it could not be read.

## For everyone

- Drawn first for a phone 360 pixels wide. No page for finding a product, of
  the account, of buying or of the seller centre is wider than the screen from
  320 pixels up, nor at 360 pixels with letters twice as large as usual; the
  browser journeys measure it (`e2e/browsing.mjs`,
  `e2e/account-and-seller-centre.mjs`). The pages of MarkX's staff are measured
  with the usual letters.
- Everything a person taps is at least 48 pixels high (on a wide screen, with
  a mouse, the chips of the filter panel and the links beside a shop's pages
  are 36).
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
text, so a page carries only the ones it uses. What the fullest pages (the account,
both checkouts) need only after a press is one piece, `components/Later.tsx`,
fetched with that press (`useLater`); where it does not come, the page says so and
offers to try again. Photos on cards are the small
ones (at most 320 pixels and 30 KB, D-062), and each is fetched only when it
comes near the screen. Everybody sees them: there is no lite mode any more
(D-179). A page that grows with "Show more" gets about 0.2 KB heavier with each
product.

## What it changes in the blueprint

The blueprint stays as it was; D-123 and D-124 are the record. The founder's
design replaces these of its points:

- the yellow and dark colours (I.3, since D-113);
- "no shadows in lists" (I.3): cards have a faint one;
- "a text label on every icon" (I.2): the three lines have no word beside them,
  nor have the account and the cart on a phone, but each has a name for screen
  readers and the bottom bar keeps its words;
- words of 16 pixels or more (I.3, D.26): on a card, two across on a phone, the
  name has 14 and the shop 12; notes have 14 everywhere, and the smallest signs
  12 ("Type", above);
- a seller dashboard that opens on the orders that need an answer (I.4): it
  opens on a summary, whose first number they are;
- checkout in one column (D.10, I.5): on a wide screen what the order comes to
  stands beside the steps;
- the seller's level and a freshness mark on every card (I.5), and "confirmed 3
  hours ago" on every price (I.8): a card shows a tick for a shop of level 2 or
  higher, whose level a screen reader reads out, and says only when a price has
  **not** been confirmed lately. The product's own page says both in full,
  beside every offer.

"No banner carousel" (I.5) stays: there is no banner at all. So do the 48 pixels,
the system fonts, the page's width from 320 pixels, one main action per screen,
and no stock photography.
