# Architecture

How the code is organised **today**. The target architecture is in
`MARKX_MASTER_BLUEPRINT.md`, section F; this file describes what exists and
marks what does not.

## Shape

MarkX is a modular monolith (blueprint F.0): one web app, one API with a
background worker, one PostgreSQL database, behind one reverse proxy on one
domain.

| Part | State |
| --- | --- |
| API (`apps/api`) | Built: schema, sign-in, permissions, delivery zones, catalogue, sellers, offers and inventory, cart, checkout, the whole seller order life cycle with problems and staff decisions, search, pictures, monitoring, the admin back end, reviews, reports, exports. Not built: Release 2 payments |
| PostgreSQL | Schema for all of Release 1 (75 tables after migration `0018`), three roles |
| Web app (`apps/web`) | Built (D-055): the storefront and the buyer's journey with reviews, report links and pictures (D-072, D-074), the account with its Telegram connection section (D-093), the category page and search suggestions (D-077), the whole seller dashboard from the application to closing (D-075, D-077), and a screen for every admin route (D-070, D-071, D-077). Not built: Telegram sign-in (needs the bot) |
| Worker (`python -m markx.worker`) | Built: scheduled jobs and the outbox dispatcher, which carries notifications to Telegram and SMS with a delivery record per channel (D-092). **No real channel is connected**: no bot, no SMS provider, notification SMS off |
| File storage | Built (D-090): one interface; local folders, MinIO, Amazon S3 and Cloudflare R2 by configuration, and Google Cloud Storage as the Google server's own service account with no key (D-111, `markx/core/gcs.py`). Tested against MinIO and a Google stand-in (`tests/standins/gcs.py`); the documents and backup buckets exist on Google, the pictures bucket not yet (F-31) |
| Containers, CI | Built: a Compose file for a laptop with PostgreSQL and MinIO (D-058, D-090) and CI once per change: on each pull request, each push to `main` and by hand (D-097) |
| Production stack (D-091) | **Prepared, never deployed**: production images for the API and the web app, a production Compose file (`infra/production/`) with the nginx reverse proxy, PostgreSQL, the worker, nightly encrypted dumps and a one-time migration step, `deploy.sh`, and a local rehearsal that CI runs. **No server, domain, certificate or bucket exists**; see `docs/DEPLOYMENT.md` |

## Repository layout

```text
MARKX_MASTER_BLUEPRINT.md   the product's single source of truth
AGENTS.md, CLAUDE.md        instructions for AI agents
apps/
  api/                      FastAPI application
    markx/
      core/                 config, database, errors, HTTP plumbing, Money,
                            phone, Ethiopic text, codes, security, rate limits,
                            settings store, file storage (D-090), image checks
      accounts/             users, login codes, sessions, staff, addresses,
                            permissions (the blueprint's C.3 and C.4 tables)
      teams/                invitations to a shop's team and to MarkX's staff: the
                            link, the acceptance, what waits meanwhile (D-127)
      audit/                the append-only audit log
      amharic/              every Amharic text, to be read by somebody whose mother
                            tongue it is, and what they would write better (D-157)
      rules/                the rules of MarkX: drafts, published versions, who
                            accepted which, telling everybody (D-153, D-155)
      notifications/        outbox, in-app notifications, SMS and Telegram adapters,
                            delivery to outside channels, their texts (D-092)
      telegram_bot/         the seller bot: order inbox, buttons, commands (D-102)
      delivery/             places, and what a shop sends where, for how much and
                            in how many days (`ways.py`, D-180)
      catalog/              categories, attributes, brands, products, variants
      sellers/              invitations, applications, documents, staff review,
                            verification levels, members, store, payout account
      offers/               offers, price history, inventory, stock holds,
                            ranking, check-in, product proposals
      orders/               cart, checkout (place_order), seller orders,
                            the G.6 state machine, response deadlines
      rider/                what the rider sees and does with the link of one
                            delivery, and passing it on (S-15, D-161)
      worker/               the background worker: scheduled jobs, outbox
      search/               search documents, matching, the evaluator
      images/               product pictures and problem photos (D-062)
      ops/                  self-checks, alerts, reconciliation (D-064)
      backup/               off-server backup sets of the database and the
                            files, restore, drill, retention (D-094);
                            `python -m markx.backup`
      admin/                audit-log viewer, settings, staff accounts,
                            dispatch board, business dashboard (D-065), the
                            twelve marks before real customers (D-162)
      reviews/              reviews, replies, moderation, rating totals (D-066)
      reports/              reports on listings, stores, reviews (D-067)
      exports/              CSV exports for an accountant (D-068)
      performance/          seller figures, the seller centre's summary (D-124)
                            and the weekly message (D-069)
      payments/ trust/      the ledger and fees; problem cases, reviews and
                            reports tables (used by orders, reviews, reports)
      analytics/            MODELS ONLY: tables, no behaviour yet
      main.py               the application factory
      registry.py           imports every model for Alembic and tests
    migrations/versions/    forward-only Alembic migrations
    openapi.json            the API description, checked exactly (D-061)
    play/                   a market played for a month, and its own book (D-170);
                            `play/crowd` lets many people in at once; `play/many.py` makes a copy
                            with 1,000 shops and 100,000 products to measure on (D-193)
    tests/
      unit/                 pure logic, no database
      db/                   rules the database enforces by itself, and
                            contention tests with many threads
      api/                  HTTP tests through the real application
      storage/              MinIO: object storage, and backup and recovery
                            against PostgreSQL 17 (D-090, D-094)
      worker/               the worker, driven one pass at a time
  web/                      Next.js app (D-055); every page under /am or /en
    messages/               am.json and en.json: every word on screen
    src/app/[lang]/         (shop)/ storefront and buyer, seller/, admin/
    src/components/         client components; admin/StaffActions.tsx holds
                            every staff form
    src/lib/                API clients, formatting, labels for API codes
    e2e/                    browser journeys against the demo data
infra/
  postgres/                 bootstrap.sql and bootstrap.sh: roles and database
  backup/                   restore-legacy-cbc.sh: the retired D-063 format,
                            restore only (D-094)
  compose/                  API, worker, PostgreSQL and MinIO on a laptop
                            (D-058, D-090)
  production/               the production Compose file, nginx, env file
                            templates, deploy.sh, the local rehearsal (D-091)
docs/
  DEPLOYMENT.md             the production stack and every setting (D-091)
  runbooks/                 deploy, migrations, rollback, backups and
                            recovery, certificates, secret rotation, checklists
```

## The admin dashboard on the web

`apps/web/src/app/[lang]/admin/(desk)/`. Staff only: the layout sends any
other session to the staff sign-in. `menu.ts` is one table of queues, each
with the capability that opens it — the same capability the API checks on
every call (blueprint C.4) — and the admin home sends a person to the first
queue their role holds. A page the API refuses (403) says so in words. Codes
the API sends are shown through `codeLabel` in `src/lib/labels.ts` and the
`labels` group of both message files; `labels.test.ts` lists the API's codes
and fails if one lacks words. Every staff form is in
`src/components/admin/StaffActions.tsx` and shows the API's refusal through
`apiErrorText`; uploads go through `sendForm` in `src/lib/api/browser.ts`.
`menu.test.ts` fixes the exact screens of each staff role. The web app
decides nothing (D-070, D-071).

## Dates and times on the web (D-106)

Every date and time on a page goes through `formatDateTime` or `formatDate`
in `apps/web/src/lib/format.ts`. In Amharic they write the Ethiopian date
with the Gregorian date in brackets and the Ethiopian clock (blueprint
C-05, I.7), by the arithmetic in `src/lib/ethiopian.ts`, tested against
ICU for every day from 1900 to 2100; English is Gregorian. The API's own
words with a date (the weekly Telegram message) use `markx/core/ethiopian.py`.
A relative time ("3 hours ago", `timeAgo`) has no calendar.

## The account on the web

`apps/web/src/app/[lang]/(shop)/account/page.tsx` is one page with parts
(D-124): `src/lib/account-parts.ts` names them, and the address says which one
is open (`?show=menu`, `?show=addresses` …). The server draws only that part
and asks the API only for what it shows. MarkX's own links open the menu or one
part (the pages the emails open lead to `?show=security`); the plain address has
the menu and every part, for older links and the browser journeys.

A page about one thing reads it through `found()` (`src/lib/api/found.ts`):
"not found" only for what the API does not know, and "MarkX could not answer"
with a way to try again for everything else. A shop's page uses `allowed()`,
which also says a refusal in words.

A button that changes something beside others that do, on the pages of the
account, of buying and of the seller centre, goes through `useActing()`
(`src/lib/acting.ts`, D-124): one action at a time for the whole page, until it
has been read again and a second longer, and the way back for the keyboard.
D-124, section 5, names the few buttons that guard only themselves. Checkout, for
a buyer and for a guest, goes through `useOrdering()` (`src/lib/ordering.ts`): the
price of the review, with the ways of delivery it was worked out for, which are
the ones the order is placed with; and the key that keeps an order whose answer
was lost from being placed twice (D-100).

## The seller centre on the web

Called the seller dashboard before D-124.
`apps/web/src/app/[lang]/seller/[sellerId]/`. The layout checks only that
the person is a member of this shop (to spare a stranger a page of
refusals); the API's `require_seller` decides every call. `menu.ts` holds
the screens with the capability that opens each (blueprint C.3), from the
membership's `capabilities` on `/me`; `primary` screens also sit in the
phone's bottom bar, and `sellerLanding` picks where `/seller` sends a
member. `menu.test.ts` fixes the screens of each of the five roles. The
overview begins with `GET /seller/{seller_id}/summary`: a buyer's problem that
waits for the shop, the orders that wait, this month's sales, fees and bills;
the API leaves out what a role may not see (D-124, `performance/service.py`). The
pages for an order, the offers, the listings, the photos, suggesting a product
and the shop's own page ask `shopRefuses()` (`src/lib/session.ts`) first whether
this member, and this shop as it stands now, may change something there, and are
read only where they may not. The legal details go by the state of the
application (`mayChangeApplication()`, `src/lib/shops.ts`); the team, the
documents, the payout account and the reviews by the member's role alone, which
the API answers with. The API checks every call again. The
forms are in `src/components/seller/SellerForms.tsx`; photos and documents
upload through `sendForm`. Where a page must know whether a person may act
on something, the API says so in the response (`can_edit`, `can_reply` on
reviews, D-072; `can_cancel` and the rest on orders) rather than the page
repeating the rule. A default the form shows is read from the API's own
description on the server (the low-stock warning, D-075).

One product form (`src/components/ProductForm.tsx`) serves catalogue staff
and shops: the chosen category's version-defining attributes become the
version lines and the others its details. Notifications are worded by
`src/lib/notifications.ts` from their template, tested against every
template the API sends. Category trees are flattened for choosers by
`src/lib/categories.ts`.

## The layers in every module

Blueprint F.2 and Q.6. `accounts` is the worked example.

| File | Holds | Rule |
| --- | --- | --- |
| `models.py` | Tables and their constraints | A constraint for every integrity rule |
| `schemas.py` | Request and response shapes | Reject unknown fields |
| `service.py` | Business rules | **The only code allowed to change data** |
| `selectors.py` | Read queries | Never change data |
| `router.py` | HTTP routes | Thin: validate, call a service, shape the reply |
| `deps.py` | Who is asking | Deny by default |

The web app will hold no business rules and will never talk to the database.

## A request, end to end

0. The proxy-headers middleware (outermost) replaces the caller's address
   with the one in `X-Forwarded-For`, but only when the request comes from a
   proxy listed in `MARKX_TRUSTED_PROXIES` (D-084). Every rate limit and
   stored address uses the result.
1. The request-context middleware gives the request an ID, times it, and adds
   security headers to the reply (a CSP that loads nothing; HSTS on real
   servers only).
2. `enforce_request_origin` refuses a request that changes data unless it
   carries the MarkX client header and comes from the site's own origin. Only
   the exact paths in `CSRF_EXEMPT_PATHS` skip it (none today; D-084).
3. `get_db` opens one database transaction. It commits when the route returns
   and rolls back on any error, **before** the response is sent.
4. `get_optional_principal` reads the session token, checks it against the
   database, and checks the CSRF token for cookie sessions.
5. A `require_staff(...)` or `require_seller(...)` dependency checks the role
   against the permission tables.
6. The route calls one service function.
7. A failure becomes the single error format: a code, a translation key, an
   English message and the request ID.

A service that must remember something even though the request fails (a wrong
login code, a failed staff sign-in) commits explicitly and then raises.

**A route that may work out a password** says `dependencies=[InTurn]`,
or `[InOwnTurn]` where only somebody signed in can use it
(`markx/core/turns/queue.py`, D-190). It then waits before anything is looked at,
without a thread and without a connection; inside, the simple limits come
first, and `core.security` works out one password at a time. A service lets
its connection go before it (`core.db.let_go`) where nothing is written or
locked yet. `tests/api/test_d190_signing_in_stays_quick.py` names those routes.

**An important step asks once more who does it** (D-190): `proved=True` where
the route's permission stands, or `deps.refuse_unproved` for a step that is
important only sometimes. The page asks in its own place (`AskAgain`), sends the
password to `POST /me/prove` or `POST /admin/prove`, and does the step again.
`tests/api/test_d190_important_steps.py` names every route for staff and shops
that changes something: a new one has to be decided there.

## Seller scoping

Blueprint C.5: a seller member can never read or change another seller's
data. The rule has one home.

- Every seller route lives under `/seller/{seller_id}/...` and declares
  `require_seller(capability)` from `markx/accounts/deps.py`. It loads the
  seller **through the caller's own active membership**, so a seller the
  caller does not belong to cannot be loaded at all. Another seller's id and
  an id that does not exist give the same "not found".
- A service function that takes a `Seller` trusts that the route loaded it
  this way. Anything addressed by its own id (a document, a member, an
  offer) is always queried **together with** `seller_id`.
- Membership is read on every request, so a removed member is out at once.
- **A membership comes into being in one way** (F-37, D-127): a link for one
  role (`sellers.service.invite_member`), the acceptance of a person signed in
  to their own account (`teams.service.accept`), and the confirmation of
  whoever made the link (`sellers.service.confirm_invitation`), with the
  shop's row locked and every rule checked again. No route takes a phone
  number for it, and no account is made. `sellers.service.restore_member`
  puts back whom the same person took off the team a few minutes ago. MarkX's
  staff join the same way (`admin.service.invite_staff`,
  `confirm_staff_invitation`); only the first staff account is made by hand.
- Staff sessions are refused on seller routes. Staff use `/admin/...`
  routes, each behind `require_staff(capability)`.
- `tests/api/test_seller_isolation.py` reads the route list from the API
  description and attacks every `/seller/{seller_id}` route. **A new seller
  route is covered automatically, provided it uses `require_seller`.** A
  seller-owned resource reached by any other path needs its own test.

## Stock

Blueprint G.9. All of it is in `markx/offers/service.py`.

- Stock changes only there, and every change inserts an
  `inventory_movements` row in the same transaction.
- `hold_stock` is one `UPDATE ... WHERE on_hand - reserved >= :qty`. Two
  buyers cannot both take the last unit: the second UPDATE waits for the
  first, then finds nothing left. It returns `False`; the caller rolls back.
- `release_stock` and `commit_stock` end a hold. `set_stock` is the seller's
  count of what is in the shop now, and cannot go below what is kept there. `offers/shelf.py`
  (D-185) says of each held piece whether it is in the shop, on its way or with its buyer: a shop
  reads and types the first alone, and `set_stock` adds the others.
- Offer and seller rows are locked with `with_for_update(key_share=True)`,
  never plain `FOR UPDATE` (see D-027: a deadlock found by a test).
- CHECK constraints on `inventory` refuse negative stock and
  `reserved > on_hand` whatever the code does.

## Delivery

All in `markx/delivery/` (D-180).

- A **town** belongs to a region and has one zone with one area; Addis Ababa has its
  sub-cities as zones and its neighbourhoods as areas. Addresses point to an area and
  orders to a zone, as before. `place_name` beside them holds the name of a town that
  is not on the list, as it was typed.
- `ways.py` is the one answer to "what does this shop bring to this zone, for how much,
  in how many days, and who carries it?", as SQL. Search, a product, a shop, the cart,
  the quote and the order all ask it. A town goes before its region, the region before the
  rest; a price above `delivery.max_fee_santim` is no way.
- A shop without a row in `shop_deliveries` says nothing: MarkX's prices hold in the areas of
  Addis Ababa for which staff have set one (D-182), and elsewhere the goods are picked up.
- With the order the page sends what its reader saw of each delivery (`read`); an order at
  another price or another number of days is refused (`delivery_changed`).
- `places_desk.py` is the staff's page "Places": what people typed, new towns, corrections.

## Orders

Blueprint G.5 to G.7. All in `markx/orders/`.

- `status.py` is the G.6 state diagram, arrow for arrow, plus the derived
  status of a parent order and the contact-visibility rule. `deadlines.py`
  turns a placement time into a response deadline in Addis Ababa business
  hours. Both are pure and unit-tested.
- `service.py` holds the critical operations: the cart, `build_quote`,
  `place_order`, `seller_respond`, `cancel_by_buyer`,
  `expire_unanswered_orders`, and after confirmation `mark_ready`,
  `seller_dispatch` / `staff_dispatch`, `confirm_delivery` (the handover
  code, D-044), `report_delivery_failed`, `return_to_seller`,
  `complete_seller_order` (stock through `_commit_held_stock`, the only
  caller of `commit_stock`, and the fee, D-045), `confirm_received`, `record_direct_payment` (D-046),
  `staff_reissue_handover_code`, the jobs
  `complete_after_problem_window` and `cancel_overdue_fulfilment` (D-043),
  the tracking link (`issue_tracking_link`, `open_tracking_link`, D-048),
  the next-best offer after a decline or an expiry (`next_best_offers`,
  D-049), and problems on a delivered order (`open_dispute`,
  `seller_reply_to_dispute`, `buyer_add_to_dispute`, `resolve_dispute`,
  D-050). A dispute case is guarded by its seller order's lock; the case
  row is never locked on its own.
  **A seller order changes status only through `_move`**, which refuses any
  move that is not an arrow and writes the status event in the same
  transaction. Migration `0007` makes the database refuse the same things, so
  a route cannot get round it. **A shipment changes only through `_track`**,
  which writes the tracking event beside it.
- **Guest checkout (C-07, D-108):** `place_guest_order` and
  `build_guest_quote` (routes `/checkout/guest/terms`, `/checkout/guest/quote`,
  `/checkout/guest`). A guest order has no account: `orders.buyer_user_id`
  is empty and the order carries the guest's unconfirmed number
  (`guest_phone`), a keyed hash of its network address and the hash of
  the browser's cart secret; the database holds "an account or a guest, never
  both" and "a guest pays at the door". Both kinds of order are written by
  one helper, `_write_order`, so a shop's view of them cannot differ. The
  limits are counted per account (`Order.buyer_user_id == ...`) or, for a
  guest, per number and per address (`_open_orders`,
  `_refuse_above_unconfirmed_for`), never across the two. For a guest order `_notify_buyer`
  tells whoever keeps it (`markx/kept/`, D-167: one Telegram, one address, or
  nobody; `kept_orders`, `kept_order_news`), never an account. A link in an
  email names a version (`kept_orders.link_version`) and ends when the address
  was wrong (D-174); every other link of the order is signed without one. **Limits for new accounts (AD-13):**
  `is_brand_new` and `_refuse_above_new_buyer_caps`; a guest always counts
  as brand-new, and a signed-in account for its first 30 days (F-27,
  D-109). **A guest's cancel (F-28, D-109):** `cancel_by_guest` (route
  `POST /track/{order_id}/seller-orders/{seller_order_id}/cancel`, with the
  tracking link's own `expires` and `signature`) cancels one shop's part of
  a guest's order while it is still `placed` (`GUEST_MAY_CANCEL_FROM`),
  releases its stock in the same transaction and tells the shop as
  `cancel_by_buyer` does; a signed-in buyer's link never acts. The
  cancellation cool-down (`_cancellation_cooldown_ends`) counts an account,
  or a guest's number and address, never across the two.
- **What a browser and a whole address may have open (D-208):** `_hold_unproved`
  and `_refuse_above_browser_and_address` in `orders/service.py`, for a guest
  and for an account with no confirmed number alike; the counts and the words
  of a refusal are in `orders/crowd.py`. A number that somebody confirms in
  Telegram for an order is a row of `number_proofs` (`orders/number.py`): no
  sign-in, no account. Who was refused by which rule is counted beside the
  request's own transaction (`ops/refused.py`, called by the error handler).
- **The notice before ordering (C-27, D-110):** `orders/notice.py` holds
  its words, English and Amharic side by side, the one place to change them
  (PROVISIONAL P-110-1). `selectors.quote_out` adds it to both review steps
  (`QuoteOut.notice`, in `lang`), with the shops' legal names and the
  problem window filled in; a guest's last point differs (no report after
  the handover). The web app shows it above "Place order"
  (`components/OrderNotice.tsx`, `lib/order-notice.ts`).
- **Locks are taken in one order, each kind in ascending id:** the buyer's
  cart, then (a guest's checkout only) an advisory lock on the guest's
  phone number, then (also for an account with no confirmed number) one on
  the browser and one on the number that Telegram confirmed or else on the
  network address (D-208), then sellers, then
  offers, then seller orders, then the seller order's shipment, then stock
  through `hold_stock`, `release_stock` and `commit_stock`. Sellers, offers,
  seller orders, shipments and payment intents are locked with
  `with_for_update(key_share=True)` (D-027). Reservations are locked `FOR
  UPDATE` when released or committed, so stock is given back, or taken off
  the shelf, at most once.
- `markx/payments/ledger.py` posts balanced ledger transactions; the fee on
  a completed seller order is its only caller today.
- Who sees what: a buyer's order is found only together with the buyer's
  id; a seller order only together with its seller's id, and it shows only
  that seller's lines (`selectors.py`). Phone numbers appear after the
  seller confirms and vanish if the part ends undelivered. The public
  tracking page (`tracking_view`) is the buyer's page minus the handover
  code, the recipient's details and the actions; on a guest's order it
  keeps the handover code, because it is the guest's only page (D-108),
  and offers the one action a guest has: cancelling a part before the shop
  answers (D-109).
- Tests: `tests/unit/test_order_rules.py`, `tests/api/test_cart.py`,
  `tests/api/test_checkout.py`, `tests/api/test_tracking.py` (the secure
  link), `tests/api/test_fulfilment.py` (placed to
  completed for two sellers, the handover code and its lockout, failed
  deliveries and returns, the payment record, the fee and the ledger, the
  overdue hold), `tests/api/test_next_best_offer.py`,
  `tests/api/test_disputes.py`, `tests/db/test_dispute_contention.py`,
  `tests/db/test_checkout_contention.py` and
  `tests/db/test_fulfilment_contention.py` for the races (100 checkouts of
  the last unit, and every pair of operations that share locks).
  Guest checkout and new accounts: `tests/api/test_d108_guest_checkout.py`,
  `tests/api/test_d108_new_account_limits.py`,
  `tests/db/test_d108_guest_limit_contention.py`; a guest's cancel and the
  30 days: `tests/api/test_d109_guest_cancel.py`,
  `tests/api/test_d109_new_account_days.py`,
  `tests/db/test_d109_guest_cancel_contention.py`; the browser journey
  `apps/web/e2e/guest-checkout.mjs`. **The tests written before D-109 run
  with the new-account days at 0**, as they were written (an autouse
  fixture in `tests/conftest.py`): they sign an account in a moment before
  it orders, to test other rules. A test of the new-account limits carries
  the `founders_new_account_days` marker (the shipped 30 days) or sets the
  days itself.

**The time to answer** (D-171) is `sellers/hours.py` (pure: a week, days of
rest, an absence) and `sellers/opening.py` (what a shop says, and what a buyer
is told). `sellers.orders_from` repeats for lists and the search whether a shop
takes orders; the worker's `sellers.hours` keeps it true every five minutes, and
`sellers.send_away` has a shop as away that let several orders in a row pass.

**Questions to a shop** (D-172) are `markx/questions`: one table, asked on a
product's page, answered in the Seller centre or by a reply in the bot. Messages
about them go the way of news of orders (`notifications/delivery.py`,
`order_email.py`), after them in the day's share of emails.

## File storage

Blueprint F.6; D-020, D-062, D-090. `markx/core/storage.py`. Two stores,
never one bucket:

- **Private** (`get_private_storage()`): identity and licence photos, the
  cleaned sources of product pictures, problem photos. Never public, never
  served by path. A person opens a document through
  `/documents/{id}/content`, a problem photo through
  `/problem-photos/{id}/content`, each with a five-minute link signed for
  that person, while signed in and still allowed to see it; the API reads
  the object and answers with its bytes. **No bucket address, object key or
  provider link ever reaches a browser for these files.**
- **A shop's own posts (D-210), `markx/posts/`:** the webhook writes each
  message into `brought_messages` and answers nothing; the job
  `posts.sort_out` puts albums together once no more come, reads them
  (`reading.py`, `prices.py`) and gives one answer; `posts.fetch_photos`
  fetches the photos, and `posts.put_up` puts the wanted drafts up through
  `offers/listings.create_listing`, both a few at a time so that messages
  go out in between. Two shops with one channel wait for staff
  (`channels.py`).
- **A shop's own product in several sizes and colours (D-209):** `products.choices`
  says what they differ in, `product_variants.choice` is one of them, and each
  has an offer and a stock row of its own, as every version always had.
  `catalog/choices.py` holds the usual words and how a choice is called in both
  languages; `offers/sizes.py` puts, counts and takes them out;
  `offers/family.py` says which offers are one product and which of them stands
  for all: lists, counts, prices, pauses and take-downs ask it.
- **Public** (`get_public_storage()`): the rendered WebP pictures, served by
  the CDN's own cookieless domain on a real server
  (`MARKX_PUBLIC_MEDIA_BASE_URL`) and by the API's media route on a laptop.

Both are an `ObjectStore`: `put(key, data, content_type)`, `get`, `head`,
`exists`, `delete`, `signed_url`. `MARKX_FILE_STORAGE_PROVIDER` picks the
adapter: `local` (`LocalObjectStore`, folders under `MARKX_STORAGE_DIR`, the
default for laptops and tests), or `minio`, `s3` or `r2` (`S3ObjectStore`,
one boto3 client per configuration with each provider's endpoint, region,
addressing and encryption), or `gcs` (`GCSObjectStore`, D-111: Google's JSON
API in `markx/core/gcs.py`, signed in as the Google server's own service
account through the metadata server, never with a key). Staging and
production refuse `local` and `minio` at start-up. Every store refuses anything but a JPEG, PNG or WebP
whose bytes match its declared type, anything over
`MARKX_STORAGE_MAX_OBJECT_BYTES`, and any key outside the strict pattern;
callers still decode and re-encode every upload first. A provider failure
is `StorageUnavailable` (503 `storage_unavailable`), which names no key,
bucket, endpoint or credential; a missing object is `StoredFileMissing`.
The only files a feature removes are public copies: of a picture that was taken
down, and of a listing's photos while staff have it down (`markx/images/copies.py`,
D-137), and of a suspended shop's pictures (D-145); the private original stays. To store a new kind of file, generate an
unguessable key with no personal data in it, pass the content type, and
serve private files only through a personal link like the two above.
A shop's logo (S-03, D-106) is one public WebP file,
`<stores.logo_key>-256.webp` (`markx/sellers/logos.py`), drawn again from the
upload like a picture. **A new kind of stored file must also be added to
`markx/core/files.py` (its kind in `KINDS`), `markx/backup/references.py` (the rows that name it), the
copy tool and `scripts/one_of_everything.py`**, or the rehearsal of a restore on
GitHub fails (D-138).

`scripts/copy_files_to_object_storage.py` copies an existing local
installation's files into the buckets under the same keys: a dry run by
default, never deleting or overwriting, and needing the founder's written
approval to copy (D-090). The watch's `file_storage` check alerts when a
bucket stops answering or the private bucket can be read without
credentials.

## Pictures

Blueprint F.6, D.5, D.26; D-062. `markx/images/`. An upload is decoded and
re-encoded at once (`core/images.sanitize_photo`; the photos of a shop's papers go
through `sanitize_image`, D-156), so the camera's metadata
never reaches storage, and kept privately as the picture's source. The
worker (`images.render`) renders WebP in two fixed sizes into
`PublicStorage` and marks the picture `ready`; only ready pictures are
listed. On a laptop the API serves public files at `/api/v1/media/...`
(from the folder or from MinIO, D-090); on a real server they belong on the
CDN's cookieless domain (`MARKX_PUBLIC_MEDIA_BASE_URL`), which the start-up
check requires to be an `https://` address on its own host.

## Monitoring

Blueprint F.12; D-064. `markx/ops/`. `checks.py` holds the checks: each
returns findings with a stable key, run each in its own savepoint.
`service.py` turns findings into `ops_alerts` rows (one open per key) and
queues `ops.alert` messages on open and resolve; `alerts.py` sends them to
Telegram when configured, otherwise to the log. To add a check, add a
function to `WATCH` or `RECONCILE`; keep personal data out of its summary.

### Health probes (D-091)

`markx/ops/health.py`. **Liveness** (`/api/v1/healthz/live`, and `/healthz`
on the web app) says the process answers and touches nothing else.
**Readiness** (`/api/v1/healthz/ready`) says the database answers as the
application role, the schema is exactly this code's migration head
(`behind` or `ahead` otherwise; `ahead` is accepted only with
`MARKX_ALLOW_NEWER_SCHEMA`, for an acknowledged rollback; `deploy.sh`
never lets that setting decide a return to an older release, D-103), and both file
stores answer (probed at most every 15 seconds). Public answers are fixed
words; details go to the log. `python -m markx.ops.preflight` runs the same
checks plus the configuration, in words, for `deploy.sh`. The worker
touches `MARKX_WORKER_HEARTBEAT_FILE` after every pass; `python -m
markx.worker --check-heartbeat` is its container check, which loads nothing of
the application (`markx/worker/heartbeat.py`, D-128).
`/api/v1/healthz` and `/api/v1/healthz/worker` (D-064) are unchanged.

## Deployment (D-091)

`infra/production/compose.yaml`: nginx (TLS, the only published ports) in
front of the web app and the API on an internal network; PostgreSQL, the
worker, the backup service and the one-time `migrate` step on a second
internal network; only the API, the worker and the backup service can
reach the internet. The
API trusts forwarded addresses from the proxy network only, and the web
server passes the visitor's single address on to the API for its own calls
(`apps/web/src/lib/api/forwarded.ts`). Migrations run once per release,
under a PostgreSQL advisory lock (`migrations/env.py`). The web app's
production image runs Next.js's standalone server after
`apps/web/deploy/check-env.mjs` has checked its settings. Everything is in
`docs/DEPLOYMENT.md`.

## Backups and disaster recovery (D-094)

`markx/backup/`, run as its own service (`python -m markx.backup serve` in
the `backup` image: the API image plus PostgreSQL 17's client tools). It is
deliberately **not** a worker job: the worker would then hold the backup
destination's key, the source buckets' key and the signing key, and the
worker is on every request's path. The two meet through `backup_runs`
(migration `0018`): the service records every attempt; the worker's watch
(`checks.backups`, `checks.restore_drills`) turns the record into alerts.

```text
 PostgreSQL --(exported snapshot)--> pg_dump --> MXB2 encryption --+
     |   row counts and file references from the same snapshot     |
     v                                                             v
 file buckets --(after the snapshot; unchanged objects skipped)--> blobs --> backup bucket
                                                                  (read back, SHA-256)
                                                   signed manifest, written last
```

- `crypto.py`: X25519 + HKDF + AES-256-GCM in chunks (MXB2); Ed25519
  manifest signatures; key files. The server holds only the public half of
  the recovery key.
- `runner.py`: one set (lock, snapshot, dump, files, uploads, manifest);
  `references.py` says which files the rows need; `database.py` runs
  pg_dump and pg_restore with credentials in the environment only.
- `destination.py` and `sources.py`: the S3-compatible and folder adapters;
  sources are read-only by construction.
- `restore.py`: verifies a set completely before writing, restores into a
  new database and empty stores, and checks the result.
- `weekly.py` (D-138): once a week two whole sets are read and checked against what
  was written down; `place.py`: whether the backups really leave this server;
  `contents.py`: the rehearsal's comparison with the original, byte for byte.
- `retention.py`, `drill.py`, `records.py`, `config.py` (staging and
  production refuse anything but an off-server https destination).

Procedures: `docs/runbooks/backup-and-restore.md`.

## The worker

Blueprint F.8. `markx/worker/`, started with `uv run python -m markx.worker`.
It shares the API's configuration, database role and logging. Any number may
run side by side; PostgreSQL decides who does what. One pass of its loop
(`runner.run_once`) does two things:

- **Scheduled jobs** (`jobs.py`). One row per job in `scheduled_jobs` says
  when it runs next. A worker runs a job only while holding that row's lock.
  A job that raises loses its own work, waits a growing delay and stops
  nothing else. To add a job, add a `Job` to `JOBS`; it must be safe to run
  twice.
- **The outbox** (`outbox.py`). One row per transaction: lock a due row with
  `FOR UPDATE SKIP LOCKED`, run the handler for its topic, mark it done,
  commit. To add a topic, add a handler to `HANDLERS`.

Tests drive the worker by calling `run_once(now)` with a clock they control.
D-034 and D-035 record the guarantees and the one limit. Topics today:
`notify.push`, `search.rebuild`, `images.render`, `ops.alert`,
`reviews.recount` and `email.link` (D-122: a link by email). Jobs: order
expiry, the once-only reminder before a seller's answer is due (D-092), completion after the problem window (each order in its own
savepoint, D-060), overdue holds, stale offers, the warnings before them (D-139), payout accounts, `search.rebuild_all` (each
entry anew once a night, in pieces, D-193), the `sellers.weekly_report`, the daily
`reviews.recount_all` and `ops.reconcile` and, last, `ops.watch`.

Rows wait in four lines (`notifications/lines.py`, D-193): messages to people go first, and the
others get their turn. A job with `in_pieces` does a piece at a time, and everything else goes on
between two of them.

## Search

Blueprint D.8 and F.7. `markx/search/`. Searches are throttled per
address (D-059).

- `service.py` builds one `search_documents` row per approved product
  (`rebuild_document`) and keeps it fresh (D-051): a `before_flush` listener
  queues a `search.rebuild` outbox row whenever the ORM changes a column a
  document uses; Core statements that change those columns call
  `queue_rebuild` / `queue_for_offers` themselves; stock queues only when an
  offer goes in or out of stock. Each night everything is rebuilt, a piece at a time (D-193). **If you
  add a Core `update()` or `insert()` on offers, products, translations,
  aliases, variants or sellers, queue the rebuild in the same transaction.**
  Also the synonym tool and the product-request form.
- `words.tsv` and `words.py` (D-169): which words mean the same, how a word is
  read without its endings, and what a product is by its name; `vocabulary.py`
  puts what staff wrote over it (`word_list.py`, table `search_words`).
- `matching.py` (D-169) turns a query into what must be there, what may, and
  how well each is met. `selectors.py` filters, ranks and logs. `card_facts`
  (D-123) adds what each product card says about one offer: its price, shop
  and version, and how it is rated. It reads the offers as they are now, not
  the search document, so a change of price is on the card at once.
  `shelves` gives the home page's three groups.
- Tests: `tests/api/test_search_index.py` (the document follows every kind
  of change) and `tests/api/test_search.py` (matching in three scripts,
  filters, ranking, the log, staff tools, the request form), and
  `tests/api/test_d123_browsing.py` (the cards, the home page's groups, the
  cart's number).

## Database

- **Three roles** (blueprint F.3). `markx_migrator` owns the schema and runs
  migrations. `markx_app` is what the API uses: it reads and writes rows,
  cannot change the schema, and cannot update or delete history tables.
  `markx_readonly` reads business data and cannot read credential tables.
- **Money** is whole santim in `bigint` columns. **Time** is UTC. **Keys** are
  UUID version 7.
- **Statuses** are text with CHECK constraints. Seller order moves are also
  checked by a trigger against the G.6 diagram (migration `0007`).
- **History tables only grow**: `audit_log`, `order_status_events`,
  `offer_price_history`, `inventory_movements`, `tracking_events`,
  `ledger_transactions`, `ledger_entries`, `problem_photos`.
- **The ledger balances** in every transaction, checked at commit.
- The chain the schema follows (blueprint G): product, variant, offer, order
  item, seller order, order, payment, ledger.

## Notifications (D-092)

A notification is a template name and parameters, written as an `in_app`
row of `notifications` **in the same transaction as the change that caused
it** (`notifications.service.notify`), with a `notify.push` outbox row. The
in-app list (`/me/notifications`) never depends on a provider.

The worker's `notify.push` handler (`notifications/delivery.py`) then tries
each outside channel once per notification and records the outcome in
`notification_deliveries` (one row per notification and channel, unique):

- **Telegram** for every notification, to a person who linked Telegram,
  through `push.get_push_sender()`: the fake on a laptop, `bot_api` when
  configured, and **None on a real server today**, recorded `unavailable`
  (never an exception: the audit's defect).
- **SMS** only for order alerts (`notifications/texts.py`), only while
  `notifications.sms_enabled` is on (**off by default**, N-1), by default only
  when Telegram cannot reach the person, through the existing SMS adapter
  with purpose `notification`, its own daily budget (`sms:notification:daily`,
  never the sign-in codes' `sms:daily`), a per-person hourly limit and a
  per-number cooldown.

Statuses: `sending`, `retrying`, `accepted`, `failed`, `unknown`, `skipped`,
`unavailable`, each final one with a reason. The row is committed as
`sending` before the provider is called and with its outcome right after, in
short transactions of their own. An interrupted attempt is therefore visible:
Telegram sends again (at-least-once), SMS becomes `unknown` and is never
resent (at-most-once). A certain, passing failure raises `DeliveryRetry` and
the outbox row is retried; after six attempts the news goes by email, or, to a
person whom only Telegram reaches, is tried on for a day while it is true
(D-170), and then the delivery is `failed`.
Exactly-once delivery is not possible with these providers and is not
claimed (D-092).

Who hears about an order: `orders.service._order_handlers` (active members
whose role may handle orders); at delivery time `recipient_may_receive`
checks again that the person is still such a member of a store that is not
closed and that the order is that store's. Outside texts carry the order
code only, never a name, phone number, address or handover code.

Monitoring (`ops/checks.py`): `notifications.sms_budget`,
`notifications.delivery_failures`, `notifications.channel_unavailable` and
`notifications.stale`, next to the existing `sms.*` and `outbox.*` checks;
for email (D-122) `email.budget`, `email.confirmations` and `email.failures`.

### Email (D-122)

Two things only: a link that confirms an address, and "Forgot password?".
Notifications do not go out by email. `Config.email_on` is true when the four
`MARKX_EMAIL_*` settings are set; while it is false nothing is offered, asked
for or sent.

A request (`accounts/email_links.py`: `ask_reset`, `ask_confirmation`) checks
the bot check and the limits and leaves one outbox message, `email.link`,
naming the account or nobody; it answers 202 alike for every address. The
worker (`email_links.handle`) decides whether anything is sent, makes the
link (256 random bits after `#`; `email_links` keeps a keyed hash) and takes a
place in the total for 24 hours (`notifications/email.py`, `reserve`, under
an advisory lock); both are committed before the mail server is called.
`SmtpEmailSender` signs in and hands over the email only over TLS with the
certificate checked, once per call. The outcome goes to `email_messages`;
`unknown` (the connection broke while the email was handed over) is never
sent again. How far the email got decides what a failure means: before its
address was named it is about the mail server, and all sending waits
(`pause`); after that it is about this one email, which alone is tried
again later (`DEFERRED_WAITS`). Using a link: `POST /me/email/confirm` (signed
in) and `POST /auth/email/reset`, both under the account's row lock and then
the link's; `POST /auth/email/reset/check` says which account a link is for
and uses nothing up. The operator's test: `python -m markx.ops.email_test`.
An address that is not confirmed yet is corrected with the password
(`ask_correction`, `POST /me/email/correct`, D-128): the new one waits in
`users.new_email`, where it reserves and opens nothing, until the link that went
to it is opened; the answer never says whether another account has it.

### Connecting Telegram (D-093)

`markx/accounts/telegram_link.py`. A person proves they control a Telegram
account before it is linked to theirs: `POST /me/telegram/link` stores a
keyed hash of a random one-time token (bound to the account and session,
10 minutes, one pending per account) and returns a `t.me/<bot>?start=<token>`
link; the bot's `/start <token>` reaches `POST /telegram/webhook`,
authenticated by the `X-Telegram-Bot-Api-Secret-Token` header and
deduplicated by update id (`telegram_updates`), which links the sender's
Telegram id under the user's row lock and an advisory lock per Telegram
account, with `users.telegram_id` unique as the backstop. `GET` and
`DELETE /me/telegram` report and disconnect. The Mini App's signed link
(`POST /me/telegram`) shares the same rules. Everything except disconnecting
is off unless `MARKX_TELEGRAM_LINKING_ENABLED` and its two settings are set.
Linking changes no notification already recorded; delivery reads
`users.telegram_id` at each attempt, so a disconnect stops the next message.
The protocol and the activation steps: `docs/runbooks/telegram-linking.md`.

### The seller bot (D-102)

`markx/telegram_bot/`. `telegram_link.handle_update` stores the update id,
then sends a button press (`callback_query`) or a command other than
`/start <token>` to `telegram_bot.service.handle`. The sender must be the
Telegram account connected now to an active account. Every action calls
`accounts.deps.seller_membership` (the check behind `require_seller`) and
then the website's own service function, so the bot can never do what the
website refuses. A repeated update is answered with the current state and
changes nothing (`replay=True`). Answers are one Bot API method in the
webhook's response. Alerts get their buttons in `notifications.delivery`
(`telegram_bot.keyboards.for_notification`) and their words from
`notifications.texts.render_telegram`. A store's order messages, the
inbox and an order's card name the products ordered (F-26, D-104), made by
`telegram_bot.products` from the order lines' own copies, cleaned and
shortened; `notifications.delivery` adds them at sending time, only for a
recipient `recipient_may_receive` allowed, and never stores them or puts
them in an SMS.

## Outside services

Each sits behind an adapter with a fake used in tests (blueprint F.0).

| Service | Adapter | State |
| --- | --- | --- |
| SMS | `markx/notifications/sms.py` | Fake, and the provider-independent HTTPS adapter (D-089); no provider chosen, no wire format for one yet |
| Telegram push | `markx/notifications/push.py` | Fake, and a Bot API adapter tested against stand-ins only (D-092). **No bot exists**; a real server uses none and records every Telegram delivery `unavailable` |
| Bot check | `markx/core/botcheck.py` | **Cloudflare Turnstile** built and tested against stand-ins, **not yet against Cloudflare** (no keys yet; D-085). The development check on a laptop and in tests only; a real server refuses to start with it (D-084). `MARKX_BOT_CHECK_PROVIDER=off` (one setting in `compose.env`, D-111, PROVISIONAL P-111-1) switches it off on purpose, said at every start and on the staff Operations page. Widget: `apps/web/src/components/TurnstileWidget.tsx` |
| Telegram sign-in | `markx/accounts/service.py` | Signature check built; no bot |
| Email | `markx/notifications/email.py` | Built and OFF (D-122): sends over SMTP when the server's four `MARKX_EMAIL_*` settings are set. Tested against a mail server of the tests' own; nothing was ever sent to a real one |
| Telegram linking webhook | `markx/accounts/telegram_link.py` | Built and OFF (D-093); tested by calling it as Telegram would, never by Telegram. No webhook registered |
| Private file storage | `markx/core/storage.py` | Local disk, MinIO, Amazon S3, Cloudflare R2 (D-090), Google Cloud Storage (`gcs`, D-111: the server's own account, no key; `markx/core/gcs.py`). Tested against MinIO and a Google stand-in. A real server refuses to start without `s3`, `r2` or `gcs` |
| Public picture storage | `markx/core/storage.py` | The same adapters, a second bucket. On Google the pictures bucket is public and Google serves it from its own host (D-111, F-31); no CDN or domain of MarkX's (F-15) |
| Alerts to Telegram | `markx/ops/alerts.py` | Built; tested against a stand-in; no group or bot yet |
| Payments, couriers, AI | | Not started |

## Configuration

Environment variables only, prefixed `MARKX_` (`markx/core/config.py`). The
defaults are for a laptop. On `staging` or `production` the application
refuses to start with development secrets, fake providers, local or MinIO
storage, pictures on the site's own domain, a malformed encryption key,
unset trusted proxies or debug logging, and the refusal names each setting
without printing any value (D-084 to D-091). Every setting, and which
service reads it, is listed in `docs/DEPLOYMENT.md`.

The web app keeps what is the same for everybody for five seconds;
`MARKX_SAME_FOR_ALL_SECONDS` changes that, and 0 turns it off (D-170, the
browser journeys run so).

Feature switches and limits live in the `settings` table with defaults in code
(`markx/core/settings_store.py`).
