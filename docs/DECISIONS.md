# Engineering decisions

One entry per decision another engineer would need to know. Each entry says
whether it **follows**, **fills a gap in** or **departs from** the master
blueprint (`MARKX_MASTER_BLUEPRINT.md`). A departure always states its reason.

The blueprint asks for one file per decision under `docs/decisions/` (section
F.16). The founder's brief of 16 November 2026 asks for this single file, so
decisions live here. Split it if it grows past comfortable reading.

Status words: **Accepted** (decided and in the code; another engineer may rely
on it) and **Open** (not decided; the code either avoids the question or holds
a placeholder that is marked as such). Nothing in this file is a business
policy the founder approved unless the founder's approval is named in the
entry. Entries numbered `D-` are engineering decisions; the founder's own
decisions are at the end of this file under "Decisions that need the founder".

---

## D-001 Stack and exact versions

**Follows** blueprint N.5–N.7 (Confirmed) and P.1 item 9. **Accepted.**

Next.js, TypeScript and Tailwind CSS in front; Python with FastAPI,
SQLAlchemy and Alembic behind; PostgreSQL. Only the back end exists so far.
Versions installed and locked in `apps/api/uv.lock` on 16 November 2026:

| Part | Version |
| --- | --- |
| Python | 3.13 |
| FastAPI | 0.163.1 |
| SQLAlchemy | 2.1.8 |
| Alembic | 1.20.1 |
| Pydantic | 2.14.3 |
| psycopg | 3.3.9 |
| PostgreSQL | 17.12 |
| pytest / Ruff / mypy | 9.2.0 / 0.17.5 / 2.4.1 |

Dependencies are locked with hashes by `uv` (blueprint Q.6).

Notes for agents whose training predates these versions, all found by running
the code:

- FastAPI: a database dependency must be declared with
  `Depends(get_db, scope="function")` so it commits *before* the response is
  sent. The default scope commits after, which lets a client read stale data
  straight after a write.
- FastAPI: `include_router` no longer copies routes into `app.routes`; list
  routes through `app.openapi()["paths"]`.
- Starlette's test client now wants the `httpx2` package, not `httpx`.
- SQLAlchemy 2.1: `Row.t` is deprecated; unpack a row directly.
- Alembic: set `path_separator = os` in `alembic.ini`.

## D-002 The scaffold written before the blueprint was removed

**Follows** the blueprint. **Accepted.**

An earlier scaffold (commit `a1e1ce6`) put the data layer in Prisma and
TypeScript and business rules in a shared TypeScript package. The blueprint
confirms a Python back end and keeps every business rule in the API, so the
scaffold was removed in commit `66f14b8`, which lists what went and why.
Nothing was reused as code. Its MIT `LICENSE` file was also removed: the
repository is private and licensing is the founder's decision.

Version findings carried forward from that scaffold, for when the web app is
built: TypeScript 7 was outside the range `typescript-eslint` 8.72 supports
(use TypeScript 6.0.x until that changes); Next.js 16.4.6 with React 19.3.1
and Tailwind CSS 4.3.5 built and ran; Tailwind 4 is configured through
`@tailwindcss/postcss` and `@import "tailwindcss"`, with no config file.
Re-check all of these before relying on them.

## D-003 Pace of building

**Follows** blueprint Q.1 rule 2 after a short departure. **Accepted.**

The blueprint says to build only the current phase and to confirm six points
with the founder before writing code (Q.3). On 16 November 2026 the founder
instructed the agent to start building without waiting. Later the same day the
founder added: build in logical milestones, not one enormous unverified
implementation, and commit and push each completed piece. That is the rule
now, and it matches the blueprint: small, tested, pushed milestones.

The six Q.3 confirmations were not asked. Treat blueprint section O as still
open unless a question is marked answered.

## D-004 Synchronous database access

**Fills a gap.** **Accepted.**

The blueprint does not say whether the API uses async database access. It
uses synchronous SQLAlchemy sessions with psycopg 3; FastAPI runs each request
in a worker thread. Reason: one request is one transaction with ordinary
`try/commit/rollback` flow, which a beginner can read and which makes the
blueprint's "one transaction per critical operation" rule easy to see in the
code. Revisit only if measured load shows thread starvation.

## D-005 Keys are UUID version 7, made in the application

**Follows** blueprint G.1 ("time-ordered where the database supports it").
**Accepted.**

PostgreSQL gains `uuidv7()` only in version 18. `markx/core/ids.py` generates
version 7 UUIDs, so the schema works on PostgreSQL 16 and later.

## D-006 The database locale is the built-in C.UTF-8

**Answers** blueprint question O.34. **Accepted.**

Trigram matching decides what a "letter" is from the database's character
rules. The bootstrap script creates the database with PostgreSQL 17's
built-in `C.UTF-8` locale, which behaves the same on every host. Under it,
`show_trgm('ስልክ')` returns four trigrams and `word_similarity` finds an
Amharic word inside a phrase; a test asserts both. Do not create the database
with the plain `C` locale: trigram matching would then ignore Ethiopic text.

## D-007 Statuses are text with CHECK constraints, not enum types

**Fills a gap.** **Accepted.**

Blueprint G.8 rule 7 requires that a status column accepts only its allowed
values. Each one is a `text` column with a named CHECK. Adding a value later is
a one-line migration; a PostgreSQL enum type is harder to change.

## D-008 History is protected twice

**Follows** blueprint G.8 rules 5 and 6. **Accepted.**

The audit log, status events, price history, stock movements, tracking events
and the ledger only grow. The application's database role has no UPDATE or
DELETE privilege on them, **and** a trigger refuses both for every role,
including the schema owner. Either barrier alone would satisfy the blueprint;
both together mean a mistake in a grant or a compromised migration role still
cannot rewrite history.

## D-009 The ledger balance is checked by the database at commit

**Follows** blueprint G.8 rule 5. **Accepted.**

A deferred constraint trigger checks, at commit, that every ledger transaction
touched has at least two entries and equal debits and credits. The first
version (migration `0002`) was wrong and made every ledger insert fail;
migration `0003` corrects it. The lesson is recorded in
`docs/DEVELOPMENT_STATUS.md`: untested code was wrong.

## D-010 An order's idempotency key is unique per buyer, not globally

**Departs** from blueprint G.2, which lists a "unique idempotency key" on
orders. **Accepted.**

The same key sent again must return the same order. If the key were unique
across all buyers, a buyer who sent another buyer's key would be handed that
other buyer's order. The unique constraint is on `(buyer_user_id,
idempotency_key)`.

## D-011 Login codes and handover codes are stored as keyed hashes

**Follows** blueprint D.2 and G.2, with a stronger method. **Accepted.**

A six-digit code has only a million values, so a plain hash can be reversed by
trying them all. Codes are hashed with HMAC-SHA256 under the server's secret
key. A copy of the database alone cannot recover a code.

Login codes go straight to the SMS adapter and are never written to the outbox
or a log.

Handover codes will be *derived* from the server secret and the shipment
(`derive_numeric_code` in `markx/core/security.py`), so the buyer's page can
show the code again at any time while the database holds nothing that reveals
it. Not built yet.

## D-012 Sessions, cookies and the anti-forgery guard

**Follows** blueprint F.4 and H.2. **Accepted.**

- A session is a random 256-bit token. Only its SHA-256 is stored.
- Browsers hold it in an `HttpOnly`, `SameSite=Lax` cookie (and `Secure` on
  real servers). The Telegram Mini App sends it in an `Authorization` header,
  because cookies are unreliable in embedded web views. A token issued for one
  transport is refused on the other.
- Every request that changes data must carry the `X-MarkX-Client` header. A
  cross-site page cannot add a custom header without a CORS preflight, and the
  API answers none. `Origin` and `Sec-Fetch-Site` are checked as well.
- A cookie session must also send `X-CSRF-Token`, an HMAC of its own session
  token. One session's token does not work for another.
- Staff sessions idle out after 30 minutes and end after 12 hours.

## D-013 Staff sign-in

**Follows** blueprint H.2, which proposes the method. **Accepted.**

Argon2id for passwords, at least 12 characters. The authenticator secret is
encrypted with a key held outside the database. The last accepted time step is
stored, so one authenticator code cannot be used twice. Five failures lock the
account for 15 minutes. Every failure returns the same error, whether the phone
number is unknown, the password is wrong or the code is wrong.

**Not built:** one-time recovery codes, and a way for a super administrator to
reset another staff member's password.

## D-014 Rate limits fail safe

**Fills a gap.** **Accepted.**

Limits are fixed-window counters in PostgreSQL (blueprint F.3). Each hit is
counted on its own connection, so the count survives when the request is
rolled back. A caller whose network address cannot be determined shares one
bucket instead of skipping the limit. The address is validated before use,
because it is stored in `inet` columns.

## D-015 Skeleton keys drop glides and resolve the Latin letter c

**Departs** slightly from blueprint F.7 step 3, to make it work. **Accepted;
needs the native-speaker review the blueprint already asks for.**

The blueprint says: romanise, drop vowels and doubled letters, unify spellings
such as `ch` and `c`. Tests on real product words showed two more rules are
needed for Amharic and Latin spellings to meet:

- The glides ወ and የ (and Latin `w`, `y`) are dropped. In loanwords they spell
  a vowel sound: ራውተር is "router", ኖኪያ is "nokia".
- A plain Latin `c` is read as `s` before `e`, `i`, `y` and as `k` otherwise,
  so "tecno" meets ቴክኖ.

Known limit, with a test that documents it: English spelling that differs from
sound is not handled. "charger" (soft g) does not meet ቻርጀር. Product aliases
cover such words.

The blueprint's optional rule that merges the ኸ series into ሀ stays **off**
until a native speaker confirms it (`MERGE_KH_SERIES` in
`markx/core/ethiopic.py`).

## D-016 No real outside-service adapter exists yet

**Follows** blueprint F.0 principle 4. **Open.**

SMS and the bot check sit behind adapters, and only the fake adapters exist.
On a staging or production configuration the SMS factory raises an error
rather than silently using the fake. The configuration also refuses to start
on a real server with development secrets, without `Secure` cookies or
without an `https://` origin.

Blocked on the founder: a local SMS provider (blueprint question O.23).

**Update (D-089, 18 November 2026):** the SMS side is now built as far as it
can be without a provider: the interface, a provider-independent HTTPS
adapter, delivery records, a resend cooldown and monitoring. Staging and
production now refuse to *start* with the fake SMS sender. Still blocked on
O.23 (F-11).

## D-017 An application is a draft until it is submitted

**Fills a gap** in blueprint D.3 and G.2. **Accepted.**

The blueprint lists the seller statuses `applied`, `active`, `suspended` and
`closed`, and says the application takes about 15 minutes over several steps.
It does not say what staff see while the applicant is still uploading.
`sellers.review_state` gains the value `draft`: the seller, its owner and its
store are created at the first step, staff see nothing until the applicant
submits, and submitting is refused until the required documents and a payout
account are present. A rejected application sets `status` to `closed`, which
frees the TIN for a corrected application.

The allowed moves are written at the top of `markx/sellers/service.py`.

## D-018 Staff approval is a fact in the database

**Follows** blueprint C.5 ("levels are set by staff") with a stronger method.
**Accepted.**

Two CHECK constraints (migration `0004`): a seller is `active` or `suspended`
only if its application is `approved`, and holds a verification level above 0
only if it is `approved`. A bug in a future route cannot activate or verify a
seller that staff did not approve. A level is also granted only when the
accepted, unexpired documents behind it exist; the service checks that, and
returns the list of missing checks.

## D-019 Invitations are rows keyed on a phone number

**Fills a gap** in blueprint D.3 ("invite-only at launch"). **Accepted.**

Staff invite a phone number. The account that owns the number may then open
one application; the invitation is marked used and cannot be used again. It
expires after `sellers.invitation_valid_days` (14). Turning the setting
`sellers.invite_only` off opens applications to everyone signed in.

## D-020 Private documents: photos only, re-encoded, opened by personal links

**Follows** blueprint D.3 and F.6, with two choices of method. **Accepted**,
with one part **Open**.

- **Photos only** (JPEG, PNG, WebP), as F.6 says. The uploaded file's name
  and declared type are ignored. The picture is decoded and written out
  again at upload, which removes location data and anything hidden in the
  file. The blueprint gives this job to the worker. A document must not sit
  unchecked in storage even for a minute, so it happens in the upload
  request; the worker (built in session three) does not touch documents.
- **Links** carry an expiry time and a signature over the document, the
  viewer and the expiry. A link works for five minutes. It is not enough to
  hold the link: the same person must be signed in, and must still be
  allowed to see the document when it is opened. A leaked link is useless to
  anyone else. Issuing a link and every view are audit-logged.
- **Storage** sits behind `PrivateStorage` in `markx/core/storage.py`.
  **Open:** only the local-disk adapter exists, and it refuses to run on a
  staging or production configuration. An S3-compatible adapter is needed
  before real sellers apply; it needs the founder's decision on where
  personal data may live (blueprint O, question 1).

## D-021 Staff powers and seller powers never mix

**Follows** blueprint C.1 and C.5. **Accepted.**

A staff session (password and authenticator) is refused on every `/seller`
route; a staff member who also sells signs in to the store with a phone code,
like anyone. A staff member who belongs to a seller cannot take any staff
decision about that seller ("nobody can assign a level to themselves").

## D-022 What staff verified is frozen; ownership transfer is not built

**Fills a gap.** **Accepted**, with one part **Open**.

After an application is submitted, the owner can no longer change the legal
name, trade name, TIN, licence number or shop address: staff verified those
exact values. Only the contact phone can change. While staff ask for more
documents, the details can be corrected again. The store's link cannot change
once the store is approved, because buyers and search engines keep it.

**Open:** blueprint C.3 lets the owner transfer ownership. It is not built.
Level 1 verifies the *owner's* identity, so a transfer must decide what
happens to the level. See the open questions.

## D-023 Payout account: active at once the first time, 72 hours after that

**Follows** blueprint S-13 ("a cooling-off period on any change").
**Accepted.**

The first account is active immediately, and an applicant may correct it
freely until approval, because nothing can be paid out before then. After
approval a new account waits `sellers.payout_cooling_off_hours` (72) and the
owner is notified at once. The number is encrypted with the key held outside
the database; only the last four digits are ever returned.

Staff confirm at approval that the account is in the seller's own name
(blueprint D.3); the approval request must say so.

## D-024 A team member is added by phone number, with no acceptance step

**Fills a gap** in blueprint S-09. **Accepted.**

The owner or a manager types a phone number. If no account exists for it,
one is created; the person proves the number is theirs at their first
sign-in, as every user does. (**Changed by D-121:** a phone number never
connects Telegram to an existing account; someone new gets in with an
invitation link, and a shop adds people once MarkX has approved it.
**Replaced by D-127:** nobody is added by a typed number any more; the person
accepts an invitation link, and whoever made it confirms.)
Membership gives powers and takes nothing from
the person, and they can leave at any time, so there is no accept screen.
Release 1 gives only the manager role, and two seats in total
(`sellers.starter_seats`), as blueprint D.4 says.

## D-025 Who may list and what buyers see

**Follows** blueprint D.1 and D.3, with one widening. **Accepted.**

- Only an `active` seller creates or edits offers. A suspended seller can
  still see its listings and take one down.
- A Level 1 seller can prepare offers, but buyers see only offers of sellers
  at `sellers.min_level_to_publish` (2), as the launch policy says.
- **Widening:** the blueprint says used *phones* need Level 2. The rule is
  applied to every `used` offer, in every category. It is simpler to explain
  and stricter, never looser. Say so if used goods in some category should
  be open to Level 1.

## D-026 A product that has offers still cannot be merged

**Departs** temporarily from blueprint D.5. **Open.**

Merging a duplicate product must move its offers to the survivor. That means
matching each variant of the duplicate to a variant of the survivor, and a
seller who listed both would then hold two offers for one variant, which the
database forbids. The rule for that collision is a product decision. Until it
is made, the merge is refused with a clear message. Merging a product with no
offers works.

## D-027 Lock offer and seller rows with FOR NO KEY UPDATE

**Fills a gap.** **Accepted.** Found by a test.

A row inserted with a foreign key takes a key-share lock on the row it points
to. A plain `SELECT ... FOR UPDATE` blocks that. A seller editing an offer
(offer row, then stock row) and a buyer holding stock (stock row, then the
movement's foreign key to the offer row) took the two locks in opposite order
and deadlocked. `with_for_update(key_share=True)` produces `FOR NO KEY
UPDATE`, which still makes two editors wait for each other and does not block
foreign keys. Use it for every lock on `offers` and `sellers`.
`tests/db/test_inventory.py` reproduces the race with 60 threads.

Checkout must also take its stock holds in ascending offer id order, so two
orders can never wait on each other.

## D-028 Stock movements carry the wall-clock time they were written

**Fills a gap.** **Accepted.** Found by a test.

`now()` in PostgreSQL is the time the transaction began, so several movements
written by one transaction would share a timestamp and have no order.
Movements are stamped with `clock_timestamp()` and flushed one at a time.
Each is written while its stock row is locked, so the timestamps order an
offer's movements exactly.

## D-029 How offers are ranked, and what the public sees of stock

**Follows** blueprint D.7 and G.4, with two choices. **Accepted.**

The order, computed on every read: in stock first; a price confirmed within
`offers.sink_after_days` (3) before one that has sunk; when the buyer's zone
is known, offers that deliver there before collection-only ones; lowest price
plus the cheapest delivery fee to the zone; higher seller level; most
recently confirmed price.

- **Seller performance** is part of the blueprint's order. No order has ever
  been placed, so there is nothing to measure. The seller's verification
  level stands in for it until `seller_metrics_daily` is filled (P10).
- **Stock shown to buyers is capped at 5.** The blueprint's offer row shows
  "stock". An exact count lets a competitor read a rival's inventory by
  refreshing the page. Buyers see "in stock" and a number up to five.

## D-030 Stock holds are built; reservation rows wait for checkout

**Follows** blueprint G.9. **Accepted.**

`hold_stock`, `release_stock` and `commit_stock` in
`markx/offers/service.py` are the only code that moves reserved stock, and
each writes its movement. The hold is the blueprint's conditional update. The
`inventory_reservations` table needs an order item for every row, so
checkout writes those rows, one beside each hold (done in session three,
D-037). `commit_stock` is still called by nothing: completion is not built.

## D-031 Branches

**Fills a gap.** **Accepted.**

The working branch is `claude/project-scaffold`. The second session's hosting
tool also required its own branch, `claude/markx-seller-management-oag1a4`.
Every commit was pushed to both and they are identical. Continue on
`claude/project-scaffold`.

## D-032 A staff takedown holds until staff lift it

**Fills a gap** in blueprint AD-03. **Accepted.** Found in the session-three
review, with a test that failed first.

`create_offer` brings a removed offer back when the seller lists the same
variant and condition again. It did so for an offer that *staff* had taken
down, so a seller could undo a takedown for a counterfeit or stolen item with
one request. `offers.removed_by_staff_at` (migration `0005`) now records the
takedown. While it is set the seller's relist is refused with
`offer_removed_by_staff`, and a CHECK keeps a held offer `removed` whatever
the code does. Staff can also hold an offer the seller already removed, so
removing it first is no way round. `POST /admin/offers/{id}/restore` lifts the
hold; it publishes nothing, the seller lists again.

The founder may want a different rule for *who* lifts a hold or whether it
ever expires. Today: the same staff roles that may take a listing down.

## D-033 Statements that change many offers lock them in id order

**Fills a gap.** **Accepted.** Hardening; the deadlock was not reproduced.

The check-in (`confirm_offers`) and the stale-offer job (`mark_stale_offers`)
each updated many offer rows in one statement, in whatever order the query
plan produced. Two such statements over the same rows can deadlock, and once
a worker runs the job on a schedule the loser would be a seller's check-in.
Both now select the ids `ORDER BY id FOR NO KEY UPDATE` first and then update
by id. The job also skips rows that are locked: a seller editing an offer at
that instant is confirming it. `tests/db/test_inventory.py` races the two.

## D-034 The worker: one row, one transaction, at-least-once to the outside

**Follows** blueprint F.8 and D.16, and states one limit. **Accepted.**

The worker (`python -m markx.worker`) handles each outbox row in a single
transaction: lock one due row with `FOR UPDATE SKIP LOCKED`, run its handler
inside a savepoint, mark the row done, commit.

- Two workers never take the same row: the second skips a locked row.
- A worker that dies mid-row commits nothing. PostgreSQL drops its lock with
  its connection, and the row is pending again, untouched. No lease or
  time-out has to be tuned.
- A handler that raises loses its own database work, and the row waits 30
  seconds, then 1, 2, 4 ... minutes, up to an hour. After 8 attempts it is
  marked `failed` and logged at CRITICAL. Other rows are not held up.
- Everything a handler writes **to the database** happens exactly once,
  because it commits together with the row's `done`.

**The limit.** A message that leaves the server cannot join a database
transaction. If the worker dies in the instant after Telegram accepted a
message and before the commit, the row is retried and the person could see
the message twice. The choice is between that and losing a message; an order
alert seen twice is harmless and one never sent is not. Every outgoing message
carries the outbox row's id as an idempotency key, so an adapter can refuse a
repeat. **The real Telegram adapter must remember the keys it has sent**,
because Telegram's API has no such key of its own.

A handler that kills the whole process every time is never counted as an
attempt, so it would be retried forever. None exists; note it if one appears.

Only one topic exists, `notify.push`: an in-app notification is passed on to
the person's Telegram when they have linked it, and a `notifications` row
with channel `telegram` records the delivery. The only push adapter is a
fake; on a real server the factory refuses it (as D-016 does for SMS), so
messages are retried and then marked failed rather than pretended sent.

## D-035 Scheduled jobs are rows the worker locks

**Follows** blueprint F.8. **Accepted.**

`scheduled_jobs` (migration `0006`) has one row per job with the time it runs
next. A worker runs a job only while holding that row's lock, in one
transaction with the job's work, so two workers never run one job at once, a
dead worker leaves the job due, and a job that raises is retried after 1, 2,
4 ... 60 minutes without touching any other job. Three failures in a row are
logged at CRITICAL: that is the blueprint's "alert" until alerting to the
founder's Telegram exists. Jobs are listed in `markx/worker/jobs.py`.

Found by a test: the row must be created in a short transaction of its own,
and only when missing. `INSERT ... ON CONFLICT DO NOTHING` waits for a row
another transaction is updating, so creating it inside the run made the
second worker wait for the whole job instead of skipping it.

## D-036 The cart lives on the server; a visitor's cart is a hashed secret

**Follows** blueprint D.10 (C-06, C-07) with one choice of method. **Accepted.**

Blueprint P9 says the cart is "saved on the phone". The `carts` and
`cart_items` tables already existed (G.2: "server copy of the cart"), and a
server cart is what survives a dropped connection and lets the review step
re-check prices against live data. So the cart is on the server:

- A signed-in buyer has one cart, keyed on their user id.
- A visitor's cart is found by a 256-bit secret in an `HttpOnly`,
  `SameSite=Lax` cookie; only the secret's hash is stored, as for sessions.
  A made-up cookie finds nothing.
- When a visitor signs in, their lines move into their own cart and the
  anonymous cart is deleted. A line in both keeps the larger quantity.
- A line records the price the buyer saw. The cart view compares it with the
  live price and says what changed; checkout refuses a cart whose seen price
  differs from the live one until the buyer accepts the change.
- An offer buyers cannot see on the product page (paused, stale, removed, a
  seller below the publishing level, an unapproved product) cannot be put in
  a cart and gives the same "not found" as an id that does not exist.
- Up to 30 lines and 20 units per line (`MAX_QUANTITY_PER_LINE` is a CHECK).

**Guest checkout.** The blueprint asks for "guest checkout with a phone
number" and "no account wall". MarkX creates an account at the first phone
code anyway (D.2), so the order is placed by a signed-in account: the visitor
fills the cart, is asked for a phone code at checkout, and their cart follows
them. There is no separate guest order path. The web app owns making that
feel like one step.

## D-037 How `place_order` works, and what it refuses

**Follows** blueprint G.5 and G.7, with the details the blueprint leaves to
the engineer. **Accepted.**

- **Locks, in this order and never another:** the buyer's cart row (`FOR
  UPDATE`; one buyer's submissions run one at a time, so a repeat finds the
  first order), then the sellers in the cart, then the offers, both in
  ascending id with `FOR NO KEY UPDATE` (D-027), then the stock rows through
  `hold_stock`, in ascending offer id. The lines are re-read under those
  locks, so nothing can change between the check and the write.
- **Nothing from the browser is used as a number.** The request carries the
  address, a delivery method per store, the payment method, an idempotency
  key and `expected_total_santim`. That last one is the total the buyer saw
  on the review step. It is compared with the recomputed total and the order
  is refused if they differ (`total_changed`); it is never used. A request
  with a price field in it is a validation error.
- **Refusals,** all before any row is written: an empty cart; an address that
  is not the buyer's own, or whose area or zone is inactive; a line whose
  offer, seller or product is no longer available; a missing or impossible
  delivery choice; a cart price that differs from the live price; a wrong
  total; a store the buyer is a member of (`own_store`: a seller must not
  confirm its own orders or pad its figures); a total above
  `orders.max_order_value_santim`; more open orders than
  `orders.max_open_direct_orders`. One line short of stock refuses the whole
  order and names the offer; the caller's rollback undoes the holds already
  taken.
- **What is written,** in G.5's order: the parent order with the address
  snapshot and totals; a seller order per seller, the groups in ascending
  seller id, each with its own item total, delivery fee, total and response
  deadline; an order item per line with its own copy of the title in both
  languages, the variant label in both languages, condition, warranty, unit
  price, line total and commission rate; an `inventory_reservations` row per
  line expiring at the response deadline; a shipment per seller order with the
  chosen mode and fee; a payment intent per seller order (direct, pending,
  reference `MX-XXXXXX-n`); a `placed` status event per seller order; an
  in-app notification plus outbox row for each seller's order handlers (the
  roles with `handle_orders`, blueprint C.3) and for the buyer. Then the cart
  is emptied.
- **The idempotency key** is unique per buyer (D-010). A repeat returns the
  first order with status 200 instead of 201 and changes nothing.
- **Payment.** Only direct payment exists (Release 1, J.1). The intent records
  how the buyer said they would pay; MarkX holds no money.
- **After confirmation** the reservation's expiry is pushed to
  `orders.fulfilment_hold_days` (14) ahead, so the stock stays held while the
  order is packed and delivered. **Nothing acts on that expiry yet**, because
  nothing after confirmation is built. The next session decides, when it
  builds completion, whether an expired fulfilment hold is released by the
  worker (and the order cancelled), or merely flagged to staff. Both are
  defensible; the blueprint's "the worker releases expired reservations"
  (G.9) suggests the former, but releasing stock under a confirmed order the
  seller may be delivering that day is not obviously right.

## D-038 The life cycle is a database fact; the parent's status is derived

**Follows** blueprint G.6, D.11 and G.8 rule 7. **Accepted.**

`markx/orders/status.py` holds the G.6 diagram, arrow for arrow (21 arrows),
and the service moves a seller order only through `_move`, which refuses any
other move and writes the status event in the same transaction. Migration
`0007` makes the same rules a database fact: `markx_seller_order_move_allowed`
is the diagram as a SQL function; a trigger refuses a seller order not created
as `placed` and any update that is not an arrow; a deferred constraint trigger
refuses, at commit, a seller order whose status has no row in
`order_status_events`. A test checks the function and the table agree on all
196 pairs. A future route cannot skip a state or lose an event, whatever it
does.

The parent order has no status column (D.11: "derived from its seller
orders"). `derive_order_status` gives: the one status all parts share;
otherwise `awaiting_seller` while any part is `placed`; `partly_delivered`
when some parts are handed over and others are still moving; `completed` or
`cancelled` when every part has ended, by whether anything was handed over;
`in_progress` for the rest. The names are the engineer's.

## D-039 The response deadline counts business hours in Addis Ababa

**Fills a gap** in blueprint D.11 (C-09 "within the response window").
**Accepted.**

The settings `orders.response_window_minutes` (30), `orders.business_open_hour`
(8) and `orders.business_close_hour` (20) existed from session one with the
note "in business hours". `markx/orders/deadlines.py` applies them: the window
runs only while shops are open, Addis Ababa time (UTC+3 all year), so an
order placed at 23:00 is due at 08:30 the next morning, not at 23:30. Opening
hours that make no sense (close not after open) mean "always open".

`expire_unanswered_orders` runs every minute in the worker, expires `placed`
seller orders past their deadline, releases their stock, cancels their
shipment and payment intent, and tells the buyer and the seller. It skips a
seller order someone is acting on at that instant and takes it next time.

## D-040 The buyer may cancel a part while it is placed or confirmed

**Follows** blueprint G.6 (`placed -> cancelled: Buyer cancels`;
`confirmed -> cancelled: Buyer or staff cancels`). **Accepted.**

`cancel_by_buyer` acts on one seller order of the buyer's own order, from
`placed` or `confirmed` only; once the seller has marked it `ready` the buyer
goes through staff (not built). The stock returns, the shipment and intent are
cancelled, and the seller's order handlers are told. The reason is optional
and stored as `closed_reason`.

## D-041 Who sees whose phone number, and when

**Follows** blueprint C.5. **Accepted.**

`contact_visible(status, confirmed)`: both sides see each other's phone only
after the seller confirmed, and not once the part ended without a handover
(declined, expired, cancelled). The seller then sees the address snapshot's
recipient name, phones, landmark, pin and driver notes; the buyer sees the
seller's contact phone and shop address. Before that the seller sees only the
zone and area, enough to decide whether it can deliver. A seller's view of an
order never includes another seller's lines, the buyer's grand total, or the
identity of a staff member or team member in the event log (events carry a
role, never a person). The `see_buyer_contact` capability (C.3) gates the
seller's side as well; Release 1's two roles both hold it.

## D-042 The commission rate is looked up at placement and copied to the line

**Follows** blueprint D.19 and J.8. **Accepted.**

`commission_bps` finds the most specific `commission_rules` row in force at
placement for the payment kind: seller, then plan, then category, then
default; the latest `valid_from` wins within a scope. The rate is written to
`order_items.commission_bps` and never recalculated; the seller's order view
shows the resulting fee in birr. No rule exists today, so every line carries
0, which is the blueprint's rule for direct orders in year one: the zero is
true because no rule was created, not because the code assumes it. No route
writes `commission_rules` yet (P11, finance staff); a rule can only be
inserted by hand. The fee is charged when the seller order completes (D-045).

## D-043 An overdue fulfilment hold cancels the order and frees the stock

**Fills the gap** D-037 left open (blueprint G.9: "the worker releases
expired reservations"). **Accepted as PROVISIONAL — confirmed by the founder
on 17 November 2026 as the pilot policy; FOUNDER MAY CHANGE BEFORE LAUNCH.**

When a seller confirms, the stock stays held for `orders.fulfilment_hold_days`
(14). The worker job `orders.cancel_overdue_fulfilment` (every ten minutes)
finds a seller order that is still `confirmed` or `ready` when that hold
expires, cancels it as the system with reason `fulfilment_hold_expired`,
releases the stock, cancels the shipment and the payment intent, and tells the
buyer and the seller's order handlers. A part that is `out_for_delivery` or
`delivery_failed` is never touched by the hold: the goods are on the road, and
the diagram allows no cancellation from there anyway.

Why cancel rather than only warn staff: the hold exists to bound how long a
shop's stock can be tied up by an order nobody packs, and a reservation that
is released while its order stays open would break the one invariant the
stock tests enforce (reserved stock equals held reservations), so release and
cancellation have to go together. The alternative, a staff warning with the
order left open, is one setting and one job away: lengthen
`orders.fulfilment_hold_days`, or replace the job's `_move` with a
notification.

**Founder's confirmation, 17 November 2026.** The founder confirmed this as
the **provisional pilot policy**: after 14 days a part that is still
`confirmed` or `ready` is cancelled and its stock released, **subject to safe
handling of orders already out for delivery**. The job meets that condition
by construction: it selects only `confirmed` and `ready` parts, so a part
that is `out_for_delivery` or `delivery_failed` is never touched, and the
state diagram allows no cancellation from those states in any case. The test
`test_an_overdue_fulfilment_hold_cancels_the_order_and_frees_the_stock`
dispatches one part and lets the hold of the other expire: only the waiting
part is cancelled, and the parcel on the road keeps its stock held. The
founder may change the policy before launch; to do so, change
`orders.fulfilment_hold_days`, or replace the job's `_move` with a
notification to staff, and update this entry and D-053.

## D-044 The handover code is derived, compared in constant time, and locks after five

**Follows** blueprint C-15, D.13, D-011 and G.7 (`confirm_delivery`).
**Accepted.**

`handover_code(shipment)` is `derive_numeric_code("handover", shipment.id,
shipment.code_version)`: six digits from the server secret. No column holds it
and no log prints it; the buyer's own order page shows it from `ready` until
the handover (`AWAITING_HANDOVER`: `ready`, `out_for_delivery`,
`delivery_failed`), to the signed-in buyer only. The seller's views, the staff
orders desk and every list leave it out.

`confirm_delivery` compares the entered code with `hmac.compare_digest`. A
wrong code raises `handover_attempts`, and **the count is committed before
the request fails**, as login codes do (`verify_otp`), so a failed request
cannot be a free try. At `MAX_HANDOVER_ATTEMPTS` (5, also a CHECK constraint)
the shipment is locked: the right code is refused too, until staff with
`intervene_in_orders` call `reissue-code`, which raises `code_version` (the
old code is dead) and restarts the count, audit-logged with a reason. Twenty
wrong codes at the same instant count exactly five: the seller order's lock
serialises them.

A rider order is handed over only from `out_for_delivery`; a collection order
straight from `ready` (`ready -> delivered`), and it is never dispatched
(`collection_order`). Delivery sets `delivered_at` and
`problem_window_ends_at = now + orders.problem_window_hours` (72).

## D-045 Completion commits the stock and charges the fee; the ledger gets only a non-zero fee

**Follows** blueprint G.6, G.7 (`complete_seller_order`), G.9, G.10 rule 4
and J.8. **Accepted.**

`complete_seller_order` runs under the seller order's lock, from `delivered`
only, by the buyer at once (`confirm-received`) or by the worker job
`orders.complete_after_problem_window` (every five minutes) once
`problem_window_ends_at` has passed. It commits each held reservation in
ascending offer id through `markx.offers.service.commit_stock` (the only code
that lowers `on_hand`), marks the reservation `committed`, and then writes one
`fee_charges` row: item value is the seller order's goods total, the amount is
the sum over lines of `line_total × commission_bps` rounded half up to a
santim (`Money.portion_bps`), never including the delivery fee. The rate is the
one copied onto the line at placement (D-042); nothing is looked up again.
`seller_orders.commission_santim` holds the same figure and the seller's view
shows it as `fee_santim` once completed.

The ledger: `markx/payments/ledger.py` posts one balanced transaction per
charge, `fee:{seller_order_id}` as its idempotency key, debiting
`seller_receivable:{seller_id}` (an asset: what the seller owes MarkX on
direct orders) and crediting `commission_income`. Accounts are created on
first use. A zero fee posts nothing, because a ledger entry must be above zero
(G.8 rule 1) and an empty transaction is noise; the `fee_charges` row still
records that the zero was charged. The device cap per order (`cap_santim`,
J.8 "[A]") is not applied yet: no rule carries one, and `cap_applied` stays
false. The reversal on refund is for the dispute work. Nothing here moves
money (G.10 rule 1): the receivable is invoiced outside MarkX until payouts
exist.

The parent order's derived status (D-038) reads `completed` as soon as every
part has been handed over, even while one is still `delivered` and inside its
problem window. That is the rule as written in session three and tested; it
is kept, and the buyer's page shows each part's own status beside it.

## D-046 A direct payment is the seller's word, recorded with the server's time

**Follows** blueprint D.12 (Release 1). **Accepted.**

`record_direct_payment`: a member who handles orders, on the seller's own part
while it is `confirmed`, `ready`, `out_for_delivery`, `delivery_failed`,
`delivered`, `completed` or `disputed` (`PAYABLE`), once. It writes
`paid_method` and `paid_at` (the server's clock, never a time from the
browser), moves the payment intent to `succeeded` with the method and
`settled_at`, adds a `payment_attempts` row marked `recorded_by: seller`, and
audit-logs the action with the amount. The seller order's status does not move:
`paid` is the Protected-prepay state and a direct order never enters it. A
screenshot proves nothing and no redirect is involved; this is a deliberate
action by a signed-in member, kept as exactly that. Staff cannot record it
yet (P11).

## D-047 Failed deliveries, retries and returns

**Follows** blueprint G.6 and J.10. **Accepted.**

`report_delivery_failed` (`out_for_delivery -> delivery_failed`) needs a
reason, kept on the shipment and in the tracking event; the handover code
stays live for the retry. `seller_dispatch` from `delivery_failed` is the
retry: the first `dispatched_at` is kept, the failure reason cleared.
`return_to_seller` (`delivery_failed -> returned`) releases the held stock
through `_release_everything`, cancels the pending payment intent and marks
the shipment `returned`; the reason becomes `closed_reason`
(`CLOSED_WITH_REASON`). Contact details stay visible after a return, as
session three's rule already said: the two sides may still need to speak.
Staff may dispatch (`/admin/orders/seller-orders/{id}/dispatch`, for a partner
courier or on a seller's behalf) and find any order by its code
(`/admin/orders/{code}`, `find_orders`); the dispatch board itself is P11.

Every shipment change goes through `_track`, which sets the shipment's status
and writes the `tracking_events` row with a source (`seller`, `staff`,
`system`, never a person's name) in the same transaction. The shipment is
locked after the seller order with `key_share=True`: tracking events point at
it, so a plain `FOR UPDATE` would meet D-027 again.

## D-048 The tracking link: sixty days, signed, no code, no name

**Follows** blueprint D.14 and C-10. **Accepted.**

`issue_tracking_link(order)` returns
`/api/v1/track/{order_id}?expires=...&signature=...`, the signature being
`sign("order-tracking-link", order_id, expires)` at 43 characters (256 bits),
the same scheme as document links (D-021). It lives sixty days from issue:
longer than a fourteen-day hold, a delivery and a 72-hour problem window, with
time to read the message. The buyer's "placed" notification carries the path
for the Telegram or SMS message, and the signed-in order page carries a fresh
one. The staff desk and the seller views never carry it.

`GET /track/{order_id}` needs no sign-in and answers `no-store`.
`open_tracking_link` compares the signature in constant time, refuses an
expiry in the past or further ahead than any link is issued for (so a forged
"never expires" link fails even if the secret leaked once), and gives one
answer, `404 tracking_link_invalid`, for a forged, expired or retargeted link
and for an order that does not exist. `tracking_view` is the buyer's page with
four things removed: the handover code, the recipient's name, phones, pin and
notes (the address keeps only zone, area and city), the action flags
(`can_cancel`, `can_confirm_received` are false), and the link itself. The
seller's and rider's contact appear under the same rules as on the signed-in
page (D-041). Reporting a problem from the page is the dispute work.

## D-049 The next-best offer: the product page's ranking, minus the seller that failed

**Follows** blueprint C-26 and D.11. **Accepted.**

When a seller declines its part or lets it expire, `_suggest_next_best` looks,
for each line, for the best offer **in stock** for the **same variant** from
**another seller**, using `product_offers` itself (D-029) with the buyer's
delivery zone from the order's address snapshot. So the suggestion is always
the offer the product page would put first among the remaining sellers; there
is no second ranking to drift. The failed seller is left out even though its
stock has just been released. One notification per line that has an
alternative, template `order.next_best_offer`, carrying identifiers only
(order, seller order, line, variant, product slug, offer). No price is put in
the message: it may have changed by the time the buyer reads it.
`GET /me/orders/{order_id}/seller-orders/{seller_order_id}/alternatives`
reads the same suggestion live for the order page, and answers an empty list
unless the part is `declined` or `expired`.

Nothing is reserved and nothing is re-ordered automatically: the buyer
decides, and buys through the normal cart and checkout. The requested
quantity is not checked against the alternative's stock beyond "in stock",
because buyers never see a seller's exact count (D-029); checkout does the
real check.

## D-050 Problems on a delivered order: reported in the window, decided by staff, no money moved

**Follows** blueprint D.17, G.6, G.7 (`open_dispute`, `resolve_dispute`),
C-16, S-16, AD-09. **Accepted, with two provisional parts below.**

- `open_dispute`: the buyer, on their own part, only while it is `delivered`
  and before `problem_window_ends_at`. `delivered -> disputed` through
  `_move`, and one `dispute_cases` row with the problem type, the buyer's
  words and a decision due 48 hours later (`orders.problem_decision_hours`,
  the blueprint's [A] figure). The worker's completion job selects only
  `delivered` parts, so a disputed part waits for staff for as long as it
  takes. The stock stays held meanwhile.
- Each side may add to an open case (`dispute_messages`): the seller through
  `/seller/{seller_id}/orders/{id}/problem/reply` (the case becomes
  `seller_responded`), the buyer through `.../problem/messages`. Everyone
  sees authors by role, never by person. A decided case accepts nothing.
- `resolve_dispute`: staff with `handle_cases` (super admin, operations,
  support: blueprint C.4), always with a written reason, audit-logged as
  `dispute.resolve`.
  - `no_action`: `disputed -> completed` through `complete_seller_order`,
    exactly as any completion: stock committed, fee charged.
  - `seller_refunded`: `disputed -> refunded`. MarkX holds no money; this
    records that the seller returned the buyer's money directly (G.6).
- **No fee is charged on a refunded part, so there is nothing to reverse.**
  The fee is charged only at completion (D-045) and the diagram has no arrow
  from `completed` to `refunded`: a refunded part never completed.
  `fee_charges.reversal_ledger_transaction_id` therefore stays unused in
  Release 1. It is needed only if a later release lets a completed order be
  refunded, which would also need a new arrow in the diagram (a migration).
- The seller order's lock guards the case: every operation on a case takes
  the seller order row first, so the case row itself is never locked and
  nothing new enters the lock order.
- The public tracking page shows the `disputed` status and never the case
  text. Photos (C-16) wait for the image pipeline. A seller's payment record
  made before the refund stays as recorded (it was the seller's word, D-046);
  the case's decision is the record that the money went back. There is no
  `refunds` table yet; it arrives with Protected payments (Release 2).

**PROVISIONAL — FOUNDER MAY CHANGE BEFORE LAUNCH** (both are easy to change;
the founder approved both as provisional on 17 November 2026, D-053):

1. **What happens to the stock on a refund.** Staff tick "the goods went back
   to the shop" (`goods_returned`). If ticked, the held units go back on sale;
   if not (lost, damaged, kept by the buyer), they leave the shop's count.
   *Other options:* always take them off the count and let the seller add
   stock back by hand; or hold returned goods for inspection before resale.
   It is one branch in `resolve_dispute`.
2. **Who decides, and how fast.** Support staff may decide alone, including a
   refund outcome, and the target is 48 hours. The blueprint asks for a
   second approver only for money MarkX moves, which Release 1 never does.
   *Other option:* require operations or finance for a refund outcome; it is
   one line in the route's permission.

## D-051 Search documents are rebuilt through the outbox, with an hourly safety net

**Follows** blueprint F.7 step 4 and F.8 ("rebuilding search documents" is a
worker job). **Accepted.**

One `search_documents` row per approved product, derived entirely from the
catalogue and the live offers (the same visibility rules as the product page:
active offer, trading seller at the publishing level, active variant).
`rebuild_document` is idempotent and reads the database as it is when it
runs; it deletes the document of a product that is no longer approved.

A change that can alter a document writes an outbox row (`search.rebuild`,
the product id) **in the transaction that made the change**. The rebuild
therefore runs only after that change is committed and always sees it. A
comparison of `updated_at` stamps would have been simpler, but can miss a
transaction that started before a rebuild and committed after it (D-028).

Where the rows come from:

- **A SQLAlchemy `before_flush` listener** (`markx/search/service.py`)
  catches every ORM change to the columns a document is built from: offers
  (status, price, condition, price confirmation, variant, seller), products
  (status, category, brand, model, specs, merge), variants, translations,
  aliases, and sellers (status, verification level). New code that changes
  those through the ORM is covered without remembering to.
- **Explicit calls** where the ORM does not see the change: the Core upsert
  of product names, the bulk price check-in and the bulk stale-offer job.
- **Stock** queues only when an offer goes **in or out of stock**
  (`_movement` in `markx/offers/service.py`): a document holds "in stock"
  and the lowest in-stock price, so a count moving from five to four changes
  nothing. Checkouts therefore add no outbox rows in the common case.
- **`search.rebuild_all`**, hourly, rebuilds every document: it repairs
  anything a change path missed (a brand or category rename today), fills an
  empty table on first run, and keeps `popularity` (units in completed
  seller orders) current.

Search rebuild rows share the outbox with notification pushes. One test that
counted all outbox rows against notifications now counts the push topic only.

## D-052 How a query matches and ranks

**Follows** blueprint D.8 and F.7 steps 5 and 6. **Accepted; the thresholds
are starting values for the golden-set tuning P8 asks for.**

The query is normalised exactly as documents are (`normalize_text`), cut to
eight words, and expanded by staff synonyms: a synonym for the whole query or
for one of its words gives an extra wording. A product matches a wording in
one of three ways, which are also the first ranking key:

1. **words** (tier 3): every word is a prefix of a document word (`simple`
   full-text vector with `:*`);
2. **sound** (tier 2): every query skeleton is among the document's skeleton
   keys (D-015), and words without a skeleton (model numbers) still match by
   prefix;
3. **letters** (tier 1): **every** query word has `word_similarity` of at
   least 0.45 to the document. Per word, not for the whole query: tested,
   "phones samsung" matched the Tecno on "phones" alone when the whole query
   was compared.

Then: in stock, a fresh price (D-029's sink rule), the best seller level, the
lowest in-stock price, popularity, and closeness. Sorting by price or by
freshness puts that key first and keeps the rest. "Total cost to the door"
(C-03) needs the buyer's zone and the delivery rates per offer; it is not in
the document yet and is not offered as a sort. Filters: category (with its
sub-categories), brand, condition, price range, seller level, in stock.
Rating and delivery speed wait for reviews and per-offer delivery data.

Every first page of a non-empty query is logged in `search_queries` with
its result count (later pages and suggestions are not). With no result, "did
you mean" offers up to three products that match at least one word, closest
first. The empty-result product-request form (`POST /product-requests`, ten
an hour from one address) stores the request for catalogue staff. Staff with
`tune_search` read the zero-result report and manage synonyms, audit-logged.

Not verified: the P8 criteria themselves (85% of a golden set of 100 real
queries in the top three; 95% of queries under 300 ms). Both need real
queries and a real-sized catalogue. The trigram match does not use the
trigram index (it compares per word with a threshold), which is fine at
pilot scale; F.7 names the point to move to a dedicated engine.

## D-053 The founder's provisional approvals of 17 November 2026

**Recorded** on the founder's written instruction. Everything in this entry is
**PROVISIONAL — FOUNDER MAY CHANGE BEFORE LAUNCH**. None of it is a settled
legal or business requirement; no engineer may describe it as one.

**Approved as provisional:**

1. **Refunds and stock** (D-050, part 1). When staff record that a seller
   refunded a buyer, the units go back on sale **only when staff confirm the
   goods have physically returned to the shop** (`goods_returned: true`).
   Otherwise they leave the shop's count. To change it: the one branch in
   `resolve_dispute`, `markx/orders/service.py`.
2. **Who decides a problem** (D-050, part 2). Staff with `handle_cases`
   (super administrator, operations and **support**) may decide alone, with a
   **48-hour** target (`orders.problem_decision_hours`). To change who: the
   `CaseHandler` permission in `markx/orders/router.py` and the
   `HANDLE_CASES` row in `markx/accounts/permissions.py`. To change the
   target: the setting.

**Kept as documented, unchanged, and easy to change** (the founder asked that
these stay visible; their F- entries below remain open and no recommendation
was implemented):

| Item | What the code does today | Where it changes |
| --- | --- | --- |
| TIN format (F-03) | Exactly ten digits after removing spaces and dashes | `_TIN` and `_clean_tin` in `markx/sellers/service.py` |
| Seller verification for used goods (F-04) | Every `used` offer needs Level 2, in every category | `USED_GOODS_MIN_LEVEL` in `markx/offers/service.py` |
| A rejected applicant (F-05) | Needs a fresh invitation | invitation use in `markx/sellers/service.py` (D-019) |
| Ownership transfer (F-02) | Not built: no route transfers a store | to be built once decided |
| Document storage (F-01) | Local disk on a laptop only; refuses staging and production | `get_private_storage` in `markx/core/storage.py`: one new adapter class (note of 19 November 2026: that adapter now exists, the S3 and R2 store of D-090; F-01 itself is still open) |
| Fulfilment hold (D-043) | A part still `confirmed` or `ready` 14 days after confirmation is cancelled and its stock freed; a part out for delivery is never touched. **Confirmed by the founder on 17 November 2026 as the provisional pilot policy** | the setting `orders.fulfilment_hold_days`, or the job `cancel_overdue_fulfilment` |
| Merged products' offers (F-06), lifting a takedown (F-07) | As their F- entries say | as their F- entries say |

## D-054 The search golden set: a file the founder fills, a command that scores it

**Follows** blueprint P8 completion criteria. **Accepted.**

`markx/search/evaluation.py` scores real queries against the real search, as
a buyer would run them, and writes nothing (no query is logged; the session
is rolled back). The file is CSV with four columns: `query` (exactly as
typed), `expected` (the meant product's slug, or several separated by `|`),
`kind` (`amharic`, `english`, `latin_amharic`) and `source` (where it came
from, without names or phone numbers). `apps/api/search_eval/golden_queries.template.csv`
is the empty template with instructions.

The report gives the share with a right answer in the top three, per kind,
the 95th-percentile and slowest time per search, every miss with what came
back instead, and every expected slug that names no searchable product (a
mistake in the file or the catalogue, counted as a miss and listed). **It
never calls a set valid below 100 queries**, nor one missing a kind, and
says so. Time is measured around the whole search call, so it is an upper
bound on the blueprint's "database time". Exit status 0 only when the
criteria are met on a valid set.

The tests use a file marked SYNTHETIC (`tests/fixtures/search_eval_synthetic.csv`)
to check the evaluator's arithmetic. **No real query exists in the
repository, and the 85% target has not been measured.** Real queries belong
in `search_eval/golden_queries.csv` once the founder collects them; they
carry no personal data by construction.

## D-055 The web app: one Next.js app, server-rendered, holding no business rule

**Follows** blueprint F.1, F.5, F.16, F.17 and I. **Accepted.**

`apps/web` is one Next.js app (16.4.6, React 19.3.1, TypeScript 5.9.3 in
strict mode, Tailwind CSS 4.3.5, ESLint 10 with Next's configuration,
Vitest 5.1.0), versions read from the npm registry on 17 November 2026.
TypeScript 5.9.3 rather than 7.0.2 because `openapi-typescript` declares
support for TypeScript 5 only.

- **Languages in the address.** Every page is under `/am` or `/en`;
  `src/proxy.ts` sends any other address to the language chosen last
  (cookie `markx_lang`) or Amharic. Text lives in `messages/am.json` and
  `messages/en.json`; a unit test fails if their keys or placeholders differ.
  The Amharic was drafted by an AI agent and needs a native editor (I.3).
- **Route groups.** `(shop)` holds the storefront; the seller and admin
  dashboards get their own groups under the same languages.
- **Reads on the server, never cached.** Pages are server components that
  call the API directly (`MARKX_API_ORIGIN`, default `http://127.0.0.1:8000`)
  with the visitor's cookies and `cache: "no-store"`. Cache Components is
  off. A price is never served from a cache; edge caching of public pages
  (F.1, 60 seconds) is a deployment decision for later.
- **Actions in the browser, same origin.** Changes (cart, sign-in, checkout,
  seller actions) are sent from the browser to `/api/v1/...` on the page's
  own origin; `next.config.ts` rewrites `/api/*` to the API in development,
  and the reverse proxy does it in production (F.5). So the API's own
  `HttpOnly` session cookie, CSRF token and origin check work unchanged.
  `src/lib/api/browser.ts` adds `X-MarkX-Client` and `X-CSRF-Token`.
- **Works before script.** Search, filters, paging, the variant choice and
  the delivery-area choice are plain links and GET forms. Actions that change
  data need script today; doing them as server actions so they work without
  it is a later step.
- **Types from the API.** `scripts/export_openapi.py` writes the API's
  OpenAPI description to `apps/web/src/lib/api/openapi.json`;
  `openapi-typescript` generates `schema.d.ts`; `openapi-fetch` uses it.
  CI fails if either copy is stale.
- **Design tokens** from I.3 are the Tailwind theme in `src/app/globals.css`:
  Ink, Paper, Adey, Highland (verified and protected only), Clay, Slate,
  Line; system fonts; 12-pixel cards; the tibeb line on the header and footer.
- **Page weight (F.1).** Measured on the production build on 17 November
  2026: about 138 to 142 KB of JavaScript transferred, compressed, on the
  home, search and product pages. That is the baseline the blueprint asks
  the first milestone to record; the budget is the baseline plus at most
  30 KB of page-specific script. No automated check yet.

## D-056 Demo data for a laptop, created through the real API

**Accepted.** `apps/api/scripts/seed_demo.py` (`uv run python -m
scripts.seed_demo`) fills a local database with a demo catalogue (five
phones), three delivery zones, three approved demo shops with offers, and a
demo buyer, all through the API in-process, so every rule, audit row and
search document is produced by production code. It refuses to run unless
`MARKX_ENV` is `local`, and does nothing if its staff account exists. The
shops, people, numbers and prices are made up and say so; none of it may be
loaded into staging or production. It prints the demo staff password and
authenticator secret for that laptop only.

## D-057 Review fixes in search: the typo match uses its index, rebuilds of one product take turns, repeated golden queries count once

**Follows** D-051, D-052, D-054. **Accepted.** Found in the seventh
session's independent review (a parallel backend session; the web app was
not touched).

1. **The typo tier scanned every document.** `word_similarity(word,
   search_text) >= 0.45` cannot use an index, and because it is OR-ed with
   the word and sound tiers, every search fell back to reading the whole
   `search_documents` table. It is now written `word <% search_text` with
   `pg_trgm.word_similarity_threshold` set to `LETTER_MATCH` for the
   transaction (`set_config(..., true)`), which the existing trigram GIN
   index answers. Same rule, same threshold (pg_trgm compares with `>=`;
   checked). Measured once, on a throwaway table of 50,000 **synthetic**
   rows on a development container: 322 ms before, 41 ms after, for the
   three-tier condition alone. That is a laptop measurement of the
   condition, not the P8 timing criterion, which still needs real data at
   real size. Test: `test_a_typo_match_is_answered_by_the_trigram_index`
   (fails on the old form).
2. **Two rebuilds of one product could leave a stale price.** A rebuild
   that read the offers before a change committed could write after the
   rebuild queued by that change, keeping the old "from" price until the
   hourly job (two workers, or the hourly job against the outbox).
   `rebuild_document` now takes a transaction-scoped advisory lock on the
   product first (`pg_advisory_xact_lock(0x4D585352, hashtext(id))`), so
   the second rebuild waits and then reads the committed state. Test:
   `test_a_rebuild_that_read_older_offers_never_writes_last` forces exactly
   that interleaving and fails without the lock.
3. **Repeated golden queries counted towards the 100.** A file of four
   queries repeated 25 times was called a valid set. Rows whose queries
   normalise alike run the same search, so they now count once towards
   validity (`distinct_queries` in the report; each repeat is named in the
   notes). All rows are still scored. The arithmetic test now uses 100
   distinct SYNTHETIC queries; a new test shows repeats count once.

Reviewed with no defect found: dispute opening, messages and decisions
(seller-order lock, buyer and seller scoping, no fee on a refund, payment
intents cancelled on both refund paths), the next-best offer (buyer-scoped,
only for declined or expired parts, the failing seller excluded), seller
isolation (`require_seller`, `_own_seller_order` on every seller order
action), and the worker's outbox and job locking.

Noted, not changed: `GET /search` writes one `search_queries` row per first
page and has no rate limit; a flood of searches grows that table. A limit
or sampling is a product decision for later (blueprint D.8 asks for every
query to be logged).

## D-058 Containers for a laptop: one API image, a Compose file, nothing deployed

**Follows** blueprint P1 ("container setup") and F. **Accepted.** No cloud
resource, registry or deployment was created; the founder's AWS was not
touched.

- **One image for the API and the worker** (`apps/api/Dockerfile`):
  `python:3.13-slim-bookworm`, dependencies from `uv.lock` exactly
  (`uv sync --locked --no-dev`; uv 0.11.32 from PyPI), the code and the
  migrations, run as the unprivileged user `markx`, no test tools inside, a
  health check on `/api/v1/healthz`. The default command is the API; the
  worker is `python -m markx.worker`, migrations `alembic upgrade head`. No
  secret is baked in: configuration is `MARKX_*` at run time. The base image
  is a build argument (`PYTHON_IMAGE`) so a mirror of the same image can be
  used when Docker Hub limits pulls.
- **`infra/compose/compose.yaml`**: PostgreSQL 17 with the built-in C.UTF-8
  locale; on an empty volume `initdb.sh` runs `infra/postgres/bootstrap.sh`,
  so the roles are the same as everywhere else; a one-shot `migrate` service
  (as `markx_migrator`); then the API and the worker (as `markx_app`). Every
  port is bound to 127.0.0.1. **The web app is left out on purpose**: it was
  being built by another session at the time, and adding it is a small,
  separate step for whoever owns `apps/web`.
- **CI** gains a `containers` job: the Compose file is valid, the image
  builds, runs as `markx`, holds no pytest, and loads the API, the worker
  and alembic.
- **Verified on 17 November 2026** in a development container: the image
  built; `compose up` brought PostgreSQL to healthy, the migrations exited 0,
  the API reported `{"status":"ok","database":"up"}`, the worker ran all six
  jobs, the demo data loaded from the host, and a typo search ("samsnug")
  found the Samsung Galaxy A16 through the worker-built index. The stack was
  then removed with its throwaway volumes.

## D-059 Search is throttled per network address

**Follows** blueprint H.2 ("throttles on search"), D.8 and F.3. **Accepted.**

`GET /search` and `GET /search/suggest` count each request against the
caller's network address in the PostgreSQL rate-limit counters, in one-minute
windows, before the search runs. Past the limit the API answers 429
`rate_limited` with `retry_after_seconds`; the refused search is neither run
nor logged. The limits are settings staff can change:
`search.requests_per_ip_per_minute` (default 120) and
`search.suggestions_per_ip_per_minute` (default 300, counted apart, because
suggestions follow typing). Every first page is still logged (D.8 says
"every query is logged"), so the throttle is also the bound on what one
address can write to `search_queries` and to the zero-result report.

Not done, on purpose: no per-session limit for searches (the address limit
and the edge's bot protection cover it), and no pruning of old
`search_queries` or `rate_limit_counters` rows, because deleting data needs
the founder's approval. Both tables grow by at most one row per search, or
per address and minute. A retention period for both is listed for the
founder below (F-08).

## D-060 The completion job completes each order on its own

**Follows** G.6, G.7 and F.8 ("a job that keeps failing raises an alert").
**Accepted.**

`complete_after_problem_window` used to complete every due seller order in
one transaction, so one order that could not complete (a bug, a stock row
out of line, a deadlock) undid all of them, run after run. Each order now
completes in its own savepoint. The database's commit-time checks (the
balanced ledger and the event for every status change, all four declared
`INITIALLY DEFERRED`) are run inside that savepoint with `SET CONSTRAINTS
ALL IMMEDIATE`, then set back to deferred; without it a violation found only
at the job's commit would still undo every order. A failed order stays
`delivered`, keeps its stock held, is logged at ERROR with its id, and is
tried again on the next run. The job's result counts completed orders only.

The two expiry jobs (`expire_unanswered`, `cancel_overdue_fulfilment`) keep
one transaction for their batch: they release stock for all their orders in
one ascending offer-id pass, which is the lock order checkout relies on
(D-027), and splitting it per order would break that order. Tested by
`test_one_order_that_cannot_complete_never_blocks_the_others`, for an error
raised at once and for an unbalanced ledger posting found only at commit;
both fail on the old code, and the second fails without the
`SET CONSTRAINTS` line.

## D-061 The API description: the back end's copy is exact, the web app's may lag behind additions

**Supersedes** the CI rule of D-055 that the web app's copy must equal the
API byte for byte. **Accepted**, for as long as the back end and the web app
are built by separate sessions.

The back end now keeps its own copy, `apps/api/openapi.json`, written by
`uv run python -m scripts.export_openapi openapi.json`; CI and a test check
it exactly, so every API change appears in review. The web app's copy
(`apps/web/src/lib/api/openapi.json`) is checked by
`scripts/check_openapi_copy.py`: every path, method and schema it contains
must be unchanged in the API, and so must its top-level sections; routes and
schemas the API adds are allowed and listed. So the back end can add
endpoints without editing `apps/web`, and any change that would break the
web app's generated types still fails CI. The web app's owner regenerates its
copy (`export_openapi ../web/src/lib/api/openapi.json`, then `npm run
gen:api`) to use the additions. Changing an existing route or schema still
needs both sides in one change.

## D-062 The picture pipeline: cleaned at upload, rendered by the worker, private evidence

**Follows** blueprint F.6, D.5, D.26 (image sizes), S-06, C-16, AD-03, H.2
and the P5 criterion "images are served as small WebP files with no
location data". **Accepted.** Migration `0008`.

- **Upload.** Staff who curate the catalogue add catalogue pictures
  (`POST /admin/catalog/products/{id}/images`); a seller member who manages
  offers adds a "real photo" of a product its store has an offer on
  (`POST /seller/{seller_id}/products/{id}/photos`). The bytes are decoded
  and written out again (`sanitize_image`), so only JPEG, PNG and WebP
  pictures pass, and the camera's EXIF, including location, never reaches
  storage. Uploads are capped by `images.max_upload_bytes` (8 MB; the phone
  compresses first, S-06), read one byte past the cap and no further, and
  rate-limited. Limits per product: `images.max_catalogue_per_product` (12)
  and `images.max_real_photos_per_seller` (6), held under a per-product
  advisory lock so two uploads at once cannot both pass. Answer: 202, the
  picture `processing`.
- **Render.** The clean copy is kept privately as the source and the outbox
  queues `images.render` in the same transaction. The worker renders WebP in
  two fixed sizes: a thumbnail within 320 pixels and 30 KB, a main picture
  within 1,200 pixels and 150 KB (D.26), lowering quality and then size
  until each fits, upright (the camera's rotation applied), with no EXIF,
  XMP or ICC data. Then `ready`. A source that cannot be rendered is marked
  `failed` (final, with its reason); a storage error is retried by the
  outbox.
- **Showing.** `GET /catalog/products/{slug}/images` lists ready catalogue
  pictures in order, then ready real photos of stores that may publish
  (active, at the publishing level), each with its store. A merged product
  shows its survivor's; a draft shows nothing. Public files live in public
  storage under unguessable keys. On a laptop the API serves them at
  `/api/v1/media/...` (dev tools only, immutable cache, no cookies); on a
  real server they come from the CDN's cookieless domain
  (`MARKX_PUBLIC_MEDIA_BASE_URL`), and the public storage adapter, like the
  private one, refuses to run there until a real bucket adapter exists
  (F-01).
- **Moderation.** Staff who moderate listings (super administrator,
  operations, catalogue) remove any picture with a written reason
  (`POST /admin/catalog/images/{id}/remove`); a seller withdraws its own.
  Nothing is deleted: the row keeps who, when and why, and the audit log
  has before and after.
- **Problem photos (C-16).** The buyer, and separately the seller's order
  handlers, add up to `images.max_problem_photos_per_side` (5) photos to an
  open problem. They are rendered at once to one private WebP (1,600 pixels,
  600 KB: evidence keeps detail), never shown publicly, and opened only
  through a link that works for five minutes, for the person it was issued
  to, who must still be the buyer, an order handler of that seller, or staff
  who handle cases. Staff views are audit-logged. `problem_photos` is
  append-only for every role, like the history tables.
- **Not done:** the product card and product page do not carry picture
  addresses yet, because adding them changes existing response schemas the
  web app types (D-061); the web app reads `/catalog/products/{slug}/images`
  until both sides change together. Pictures on order lines
  (`order_items.image_key`) and on reviews are not wired. No real bucket or
  CDN adapter.

## D-063 Backups: an encrypted dump, a restore that never overwrites, a drill in CI

> **Superseded by D-094** (18 November 2026) for everything but the legacy
> restore: the CBC format, `backup.sh`, `scheduled.sh` and `drill.sh` are
> gone; `restore.sh` lives on as `infra/backup/restore-legacy-cbc.sh`.

**Follows** blueprint F.13, H.2 (backups) and the P2 deliverable "a nightly
encrypted backup and a scripted restore". **Accepted.** Nothing is uploaded
anywhere; no cloud resource was created.

- `infra/backup/backup.sh DBNAME` writes `pg_dump` in custom format, owners
  and grants included, piped straight into AES-256 encryption (`openssl enc
  -aes-256-cbc -pbkdf2`, 600,000 iterations) and a SHA-256 checksum file.
  It refuses a passphrase shorter than 32 characters, or one kept inside the
  backup directory, and never writes an unencrypted dump. It deletes nothing
  unless `--keep-days N` is given, which removes only its own older backup
  files (the blueprint keeps 30 days; PROVISIONAL — FOUNDER MAY CHANGE
  BEFORE LAUNCH).
- `infra/backup/restore.sh FILE TARGET` checks the checksum, refuses if the
  target database exists, creates it with the roles exactly as
  `bootstrap.sh` does, and restores in one transaction. If the restore fails
  (a wrong passphrase, a damaged file) it removes the empty database it
  created itself, and nothing else.
- `infra/backup/drill.sh DBNAME` backs up, restores into a new
  `markx_drill_<time>` database, compares the migration version and every
  table's row count, checks that the application role still cannot change
  the audit log in the copy, reports the time taken (target: four hours),
  and drops only the drill database. CI runs it on every push against the
  demo data.
- `PG_DUMP`, `PG_RESTORE` and `PSQL` choose the client commands, so the
  server's own tools can run in its container when the local client is
  older (`pg_dump` refuses a newer server). `bootstrap.sh` honours `PSQL`
  too and now reads its SQL from standard input.
- **Encryption choice (PROVISIONAL — FOUNDER MAY CHANGE BEFORE LAUNCH):**
  `openssl enc` is on every server and needs no new tool. It does not
  authenticate the ciphertext; the checksum file and `pg_restore`'s own
  format checks catch damage, not a deliberate forgery by someone holding
  the passphrase. `age` or GnuPG would add that, at the cost of one more
  tool to install.
- **Not done:** the nightly schedule and the copy away from the server are
  host settings (a cron line or systemd timer, and object storage), decided
  with deployment; uploaded files (pictures, documents) are not in the
  database dump and need their own protection once a real bucket exists
  (F.6). Restoring staging from last night's backup (P2 criterion 3) needs
  staging.

## D-064 Monitoring: the marketplace checks itself, alerts once, and reconciles daily

**Follows** blueprint F.8 ("a job that keeps failing raises an alert"),
F.12 (health, alerts to the founder's Telegram, the daily reconciliation)
and P2. **Accepted.** Migration `0009`.

- **Two scheduled jobs.** `ops.watch` every five minutes and
  `ops.reconcile` once a day, both after every other job, the watch last.
- **What the watch looks for** (`markx/ops/checks.py`): a job that failed
  three times running; a job more than 30 minutes overdue (a stuck worker);
  outbox messages that gave up in the last week, and messages waiting more
  than 15 minutes; delivered parts still not completed 30 minutes after
  their problem window (what D-060 now lets happen to one order without
  blocking the rest); unanswered parts not expired 15 minutes after their
  deadline; parts holding stock past their fulfilment hold; problems past
  their decision time; the daily SMS budget at 80% (warning) or spent
  (critical); pictures processing for over 30 minutes. Each check runs in
  its own savepoint: a check that breaks becomes a critical alert of its
  own (`ops.check_failed:<check>`) and the others still run, because the
  watch is what reports failing jobs.
- **What the reconciliation proves:** every order equals the sum of its
  parts, every part the sum of its lines; every completed part has one fee
  charge equal to its commission, and every charged fee is in the ledger
  for that amount, with debits equal to credits overall; every offer's
  reserved stock equals its held reservations.
- **Alerts** (`ops_alerts`): one open alert per key. A new finding opens
  one and sends a message; a finding that persists touches it
  (`occurrences`, `last_seen_at`) without a second message, except when a
  warning becomes critical; an alert nobody finds any more resolves and
  sends "Resolved: ...". Rows are kept. Summaries hold counts, job names and
  order codes, never a name, phone number or address.
- **Where messages go:** through the outbox (`ops.alert`), so a delivery
  failure retries. To the founder's private Telegram group when
  `MARKX_TELEGRAM_BOT_TOKEN` and `MARKX_ALERT_TELEGRAM_CHAT_ID` are set; to
  the log at CRITICAL otherwise; on a laptop and in tests also to
  `var/storage/dev/alerts.jsonl`. The group, the bot and its token are the
  founder's to create; none exists yet.
- **For an outside uptime monitor:** `GET /api/v1/healthz` (API and
  database) and the new `GET /api/v1/healthz/worker`, which answers 503
  when no scheduled job has started for five minutes. A worker that is down
  cannot alert about itself; the outside monitor must poll this. Choosing
  and configuring that monitor is part of deployment.
- **For staff:** `GET /admin/ops/status` (open alerts, every job's last
  run and error, outbox messages not done) and `GET /admin/ops/alerts`, for
  every staff role that may find orders (super administrator, operations,
  support, finance): they show counts and order codes only.
- **Not done:** an error tracker (F.12, a free-tier service with personal
  data removed) needs an account; the cloud spending alarm belongs to the
  AWS setup the founder has not approved.

## D-065 The rest of the admin back end: audit log, switches, staff, dispatch board, dashboard

**Follows** blueprint D.18, C.4 and P11 (AD-05, AD-06, AD-13, AD-14,
AD-17). **Accepted.** No migration. The web screens are the web app's
owner's to build on these routes (D-061 lists them as additions). **Changed by
D-127:** a staff account is no longer made with `POST /admin/staff`, but by an
invitation link the person accepts (`/admin/staff/invitations`); the secret of
the authenticator is shown to that person only.

| Route | What | Who (C.4) |
| --- | --- | --- |
| `GET /admin/audit-log` | The audit-log viewer: newest first, paged by id, filtered by action (a prefix ending in a dot matches a family), target, actor and time | super administrator, finance (`read_audit_log`) |
| `GET /admin/settings`, `PUT /admin/settings/{key}` | Every switch and limit with its default, value and whether this person may change it | the super administrator changes any; operations change the risk limits (AD-13) |
| `GET/POST /admin/staff`, `POST /admin/staff/{id}/role`, `POST /admin/staff/{id}/active` | Staff accounts: create (the authenticator secret is shown once), change a role, switch off and on | super administrator (`manage_staff_and_settings`) |
| `GET /admin/dispatch-board` | Parts waiting to leave a shop by rider or courier, oldest first, with the promised time and whether it is late; collection orders never appear | super administrator, operations (`intervene_in_orders`) |
| `GET /admin/dashboard?days=N` | AD-14: orders, parts by status, completed value and fees, median minutes to confirm, the share answered, delivery success, problems, live offers per product, the share of fresh prices, and the funnel from searches to orders | every role that finds orders: super administrator, operations, support, finance |

- **Risk limits** (operations may change them, C.4 "delivery zones, rates
  and risk limits"): the order value cap and open pay-at-the-door orders,
  the publishing level, the sign-in code limits and SMS budget, and the
  search throttles. Every other setting is the super administrator's.
  PROVISIONAL — FOUNDER MAY CHANGE BEFORE LAUNCH: which settings count as
  risk limits.
- **Every change is audit-logged** with before and after values: setting
  changes, staff creation, role changes, switching off and on (with the
  reason).
- **Privilege changes end sessions.** A new role or a switched-off account
  ends that person's staff sessions at once (H.2, "a new session at any
  change of privilege"). Nobody changes their own role or switches
  themselves off, and the last active super administrator can never be
  removed; staff changes take turns under an advisory lock, so two at once
  cannot leave MarkX without one.
- **No personal data on the dashboard:** counts and amounts only. The staff
  list shows a member's name and the last four digits of their phone.
- **Not done:** the problem-case log already exists (`/admin/orders/problems`);
  the reports queue (AD-16) waits for the buyer's "report a listing" form;
  review moderation (AD-12) waits for reviews; data export (C.4) and the
  weekly seller message are not built.

## D-066 Reviews and ratings: only completed orders, held when suspicious, totals in the background

**Follows** blueprint D.15, C-18, S-16, AD-12, H.4 and G.8 rule 2.
**Accepted.** Migration `0010`. The `reviews` table existed since `0001`
with no behaviour.

- **Who reviews what.** The buyer of an order item, once per item (a
  unique constraint), after its seller order is `completed` (not merely
  delivered, refunded or in dispute: D.15 "after a completed order", H.4
  "reviews only on completed orders"), for `reviews.window_days` (60)
  after completion. Nobody reviews a store they belong to, even one they
  joined after buying. Both ratings are 1 to 5; the text is optional, up to
  2,000 characters.
- **Fake-review guards** (D.15, H.4). A buyer writes at most
  `reviews.per_buyer_per_day` (10) reviews a day. A review whose text
  carries a phone number or a link (contact details that take a buyer off
  MarkX), or a buyer's review of a seller they already reviewed
  `reviews.hold_after_same_seller` (3) times in 30 days, is **held**: not
  shown, not counted, not shown to the seller, until staff publish or hide
  it. PROVISIONAL — FOUNDER MAY CHANGE BEFORE LAUNCH: the three numbers and
  the two patterns.
- **Editing.** The buyer may change the ratings and text until the seller
  replies or the window closes; the same checks run again. A review staff
  hid cannot be edited back.
- **The seller** (owner, manager and the orders role, C.3) sees its
  published and hidden reviews, without the buyer's order code, and replies
  once to a published review, rewording allowed. It cannot remove a review:
  there is no route for it.
- **Staff** who moderate reviews (super administrator, operations, support,
  catalogue: C.4) see the held queue and publish or hide any review with a
  written reason, audit-logged with before and after.
- **What the public sees** (`GET /catalog/products/{slug}/reviews`,
  `GET /catalog/stores/{slug}/reviews`): published reviews, newest first,
  "a verified buyer" with the variant, the store and the date, never a
  name, phone number or order code. A merged product's reviews show on its
  survivor's page.
- **Rating totals** (`rating_summaries`, per product and per seller: count,
  sum, how many gave each star) are derived from published reviews only.
  Every write, edit and moderation queues `reviews.recount` through the
  outbox; one recount of a subject runs at a time (an advisory lock, as for
  search, D-057); the daily `reviews.recount_all` job repairs anything.
- **Notifications:** the store's members who may reply hear of a new
  visible review (`review.received_for_seller`); the buyer hears of the
  first reply (`review.seller_replied`). The ops watch warns about held
  reviews waiting more than two days.
- **Not done:** photos on reviews (C-18 names them; the problem-photo
  pipeline of D-062 is the model to follow), ratings on the product card
  and in search ranking and filters (they change existing schemas, D-061),
  the seller rating feeding the trust level.

## D-067 Reports on listings, stores and reviews: anyone flags, staff resolve with a note

**Follows** blueprint C-30 ("a report link on every listing, review and
store"), AD-16 (the queue), C.4 and H.4. **Accepted.** Migration `0011`.
The `reports` table existed since `0001` with no behaviour.

- **Who reports what.** Anyone, signed in or not, flags a product, an
  offer, a store (by its id or its link name, as on its page) or a review,
  with a reason from a fixed list (counterfeit, prohibited, wrong
  information, offensive, fraud, spam, other) and an optional note of up to
  500 characters. Only what a buyer can see can be reported: an approved
  product, an offer that is up from an active store, an active store, a
  published review; anything else answers "not found", so the form cannot
  be used to probe for hidden things. Staff sessions are refused: staff
  act with their own tools.
- **Limits.** One open report per signed-in person and target (a unique
  index; a second tap answers `already_reported`); 10 reports an hour per
  network address and 20 a day per person. The reporter learns only that
  the report was received. A visitor's report records no identity at all.
- **The queue** (`GET /admin/reports`), for staff who "moderate reviews
  and handle reports" (C.4: super administrator, operations, support,
  catalogue): open reports oldest first, each with what its target is
  (product and store link names, a review's first words) and how many open
  reports that target has, so a much-flagged listing stands out.
- **Resolving.** Staff act with the tools that exist (take an offer down,
  hide a review, archive a product, suspend a store), then resolve the
  report as `actioned` or `dismissed` with a written note, by default for
  every open report on the same target. Audit-logged with the list of
  reports closed; every signed-in reporter is told the outcome
  (`report.resolved`). Nothing is deleted. The ops watch warns about
  reports open more than two days.
- **PROVISIONAL — FOUNDER MAY CHANGE BEFORE LAUNCH:** the reason list,
  letting visitors report without signing in, and the limits.
- **Not done:** acting on a report from the queue in one step (staff use
  the existing takedown, hide and suspend routes); a report link in the
  web app (its owner's, D-061).

## D-068 Data exports for an accountant: four CSV files, no buyer data, every export logged

**Follows** blueprint C.4 ("export data": super administrator and finance),
D.21 ("exports for an accountant"), G.10, G.11 and H.2 (data exports in the
audit log). **Accepted.** No migration.

`GET /admin/exports/{kind}?first_day=&last_day=` returns a CSV file for
whole days in Addis Ababa time (UTC+3, the same fixed zone the order
deadlines use), at most 366 days:

| Kind | One row per | What it is for |
| --- | --- | --- |
| `fees` | fee charged on a completed seller order, by completion time | MarkX's revenue in Release 1, with the seller's legal name and TIN for invoicing |
| `ledger` | ledger entry, both sides of each transaction, by posting time | the double-entry record (G.10) |
| `seller-orders` | seller order placed in the period | totals, status, the fee, how the buyer paid the seller: **no buyer name, phone or address** (G.11: an accountant needs totals, not people) |
| `seller-balances` | seller with a fee account | fees charged in the period and the balance owed at its end, read from the ledger, never recalculated (G.10 rule 5) |

- **Amounts** appear as exact birr with two decimals, made from whole santim
  with integer arithmetic ("555.00"), and as santim.
- **Spreadsheet safety.** Text a seller typed (legal name, TIN, closing
  reasons, ledger descriptions) that starts with `=`, `+`, `-`, `@`, a tab
  or a carriage return gets a leading apostrophe, so a spreadsheet shows it
  instead of running it (OWASP "CSV injection"). The file starts with a
  UTF-8 byte-order mark so Amharic names open correctly.
- **Every export is audit-logged** (`data.export`, with kind, period and
  row count) and sent with `Cache-Control: private, no-store`.
- Built in memory: fine for Release 1's volumes (a year of a pilot is
  thousands of rows). Streaming and an export history are for later.
- **Not done:** seller statements (S-14, AD-11) are Release 2; payouts and
  refunds have no rows to export in Release 1.

## D-069 The takedown queue: every listing under a staff hold, with its reason

**Follows** blueprint D.18 (AD-03), C.4 and D-032. **Accepted.**

`GET /admin/offers/held` lists the offers under a staff takedown, newest
takedown first, for `moderate_listings` (super administrator, operations,
catalogue). Each row has the store, the product and version in the asked
language, the condition, the price, when it was taken down and the reason
staff gave (read from the latest `offer.staff_remove` audit entry). A
seller's own removal is not in it. Paging by cursor (`before`, the last id of
a page); a cursor that is not a held offer (lifted since, or never one) ends
the list instead of starting it again, so a client cannot loop. It is where
`POST /admin/offers/{id}/restore` is used.

The ninth session's own audit-log route was dropped before it was pushed:
D-065's `GET /admin/audit-log` already does that job and is the one the web
app uses.

## D-070 The admin dashboard shows each role only its own queues, in words

**Follows** blueprint I.4 ("queues first"), C.4 and D-055. **Accepted.**

- **One menu table** (`apps/web/src/app/[lang]/admin/(desk)/menu.ts`): each
  queue with the capability that opens it, the same capability the API
  checks. The admin home sends a person to the first queue their role may
  open. Before this it always sent them to Problems, which catalogue and
  finance staff may not open. A role with no queue sees a sentence saying
  so; a page opened by its address that the API refuses says so too, instead
  of showing an empty list.
- **Codes in words.** Staff roles, seller statuses, review states, document
  and product statuses and actor types are shown through `codeLabel` and the
  `labels` group of both message files; a code the app does not know yet is
  shown as it is rather than hidden. A unit test lists every code the API
  defines and fails if one has no words in either language.
- **New screens**, each behind its capability: product proposals
  (`curate_catalogue`: approve, turn down with a note, or merge into an
  approved product), invitations (`review_sellers`: invite a phone number,
  withdraw an open invitation), listing takedowns (`moderate_listings`: find
  a product's live offers by its link name, take one down with a reason,
  lift a hold) and the audit trail (`read_audit_log`, over D-065's route:
  filters by kind of record, record, action or action family, and an
  "older entries" cursor). The web app holds no rule: each form sends the
  person's choice and shows the API's refusal in words.
- The Amharic text was drafted by an AI, like the rest; it needs the
  native-speaker review the blueprint already requires (I.3).

## D-071 The rest of the admin screens: read the API, act through it, refuse in words

**Follows** blueprint D.18 (AD-05, AD-06, AD-12, AD-13, AD-14, AD-16), C.4,
D-055, D-064 to D-068 and D-070. **Accepted.** No API change.

Screens added in the ninth session's second half, each behind the
capability the API checks (`menu.ts`, tested per role in `menu.test.ts`):

| Screen | Capability | What it does |
| --- | --- | --- |
| Dashboard | `find_orders` | The API's figures for 1, 7, 30 or 90 days; shares written as percentages (`formatShare`), nothing computed |
| Dispatch board | `intervene_in_orders` | Parts waiting to leave a shop, late ones marked; each opens in the orders desk, where dispatching already works |
| Operations | `find_orders` | Open alerts, scheduled jobs, the outbox, recent resolved alerts |
| Reviews | `moderate_reviews` | Held first; publish or hide with a reason |
| Reports | `moderate_reviews` | Open first, by what was reported; acted on or dismissed with a note, by default for every open report on the same thing |
| Settings | `manage_staff_and_settings` or `change_delivery_and_risk` | The API says which rows this person may change (`may_change`); the rest are shown read-only |
| Staff accounts | `manage_staff_and_settings` | Create, change a role, switch off and on; the API's refusals (your own role, the last super administrator) shown in words |
| Exports | `export_data` | Pick the days and download one of four CSV files |
| Pictures | `moderate_listings` (upload: `curate_catalogue`) | Every picture of a product in every state with its thumbnail; upload a catalogue picture (the worker renders it); take any picture down with a reason |

- **The authenticator secret of a new staff account is shown once**, on the
  screen that created it, from the API's answer; the web app does not store
  it. The browser journey proves the shown secret signs the person in.
- **A download is fetched by the page**, so a refused period comes back as
  the API's reason in words (`period_invalid`, `period_too_long`), not as raw
  JSON in a new tab. The API decides the period's limits; the page checks
  only that a date looks like a date.
- **Setting descriptions are the API's own English text** (`settings_store`),
  shown with `lang="en"` on the Amharic page too. Translating them would
  mean either duplicating the API's text in the web app or adding a
  translation to the API; neither is done yet (Known problems).
- The menu's items may now name either of two capabilities (settings).
- **Uploads** go through `sendForm` in `src/lib/api/browser.ts`: a multipart
  POST with the app's header and the session's CSRF token, the browser
  setting the boundary. The upload form shows only to roles that curate the
  catalogue; the API checks again.

## D-072 Reviews and reports on the web: the API says who may act on a review

**Follows** blueprint C-18, C-30, S-16, D.15, I.4, D-066 and D-067.
**Accepted.** One change to an existing schema, made on both sides at once
(D-061): `MyReviewOut` gains `can_edit` and `can_reply`.

- **Two new fields.** The buyer may change a review that is not hidden, has
  no reply and whose window is open; the store may reply to a published one.
  The API computed neither, so the web app would have had to copy the
  service's rules to decide when to show a form. Now `can_edit` is true only
  for the buyer reading their own review under those rules, and `can_reply`
  only for the store reading a published review; staff see both false. The
  service still checks everything on the call. Two tests fix the flags
  against the service's refusals (`review_answered`, `review_not_published`,
  `review_window_closed`).
- **Screens.** The product and shop pages show the API's totals and published
  reviews, ten at a time (`?reviews=` the last id); a review on a product
  page links to the shop it was bought from. The buyer rates an item on the
  order page while the API lists it as waiting (`/me/reviews/pending`), and
  on `/reviews` sees everything they wrote with its state, MarkX's reason if
  it was hidden, and the shop's reply. The shop has a Reviews screen with
  one reply per review that it may reword.
- **Report links** sit on the product, on every listing, on the shop page and
  on every review, for anyone, signed in or not. The form sends the target
  and a reason; the API limits and de-duplicates (`already_reported`, shown
  in words).
- **The seller menu is role-aware** (`seller/[sellerId]/menu.ts`, tested per
  role in `menu.test.ts` against blueprint C.3), as the admin menu is
  (D-070). The seller entry opens the first screen the member's role allows,
  not always Orders.

## D-073 The performance page and the weekly seller message: numbers, once a week, never twice

**Follows** blueprint D.4 ("performance is shown in numbers, not
adjectives"), S-17, S-26, K.5 ("a weekly performance message showing the
orders MarkX brought") and P11. **Accepted.** Migration `0012`.

- **The figures** (`markx/performance/service.py`), for one store and one
  period: orders received (placed in the period) and what became of them
  (confirmed, declined, left unanswered, cancelled by the buyer), the share
  confirmed and the median minutes to confirm; what happened in the period
  from the status events (delivered, failed deliveries and the share
  delivered, completed and their value, problems reported, refunds); new
  published reviews and their average; the store's rating totals; and the
  offers that need attention (active, prices to confirm, low stock). No
  buyer is named.
- **The performance page** (S-17): `GET /seller/{seller_id}/performance?days=N`
  (1 to 90, default 30), for every member of the store (C.3).
- **The weekly message** (S-26): the hourly `sellers.weekly_report` job
  finds the last complete week, Monday to Sunday in Addis Ababa time, and
  for every trading store that existed during it and has no report yet,
  stores the figures in `seller_weekly_reports` (one row per store and
  week: a second run sends nothing) and tells the store's members
  (`seller.weekly_report`, with the week, the orders received, completed
  and their value). A suspended or closed store gets none. It is switched
  by `sellers.weekly_report_enabled`. Up to 200 stores per run; the next
  run continues. Past weeks: `GET /seller/{seller_id}/weekly-reports`.
- The message reaches a store's members through the notification list now,
  and through Telegram once the bot exists (D-034); its wording is the web
  app's and the bot's, in both languages.
- **Correction:** earlier status notes listed a `seller_metrics_daily`
  table. No such table exists in the schema; the figures are computed from
  the orders, events and reviews when asked, which is fast enough at
  Release 1's volumes. A daily metrics table that drives ranking and trust
  level (D.21) is for later.

## D-074 Pictures on the web: the card's thumbnail, the gallery, shops' photos, problem evidence

**Follows** blueprint D.5, D.9, F.6, S-06, C-16, D-062. **Accepted.** One
change to an existing schema, both sides at once (D-061): `ProductCardOut`
gains `thumb_url`.

- **The product card** (D.9: "photo, name, from ETB, ...") carries the
  thumbnail of the product's first ready catalogue picture, or null.
  `images.selectors.first_thumbnails` finds them for a page of cards in one
  query (`DISTINCT ON`). A shop's real photo never becomes the card's
  picture; a picture taken down gives way to the next. The card loads it
  lazily and shows no box when there is none, so the text never waits.
- **The product page** shows the first catalogue picture large and the rest
  as thumbnails, each a link to its main size, then "Photos from shops"
  with the shop's name. Only ready pictures with both sizes are shown.
- **The shop's photos** of a product it sells: a screen per product, linked
  from every offer, with every photo in every state, an upload and a
  withdraw button (not offered once a photo is down). The API decides who may
  add, how many and of what (`no_offer_for_product`, `too_many_images`).
- **Problem evidence** on the buyer's order page, the shop's order page and
  the orders desk: the photos both sides added, each behind the link the API
  signed for the person reading (a staff role without `handle_cases` gets
  none, as the API refuses); an upload and, for the buyer, a message form
  while the problem is not `resolved`, the same state test the shop's reply
  form already used. Message authors are shown in words (`labels.author`),
  not as codes.
- Uploads go through `PhotoUpload`, which uses `sendForm` (D-071).


## D-075 The rest of the seller dashboard: the API's answers, the member's choices

**Follows** blueprint I.4, I.5, C.2, C.3, D.3, S-05, S-13, S-26 and D-073
(the performance figures). **Accepted.** No API change.

Screens, each behind the capability the API checks (`seller/[sellerId]/menu.ts`,
tested per role in `menu.test.ts`):

| Screen | Capability | What it does |
| --- | --- | --- |
| Overview | any member | Shop and application state in words, level, role, MarkX's note, what is still missing (the API's `missing` list, linked to the screen that fixes each), the send-for-review button, today's offer counts, what MarkX checked, every screen the role opens |
| Performance | `see_performance` | The API's figures for 7, 30 or 90 days and the weekly messages it sent (D-073) |
| Add an offer | `manage_offers` | Search the catalogue, pick the product and version, then condition, price, stock, warranty and delivery |
| Store settings | `edit_store` | Name, link, about, hours, areas, returns, Telegram; shown on the public shop page |
| Team | `manage_staff` | Members with their roles; add by phone; remove (not offered for the owner) |
| Documents | `change_legal_details` | Every document with MarkX's decision and note; upload a photo of one; open one behind a link the API signs for this member |
| Legal details | `change_legal_details` | The owner's legal details, until they are sent for checking |
| Payout account | `change_payout_account` | The accounts by their last four digits and state; add one |

And `/seller` for someone without a shop: the application form when the API
says they may apply (`/seller/eligibility`: invite-only at launch), otherwise
how to get an invitation. A new application lands on the overview.

- **Where the page still tests a state** it does what the existing problem
  forms do: it shows the send button only to an owner while the shop is
  `applied` and the application `draft` or `needs_documents`, and no remove
  button on the owner's row. The API refuses anything else
  (`application_not_editable`, `owner_cannot_be_removed`) and the refusal is
  shown in words. A `can_submit` flag would remove even that; not added.
- **Roles offered for the team** are the four the API's schema accepts; the
  API gives only `manager` today and says so (`role_not_available`). There
  is no route that lists the roles available now.
- **Defaults are the API's.** The low-stock warning is prefilled from the
  default the API's description declares (`OfferIn.low_stock_threshold`),
  read on the server, not a number in the web app.
- **The phone's bottom bar** holds the overview and up to three work screens
  (`primary`); every other screen is on the overview and in the wide menu.
- **Not built:** product proposals from a seller (`POST
  /seller/{id}/product-proposals` needs the category's attribute options for
  its variants), closing the shop, and a map pin for the shop's location.

## D-076 A store with orders in progress cannot close

**Fills a gap in** blueprint G.1 and C.3 (the owner may close a store, which
is archived, never deleted). **Accepted**, as a safety rule the founder may
change.

Closing was allowed at any time, but a closed store can no longer act on its
orders (`require_seller` refuses it): a buyer with an order placed,
confirmed, packed, on the way, delivered inside its problem window, failed
or disputed would be left with nobody to finish it. `close_seller` now
refuses with `open_orders_remain` (and the count in `details`) while any of
the store's seller orders is in one of those states; declined, expired,
cancelled, returned, completed and refunded orders do not count. The store
row is locked first, and checkout locks the same row before it places an
order, so no order slips in between the count and the close. Two tests
(`tests/api/test_seller_closing.py`).

## D-077 The remaining screens: account, staff setup, trust actions, proposals, categories

**Follows** blueprint I.4, I.5, C-08, C-26, H.5, D.5, D.6, D.8, D.13, AD-01,
AD-02, AD-05, S-05. **Accepted.** No API change except D-076.

A comparison of every API route with the routes the web app calls showed
these had no screen, and the tenth session's earlier report was wrong to say
otherwise. Now:

| Screen | Who | What it does |
| --- | --- | --- |
| Account (`/account`) | a signed-in person | Name and message language; saved addresses (add, remove); messages from MarkX in words with a link to what each is about, the ten newest shown; data requests (a copy, a correction, deletion; H.5); sign out on every device |
| The next-best offer | the buyer | On a part the shop declined or let expire, the best offer from another shop for each line, added to the cart in one tap (C-26) |
| Category page (`/c/{slug}`) | anyone | Breadcrumbs, subcategories and the category's products as cards; filters stay on search |
| Search suggestions | anyone | Product names as links while typing two letters or more; the plain form still works without script |
| Shop location | the owner | Latitude and longitude, typed or from the phone, before the application is sent (legal details lock after); the public shop page links to OpenStreetMap |
| Close the shop | the owner | Behind a confirmation; refused in words while orders are in progress (D-076) |
| Suggest a product | `propose_products` | The same product form staff use; the API makes it a proposal staff review |
| Level and standing | `review_sellers` | Set the verification level with a reason, record the re-check, suspend, reinstate; the checks behind the level shown |
| Delivery zones | `change_delivery_and_risk` | Zones, their areas (switched on and off), and each zone's fee and promised time per way of delivering |
| Catalogue setup | `curate_catalogue` | Categories (add, rename, reorder, switch off), attributes with options, which attribute a category uses and how, brands, the goods not allowed |
| Products | `curate_catalogue` | Every product by state; a new product from its category's details and versions; one product's text, versions, search names and links to its pictures and listings |

- **Notifications** are shown from their template's words
  (`src/lib/notifications.ts`, tested against every template the API sends,
  including the two a condition chooses); an unknown template reads as a
  generic line, never a code.
- **One product form** (`ProductForm`) serves staff and shops; a category's
  version-defining details become the version lines, the rest its details.
  A new version may leave a detail the other versions leave empty
  (`variants_inconsistent` otherwise).
- **Where a page tests a state** (the standing actions by the shop's status,
  the close section by capability), the API refuses anything else in words.
- `e2e/setup-and-account.mjs` drives all of it (13 steps) and tidies the demo
  data it creates.

## D-078 Setting descriptions in Amharic

**Follows** blueprint I.1 (two languages, equal quality). **Accepted.** One
change to an existing schema, both sides at once (D-061): `SettingOut` gains
`description_am`.

The admin settings screen showed each setting's English description on the
Amharic page too (D-071). The Amharic text lives in the API beside the
settings (`markx/core/settings_am.py`), so a description and its translation
change in one place; `tests/unit/test_settings_am.py` fails if a setting has
no Amharic description, if one names no setting, or if one is not written in
Ethiopic script. The screen shows the description in the page's language.
Drafted by an AI agent; a native speaker must review them with every other
Amharic text (blueprint I.3).

## D-079 A single worker pass reports failure in its exit code

**Fills a gap in** blueprint F.8 (the worker). **Accepted.**

`python -m markx.worker --once` exited 0 even when every due job failed and
the outbox could not be drained (found with the database stopped: ten
"could not run scheduled job" errors, then "worker pass finished" and exit
0). Whoever ran it — a browser journey, a scheduler, a container check —
could not tell. The pass report now carries `drain_error`, and `ok` is true
only when every due job ran and the outbox was drained; `--once` exits 1
otherwise and logs the failed jobs and the drain error. A message that
failed and will be retried is the outbox working, not a failed pass. The
long-running worker (`run_forever`) is unchanged. One test.

This did not explain the one pass in the admin journey that seemed to handle
none of the due messages: there was no failure to report. D-082 found the
cause.

## D-080 The store page's track record, and search by rating and seller level

**Follows** blueprint D.4 and I.5 (a store page shows "confirmation speed,
delivery success and rating") and D.8 (filters include "seller level and
rating"). **Accepted**; the 90-day window is the engineer's and the founder
may change it.

- **Track record.** `PublicStoreOut` gains `figures_days` (90),
  `confirmation_share`, `median_minutes_to_confirm` and
  `delivery_success_share`, from the same figures as the store's own
  performance page (D-073), each null while there is nothing to count. The
  store page shows them in words; under a minute reads "within a minute".
  The rating was already there (D-072).
- **Search.** `GET /search` gains `min_rating` (1 to 5): the product's
  average from its published reviews, written as `rating_sum >= min_rating
  * review_count`; a product nobody rated is left out while the filter is
  on. The search page offers "4 stars and up" and "3 stars and up", and the
  seller level filter the API already had (`min_level`).
- **Not done:** delivery speed as a filter and "total cost to the door" as a
  sort (D.8). Both need the buyer's delivery zone in search, which the
  search documents do not hold.
- **Not done on purpose:** a rating on the product card. Blueprint D.9 lists
  the card's facts (photo, name, "from" price, sellers, best seller level,
  freshness) and a rating is not one of them.

Additive changes (D-061): one test each (`test_performance.py`,
`test_reviews.py`).

## D-081 The browser journeys run on GitHub when asked

*Superseded in part by D-084: they now run on every code push, against Compose.*

**Follows** blueprint P1 (automated checks) and the boundary "no paid
resources". **Accepted.**

`.github/workflows/journeys.yml` runs all six browser journeys in Chromium
on GitHub's free hosted runners against a fresh demo database: PostgreSQL
17 as a service, the roles and migrations, `seed_demo` (its staff secret
masked in the log and handed to the journeys), the API and the production
web build started in the background, then one step per journey, the
screenshots and both server logs kept for a week. It takes about a quarter
of an hour, so it does not run on every push: only on a push whose commit
message contains `[journeys]`, or from the Actions tab once the file is on
the default branch (GitHub starts manual workflows only from there).
Playwright is installed without being saved as a dependency of the web app.

The six journeys sign the demo buyer in more often in one hour than the
API's limit against attackers allows (five codes a phone; found when the
last journey was refused in a local rehearsal on a fresh database). The
job raises `auth.otp_per_phone_per_hour` to 30 and `auth.otp_per_ip_per_hour`
to 200 on its throwaway database, through `settings_store` before the API
starts; the limits themselves are tested in `tests/api/test_auth_otp.py`.

Every push still starts the workflow; without `[journeys]` its one job is
skipped. The first tagged run was cancelled while it built the web app,
because the next push (a documentation commit) joined the same concurrency
group, which cancels runs in progress. The group's name now ends in whether
the run will really work (`true` or `false`), so an ordinary push can only
cancel another empty run.

## D-082 `--once` handles every due message; a pass sends what its jobs queued

**Fixes** the "one worker pass handled nothing" question (session ten).
**Accepted.**

The pass did not handle nothing. The database shows it handled exactly 100
messages, the oldest, from 18:01 to 19:31:12, in about a second
(`finished_at` 20:02:42 to 20:02:43), and stopped: a pass drains at most one
batch of 100 (`DEFAULT_BATCH`). About 30 minutes of journeys without a
worker had queued 168; the 68 newest stayed, the journey's picture among
them. The first look counted only the 68 left (attempts 0) and wrongly
concluded the pass had done nothing.

The running worker is right to work in batches: a pass with a full batch
starts the next at once, and between batches the scheduled jobs (an
unanswered order expires every minute) keep their times under a backlog.
A single pass started by hand, a script or a scheduler is different: who
starts `--once` expects the work done. So:

* `python -m markx.worker --once` handles every message due when the drain
  starts, however many batches that is (`run_once(outbox_limit=None)`,
  `drain(limit=None)`). That ends: each row is handled once per drain and
  left done, failed, or due again only later than the drain's time.
  `seed_demo` does the same. The running worker keeps its batches.
* A pass now decides what is due when its jobs have finished, not when it
  began. A message a job queues is stamped with the database's time inside
  the job, after the pass began, so it waited for the next pass: found when
  replaying the glitch, where `ops.watch` opened a backlog alert whose message
  stayed pending. It now goes out in the same pass. A `now` passed in (the
  tests move time) is used for both, as before.

Replayed on a copy of a demo database: 246 messages waiting 35 minutes and
the same eight jobs due; one `--once` handled 247 (the 246 and the alert
`ops.watch` opened), none left; before the fix it stopped at 100. Two tests,
each failing on the old code: 220 waiting messages, of which one pass of the
running worker handles 100 and `--once` the other 120; and a message a job
queues goes out in the same pass. The admin journey is back to one worker
pass for its picture, without the retries added while the cause was unknown.

## D-083 Provisional answers to F-01 to F-08, until the founder decides

**The founder's request** (18 November 2026): "For F-01 to F-08 fill with
your intelligence guess, but comment with it must change for real live."
**Accepted as PROVISIONAL.** Every answer below is the engineer's guess
(the recommendation already written under each item). **Each must be
confirmed or changed by the founder before MarkX goes live.** Each is marked
in the code with `PROVISIONAL (F-0n, D-083)` where it lives, and
`tests/unit/test_provisional_decisions.py` fails if a marker disappears;
when the founder decides one, it becomes a `D-` entry, and its marker and
test line go.

| Item | Provisional answer | What it changed |
| --- | --- | --- |
| F-01 identity documents | A private, encrypted Cloudflare R2 bucket, no public access, the existing five-minute signed links | Nothing yet: the account must be created by the founder (a paid service, Ethiopian personal data). Until then a real environment still refuses to store a document. Marked in `core/storage.py` |
| F-02 transfer of ownership | The store drops to Level 0; its business documents stay accepted; the new owner supplies an identity document | Nothing yet: transfer is not built. The rule waits beside `TRANSFER_OR_CLOSE` in `accounts/permissions.py` |
| F-03 TIN length | Exactly ten digits, as today; staff check it against the licence | Nothing; marked at `_TIN` in `sellers/service.py`. Check one real licence |
| F-04 used items | Every used item needs Level 2, in every category, as today | Nothing; marked at `USED_GOODS_MIN_LEVEL` |
| F-05 rejected applicant | Needs a fresh invitation, as today | Nothing; marked at `reject_application` |
| F-06 merging products with offers | When built: the survivor's offer stays, the other is removed (not deleted), both prices audited, the seller told | Nothing yet: merging a product with offers is still refused. Marked in `merge_product` |
| F-07 lifting a takedown | The three roles that take listings down may lift the hold, with a reason, as today | Nothing; marked at `ListingModerator` |
| F-08 retention | Search logs 180 days; rate-limit counters one day after their window could end | **New:** the daily job `retention.prune` (`markx/ops/retention.py`) and two staff-adjustable settings, `retention.search_queries_days` (180) and `retention.rate_limit_counters_days` (1), both described as PROVISIONAL on the settings screen in both languages. It deletes only those two tables, writes the counts to the audit log when it deleted anything, and is refused nothing by the database (neither table is protected). A rate limit may no longer use a window longer than a day (`ratelimit.LONGEST_WINDOW`), so the job never deletes a count in use. Five tests |

Nothing in this entry creates an account, a cloud resource or a cost.

## D-084 Security fixes and CI hardening from the independent audit (P0-1, P0-2)

**Follows** blueprint H (security), F.1 and D.26 (page weight) and the
pipeline of section Q ("a secret scan, a dependency audit and the
page-weight check on every change"). **Accepted.** The audit report itself
(`MARKX_INDEPENDENT_AUDIT_OPUS55.md`) was not in the repository; the
findings were taken from the founder's brief and each was confirmed in the
code before it was fixed.

**SEC-1, sign-in open redirect (high).** The sign-in page accepted any
`next` that started with one `/`. Browsers read `/\evil.example` and
`/<tab>/evil.example` as `//evil.example`, another site, and Next.js
decodes `%5C` to `\` before the page sees it. One helper,
`apps/web/src/lib/safe-next.ts`, now decides: it looks through up to three
layers of percent-encoding, refuses backslashes, control characters and
anything not starting with exactly one `/`, then requires the URL parser to
keep the address on the site. The page uses it, and `SignInForm` checks
again before it navigates. 31 unit tests (`safe-next.test.ts`), including
`/\host`, `/%5Chost`, `//host`, `%2F%2Fhost`, tab and newline forms; the old
check sent two of them off the site.

**SEC-2, the fake bot check on a real server (high).** The fake accepts
every token, even none, and was the only adapter, on every environment.
Now staging and production refuse to start while
`MARKX_BOT_CHECK_PROVIDER` is `fake` (the same validator that refuses
development secrets), and `get_bot_check()` hands a real server a check
that refuses everyone, so a misconfigured server sends no code rather than
one to a robot. Laptops and tests keep the fake. Consequence, stated
plainly: **no real server can start until a real bot-check adapter
(Cloudflare Turnstile is the candidate) is built and configured**, just as
no code can be sent there until a real SMS adapter exists.

**SEC-3, forwarded headers (medium).** uvicorn trusted `X-Forwarded-For`
from `127.0.0.1` only. In a container the reverse proxy is another address,
so every visitor would have looked like the proxy and shared one
rate-limit bucket (one attacker could stop everyone's sign-in); the obvious
"fix", `FORWARDED_ALLOW_IPS=*`, would let anyone choose their address. The
API now reads forwarded headers itself, through uvicorn's
`ProxyHeadersMiddleware` as the outermost layer, believing only
`MARKX_TRUSTED_PROXIES` (exact addresses or networks; default loopback;
`*` and catch-all networks refused at start-up). The nearest untrusted
address in the chain wins, so a visitor cannot prepend one. The image runs
uvicorn with `--no-proxy-headers` so nothing else reads them; CI checks it.
On a real server set `MARKX_TRUSTED_PROXIES` to the proxy's address.

**SEC-5, security headers (medium).** API responses now carry
`Content-Security-Policy: default-src 'none'; frame-ancestors 'none'` (they
are data, never pages; the laptop-only docs page is left alone) and, only on
staging and production, `Strict-Transport-Security: max-age=31536000`.
That is safe there because those environments already refuse to start
without an `https://` origin and secure cookies; `includeSubDomains` and
`preload` are not sent, because they bind every subdomain and belong with
the founder's domain decision. The web app sends a CSP limited to its own
origin (plus `MARKX_MEDIA_ORIGIN`, the picture CDN, when set), `nosniff`,
`X-Frame-Options: DENY`, a referrer policy, a permissions policy and
`Cross-Origin-Opener-Policy`. Its scripts still allow `'unsafe-inline'`:
Next.js writes small inline start-up scripts, and a nonce per request would
make every page dynamic, a performance change to measure separately. The
web app sends HSTS only when `MARKX_HSTS_MAX_AGE` is set at build time. All
six browser journeys passed under the new CSP with no console errors.

**SEC-6, anti-forgery exemptions (low).** Two prefixes were exempt
(`/api/v1/webhooks/` and anything starting `/api/v1/telegram/webhook`),
though no webhook exists, so any route later added under them would have
skipped the guard. Exemptions are now exact paths (`CSRF_EXEMPT_PATHS`,
empty today); a test fails if an exempt path is not a real route.

**CI (P0-2).** A new `security` job in `ci.yml`: Gitleaks 8.28.0
(checksum-verified) over the whole history with `.gitleaks.toml` (all
default rules; only lines labelled dev-only or test-only are excused);
`pip-audit` over the locked environment, development tools included; and
`npm audit` through `.github/scripts/npm-audit-gate.mjs`. That gate fails
on any high or critical advisory in production dependencies, and in
development dependencies unless the exact advisory is reviewed in
`.github/security/npm-audit-allowlist.json` with a reason and an expiry
date (expired entries fail). One entry today: picomatch ReDoS
GHSA-fc5q-39xc-vjpf, which reaches only vitest, vite and eslint, has no
fixed version (4.0.7 is the newest), and is in nothing sent to browsers
(production audit: 0 advisories). It expires on 31 December 2026.

`journeys.yml` replaces D-081's "only when asked": the journeys run on
**every push that changes `apps/`, `infra/` or the workflow** (a
documents-only push does not start them), against **PostgreSQL, the
migrations and the API from Compose**, built from the same Dockerfile. The
seed and the journeys' single worker passes run on the runner (they need
development tools the image leaves out), so `infra/compose/compose.ci.yaml`
gives the API container the runner's picture folder and user. Compose's
always-running worker is not started: it would race the journeys' "Being
prepared" checks. Playwright is now a pinned development dependency of the
web app (`playwright` 1.63.0). Any failing step fails the run. Cost: about
six minutes of the private repository's free Actions minutes per code push.

**Page weight.** `apps/web/e2e/page-weight.mjs` runs first in the journeys
job: it loads five pages as a first-time phone visitor and counts the
compressed bytes transferred before images. Measured on 18 November 2026:
script 142 to 147 KB on every page; before images 157 KB (home) to 195 KB
(product page, which prefetches the pages it links to). **The 150 KB
target of D.26 is not met.** As F.1 directs, the ceiling follows the
measurement: script at most 170 KB (the framework's ~140 KB plus F.1's
30 KB) and 210 KB before images, so pages cannot get heavier unnoticed.
Closing the gap (link prefetching, the RSC payload) is open work.

Nothing in this entry deploys anything, creates an account or costs money.

## D-085 The bot check is Cloudflare Turnstile, verified on the server

**Follows** blueprint D.2 and H.3 (a bot check before any SMS; Turnstile is
the blueprint's candidate) and closes the gap D-084 left open (SEC-2).
**Accepted by the founder** (18 November 2026). **Built and tested against
stand-ins only: not yet against Cloudflare**, because the keys do not exist
yet. Not production-ready until the check in `docs/SETUP.md` has passed with
the real keys.

**Server** (`markx/core/botcheck.py`, `TurnstileBotCheck`). For every
sign-in code it POSTs the token, the secret key and the caller's address
(form-encoded) to Siteverify,
`https://challenges.cloudflare.com/turnstile/v0/siteverify`, and accepts
only an answer with HTTP 200, a JSON object whose `success` is literally
`true`, a `hostname` among the allowed ones (default: the host of
`MARKX_PUBLIC_ORIGIN`) and `action` equal to `sign_in`. Everything else is
refused, and nothing is sent: a missing, blank, over-long (more than 2048
characters) or non-ASCII token without asking Cloudflare; Cloudflare's
"no" (`invalid-input-response` for a forged token, `timeout-or-duplicate`
for an expired or already-used one, any other code, or none); an error
status; a body that is not JSON, not an object or larger than 64 KB; a
timeout (5 seconds by default) or any network failure (fail closed). A
token is redeemed by Cloudflare once, so a reused token is refused by
Cloudflare's own answer; MarkX keeps no list of its own. The log records
the reason and Cloudflare's error codes, never the token, the secret or the
address. Only the standard library is used (`urllib`, as the Telegram
alerts do); no new dependency.

**Configuration** (`markx/core/config.py`). `MARKX_BOT_CHECK_PROVIDER` is
`fake` or `turnstile`. With `turnstile`, `MARKX_TURNSTILE_SECRET_KEY` (held
as a `SecretStr`, so it is absent from reprs, dumps and error messages) and
`MARKX_TURNSTILE_SITE_KEY` must both be set, or the API does not start.
Staging and production refuse `fake` (D-084) and refuse Cloudflare's
published test keys (`1x0000…`, `2x0000…`, `3x0000…`), which pass or fail
everyone. A laptop may use them.

**Web** (`TurnstileWidget.tsx`, `SignInForm.tsx`, the sign-in page). When
the web app runs with `MARKX_TURNSTILE_SITE_KEY` (the public key, read per
request), the phone step loads Cloudflare's script explicitly, renders the
widget with the action `sign_in`, refuses to send until it is solved
(saying so in words), sends the token as `bot_token` (the field the API
already had: no API change), and asks for a fresh token after every
attempt. Without the key (a laptop) nothing changes. The page's security
policy now allows `https://challenges.cloudflare.com` for scripts and
frames, and nothing else from Cloudflare. Two new messages in both
languages; the Amharic wants a native speaker's review like the rest.
Coordination: no other session had touched `apps/web` since the tenth
session's last commit; the changes are additions to three files.

**Tests.** `tests/api/test_turnstile.py`: Siteverify replaced by a function
and by a real HTTP server on 127.0.0.1, covering the cases above, a reused
token, a slow Cloudflare (timeout), a refused connection, error statuses,
and the secret, the token and the address never being logged. The sign-in
route end to end with Turnstile on. `apps/web/e2e/turnstile-widget.mjs`, in
the browser journeys: every request to `challenges.cloudflare.com` is
answered by a stand-in, and the page's security policy, the refusal before
solving, the token reaching the API, a fresh token per attempt and a
refused token are all checked. Cloudflare is never contacted by any test.

**Not verified here.** Cloudflare's documentation site could not be reached
from the session that built this (its network does not allow it), so the
contract above (the URL, the form fields, `success`, `hostname`, `action`,
`error-codes`, the 2048-character limit, the test keys' prefix, the widget's
`render`/`reset`/`remove` and callbacks, the two CSP directives) is
Cloudflare's long-standing published one, not re-read today. The check with
the real keys in `docs/SETUP.md` confirms it.

**Update, 18 November 2026 (second round, at the founder's request).**
- *Hostnames are checked at start-up.* `MARKX_TURNSTILE_ALLOWED_HOSTNAMES`
  takes bare hostnames separated by commas; a protocol, path, port,
  wildcard, IP address, trailing dot, empty entry, space or invalid label
  stops the start with a message naming each bad entry and its problem.
  Before, `https://markx.et` was accepted and then refused every sign-in.
  Staging and production also refuse `localhost` (and `*.localhost`), so a
  local test widget cannot be used there.
- *The founder's local test widget* "MarkX" (hostname `localhost`) exists.
  Its public site key is in `docs/SETUP.md` and allowed by `.gitleaks.toml`
  as public; its secret key is in no file. A test with it proves Turnstile
  verification only: SMS delivery does not exist yet, so a complete
  production sign-in is not possible (see `docs/SETUP.md`, "Three different
  things").
- *Credentials:* the temporary credentials are reviewed and the secret
  rotated before production use; the founder may rotate any Turnstile secret
  at any time; a founder security review is due at the 100th real
  transaction (a seller order completed on the production site) or earlier
  on request. It is a written reminder, not an automatic alert: an
  automatic one would need a way to record that the review was done (the
  alerts close only when their condition clears), which is a separate task.
- *A flaky test fixed:* `test_a_link_cannot_be_extended_or_forged` forged a
  document-link signature by replacing its last two characters with "AA",
  which left a genuine signature unchanged about once in a thousand runs
  (CI #95 on `fbaf46c`). Its forgeries now always differ from the genuine
  link; the verification code is unchanged.

## D-086 Order and payment integrity (the audit's P0-3)

**Follows** blueprint D.12, D.15, D.19, G.6, G.10, J.5 and S-26, and the
audit's P0-3 findings, each confirmed in the code first. **Accepted.** No
money moves, no provider is connected, no data is deleted.

**1. A part with a recorded payment never ends undelivered without staff.**
A seller may record a direct payment from `confirmed` on (`PAYABLE`; a
transfer before delivery is allowed). Three paths could still end such a
part with the buyer's money recorded as received and nothing recording its
way back: the buyer's cancel (from `confirmed`), the overdue-fulfilment job
(`confirmed`, `ready`) and "returned" (`delivery_failed`). All three now
refuse a part with `paid_at` set (`order_paid_contact_support`,
`paid_order_needs_staff`; the job simply skips it), and migration `0013`
adds `ck_seller_orders_paid_order_not_ended_undelivered`, so the database
refuses a paid part ending `declined`, `expired`, `cancelled` or `returned`
whatever code tries. The part keeps its state and its stock; the buyer's
page no longer offers "Cancel" on it. A new watch check,
`paid_orders_waiting`, tells staff by order code when a paid part has passed
its fulfilment hold (`orders.paid_past_hold`) or has waited a day after a
failed handover (`orders.paid_delivery_failed`); `orders.stuck_hold` no
longer counts paid parts (it means "the job is failing"). **How staff then
settle such a part is the founder's decision F-09**: today they can ask the
shop to deliver (the part can still be dispatched) but have no button to
close it with the money returned. Nothing invents a refund.

**2. A store cannot tell which buyer wrote a review.** The store's review
list and reply answer withheld the order code and id but returned
`order_item_id`, the id of the order line, which the store's own order
pages list beside the buyer's name and phone. It is now null for the store
(`MyReviewOut.order_item_id` may be null; the web app's copy and types
changed in the same commit, D-061). The buyer and staff still see it. "From
a verified buyer" rests on the review's existence (only a completed line's
buyer can write one), not on a link the store can follow. Left as is: the
review's time and the product and variant, which the public page shows too;
a store with very few orders may still guess.

**3. The weekly report and the performance page.** `orders_cancelled_by_buyer`
counted every cancelled part, including those the system cancelled because
the store let the fulfilment hold run out, and the web page labelled the
number "Cancelled by the buyer". It now counts only the buyer's
cancellations (from the status event's actor), and
`orders_cancelled_unfulfilled` counts the system's, shown as "Cancelled: not
sent in time". Weekly reports already stored keep the old meaning. The
weekly job made every store's report in one transaction, so one store's
error undid every report of the run and blocked them all; each store now
has its own savepoint, as D-060 does for orders.

**4. When an action reads the clock.** An action a person starts on a seller
order reads the clock once it holds the order (`resolve_dispute`,
`cancel_by_buyer`, `confirm_received`, `record_direct_payment`). Read
before, an action that waited behind another was stamped before the action
that came first ("cancelled" before "confirmed": a history the life cycle
does not allow). Kept as they were, on purpose: the three scheduled jobs
(the time decides what is due, and they skip locked rows rather than wait,
so they never act on a stale clock), and the two deadline checks a person is
entitled to (`seller_respond`, `open_dispute`: the button was pressed in
time; anything that came first changed the status, so the request then
fails cleanly). Each fix has a test that fails on the old code.

**5. Commission and the ledger: found, not changed.** Fees are zero by
design: blueprint D.19 gives direct orders a zero rate in year one, and no
`commission_rules` row exists, so `commission_bps` returns 0 and the ledger
receives nothing (D-045 posts only non-zero fees). What is missing before any
fee can be charged: (a) a staff tool to create versioned rules (today only a
hand-written database row, D-042); (b) **the per-order cap is stored on a
rule but never applied** (`cap_santim` is unused and `fee_charges.cap_applied`
is always false), so a capped rule would over-charge sellers: it must be
copied onto the order line at placement and applied at completion before any
capped rule exists; (c) fee reversal on a refund (the columns exist; no path
needs it while a completed part cannot be refunded); (d) invoicing and
collecting what sellers owe on direct orders (the receivable account exists,
with no invoice); (e) seller statements (S-14) and payouts and settlement
(J.7, Release 2). The rates, caps and the moment fees start are the
founder's decision F-10. Exports for an accountant (D-068) and the daily
fee-to-ledger reconciliation (D-064) already exist.

## D-087 A direct payment is recorded only once the goods are handed over (F-09)

**The founder's decision** (18 November 2026) on F-09: option 3, in stages.
**Decided.**

**Now: option 2.** A seller may record that the buyer paid directly only
from the handover on: `PAYABLE` is `delivered`, `completed` and `disputed`.
At `placed`, `confirmed`, `ready`, `out_for_delivery` and `delivery_failed`
the service refuses with `payment_not_recordable` ("only once the goods are
handed over"), leaving the payment intent untouched. Migration `0014` adds
the database's half: `trg_seller_orders_payment_at_handover` refuses
`paid_at` going from empty to set (or a new row arriving with it) while the
status is not one of those three. It checks only the moment of recording, so
a part paid in advance before this rule keeps its record and still goes
ahead to completion (a table CHECK could not allow that). The web app's copy
of the list (`SellerOrderActions.tsx`) shows "Record the payment" only from
the handover on, and the refusal's words in both languages explain why.
A transfer the buyer makes before delivery is simply recorded at the
handover. This also makes advance-payment scams harder, as blueprint D.12
prefers ("at the door after inspecting the goods").

**What D-086 still does.** Its guards (no buyer cancel, overdue cancel or
"returned" of a paid part; the database constraint; the staff alert) stay,
for parts paid in advance before this rule. No new part can reach them.

**Not built, by the founder's instruction: option 1.** No refund process,
and staff cannot mark money as returned. **A requirement for Protected
checkout (Release 2):** before an order whose payment was captured can be
closed without delivery, staff must be able to record a refund and verify
it (J.5: its own record, linked to a case or a return, never above the
amount captured, a second approver above a set amount, ledger entries
posted), and only then may the order end. Until then, a part paid in
advance before D-087 that cannot go ahead waits for staff, who are alerted
(D-086).

## D-088 Commission fees stay at zero; what must exist before any fee (F-10)

> **Replaced by D-116** (3 December 2026): the founder decided a fee of 3%
> of every completed sale, capped per order and billed to each shop once a
> month. D-116, section 7, checks the list below item by item.

**The founder's decision** (18 November 2026) on F-10. **Decided.**

Direct-order fees stay at zero for the first year, as blueprint D.19 and
K.2 specify. No commission rule is created, and no rate, cap, invoice or
payout policy is invented. Nothing in the code changes: with no
`commission_rules` row, `commission_bps` returns 0, every completed part
gets a zero `fee_charges` row, and the ledger receives nothing (D-045).

**Mandatory before any commission is enabled:**

1. **Apply the per-order cap.** `commission_rules.cap_santim` is stored but
   never used, and `fee_charges.cap_applied` is always false (D-086). A
   capped rule would therefore over-charge sellers. The cap must be copied
   onto the order line at placement with the rate (so a later change never
   alters a past order, J.8) and applied at completion, with tests.
2. **A staff tool for versioned rules** (today only a hand-written row,
   D-042), audit-logged, never overwriting a rule in force.
3. **The seller sees the fee in birr before confirming** each order: already
   shown (`estimated_fee_santim`); check it again once rates are non-zero.
4. **Fee reversal on a refund** (G.10 rule 4, J.5): the columns exist
   (`fee_charges.reversal_ledger_transaction_id`, `reversed_at`); no path
   needs them while a completed part cannot be refunded.
5. **Invoicing and collecting** what sellers owe on direct orders, if direct
   fees are ever charged: the receivable account exists
   (`seller_receivable:<seller>`), with no invoice.
6. **Seller statements** from the ledger (S-14, G.10 rule 5), and **payouts
   and settlement** (J.7), which come with Protected checkout.
7. The founder's rates and caps (K.2's ranges are assumptions, [A]).

Already in place: the rules table with its scopes and validity dates, the
rate copied onto each line at placement (D-042), the fee charged at
completion and posted to a balanced ledger (D-045), the accountant's exports
(D-068) and the daily fee-to-ledger reconciliation (D-064).

## D-089 The SMS foundation, provider-independent

**Follows** blueprint D.2, F.0 (principle 4, adapters), F.9, F.12 and H.3,
and closes the part of D-016 that does not need a provider. **Built and
tested against stand-ins and a local HTTPS server only. No provider has
been chosen, contacted or configured (blueprint O.23), and no real SMS has
been sent.** The founder's brief of 18 November 2026 is the specification;
the earlier SMS audit it refers to was not in the repository, so its points
were taken from the brief and each was checked against the code first
(as D-084 did).

**What was there before.** `SmsSender.send(phone, text) -> None`, the fake
only; `get_sms_sender()` raised on staging and production at the moment of
sending, but the configuration let those servers *start* with the fake. A
code could be requested again at once (only the hourly limits stopped it).
Nothing recorded whether a message went out.

**The interface** (`markx/notifications/sms.py`). `send(phone, text, *,
reference) -> SmsResult` (the provider's message id, the number of segments,
the status) or `SmsSendError` with a provider-independent code and a status:
`failed` when nothing was sent, `unknown` when the provider may have taken
it. `reference` is the delivery record's id, so a provider that accepts a
client reference can be matched later. The fake keeps writing to the
development inbox, now returns `fake-<reference>` as its id, and every
existing journey and test that reads the inbox works unchanged.

**Configuration** (`markx/core/config.py`). `MARKX_SMS_PROVIDER` is `fake`
or `http`; `MARKX_SMS_API_URL` (a fixed `https://` endpoint with no user
name, password, query or fragment), `MARKX_SMS_API_KEY` (a `SecretStr`),
`MARKX_SMS_SENDER_ID` (at most 11 letters and digits, or a number of at
most 15 digits: the SMS standard's limits, not a provider's) and
`MARKX_SMS_TIMEOUT_SECONDS` (8, more than 0 and at most 30). With `http` all
three must be set or the API does not start. **Staging and production now
refuse to start with `fake`**, as they do with the fake bot check (D-084);
`get_sms_sender()` still refuses it there as a second barrier.

**The HTTPS adapter** (`HttpSmsSender`, standard library only). HTTPS only,
to the configured endpoint only; redirects are refused, not followed (one
would carry the key elsewhere), and the response socket is closed when one
is refused; the timeout is the configured one; at most 16 KB of the answer
is read; **one attempt per message, never an automatic retry** (a retried
login code is a second paid message and a second code in flight). The
number is normalised again at the boundary (`to_e164`, with
`national_format` for a provider that wants `09…`); anything but an
Ethiopian mobile number is refused before sending. Error mapping: 400, 404,
405, 409, 413, 415, 422 `invalid_request`; 401, 403 `auth_failed`; 429
`rate_limited`; 5xx `provider_unavailable`; other statuses
`unexpected_status` (all `failed`); a refused connection, DNS or TLS failure
`connection_failed` (`failed`); a timeout `timeout`, and a 2xx answer that is
not JSON, has no usable `message_id`, or is larger than 16 KB
`malformed_response` / `response_too_large` (all `unknown`: the provider
may have sent it). Logs and errors carry the code, the status, the HTTP
status and the record's id only: never the text, the code inside it, the
key, the number or the provider's body (which may echo the text).

**What is deliberately not invented.** What a provider's request and answer
look like is not known until one is chosen, so it is isolated in one small
`SmsWireFormat` (build the request; read the message id).
`NeutralJsonWire`, the only one, is **MarkX's own placeholder** (`to`,
`from`, `text`, `reference` as JSON, the key as a bearer token, `message_id`
back), not any provider's API. Choosing a provider means writing its wire
format from its documentation and tests for it; nothing else here changes.

**Segments.** `count_segments`: GSM-7 (with the extension table counting
two) 160 in one, 153 per part; anything else UCS-2, 70 and 67, counted in
UTF-16 units (an emoji is two). Amharic is always UCS-2. Both login-code
texts are one segment (tested). More than six segments is refused before
sending.

**Delivery records** (migration `0015`, a new table `sms_messages`; nothing
existing changed). Purpose (`login_code` or `notification`), `phone_ref` (an
HMAC-SHA256 of the number under the server secret, never the number), the
challenge or notification id (plain references, not foreign keys, so a
record never stands in the way of removing either), provider, provider
message id, status (`pending`, `accepted`, `failed`, `unknown`, and
`delivered`/`undelivered` reserved for delivery reports), error code,
segments, `created_at`, `updated_at`, `completed_at`, `delivered_at`. **No
column for the text or the code**, and the database refuses a malformed
record (purpose and reference must agree; a failure needs its error code;
`phone_ref` must be 32 bytes). The record is committed with the challenge
before the message is sent, then updated with the outcome. No row is ever
deleted: retention is the founder's decision (F-12).

**The resend cooldown.** `auth.otp_resend_cooldown_seconds`, 60 by default
(0 to 3600, a risk limit operations may change). Too early answers `429
otp_resend_too_soon` with `retry_after_seconds` (and `Retry-After`), and the
sign-in page says, in English or Amharic, how many seconds are left. It is
checked after the bot check and the lock, and before the hourly limits, so
an early request does not use up the hour; a transaction-level advisory lock
per number makes simultaneous requests wait for each other, so only one
sends (tested with four at once). It counts every earlier code except one
the provider certainly did not take (`failed`), so a person can retry at
once after a clear failure, and a timeout (which may have been sent) waits.
Unchanged: the bot check, the hourly limits per number and per address, the
daily budget, the five-minute expiry, the five attempts and the 15-minute
lock.

**Monitoring** (the worker's watch, `markx/ops/checks.py`). `sms.failures`
(critical): of the last hour's finished attempts, the share that failed or
went unconfirmed reached `sms.failure_alert_percent` (20) with at least
`sms.failure_alert_min_messages` (5); it names counts per error code, never a
number. `sms.unfinished` (warning): messages of the last day still
`pending` or `unknown` after `sms.unfinished_alert_minutes` (15). Without
delivery reports `accepted` is the last word MarkX gets, so it counts as
final; with a webhook it would not (`AWAITING_FINAL`). `sms.budget` is
unchanged. No balance check: there is no provider to ask.

**Tests.** `tests/api/test_sms_adapter.py` (segments, number formats, the
stand-in for every status and failure, a real HTTPS server on 127.0.0.1 with
a throwaway certificate for success, 400, 401, 403, 429, 500, 503, a
timeout, a refused connection, an oversized and a malformed answer, a
redirect and an untrusted certificate; redaction of the key, the code and
the number in logs and errors; the start-up checks).
`tests/api/test_sms_cooldown.py` (the cooldown, records without text or
code, failures recorded, the database's constraints, both monitoring
checks). `apps/web/e2e/sign-in-cooldown.mjs` in the journeys, end to end.
Test helper: `ApiClient.sign_in` lets the cooldown pass first (a test that
signs one number in twice is a person coming back later), and three
existing tests that ask for a second code do the same; the journeys
workflow sets the cooldown to 0 for its throwaway database, as it already
raised the hourly limits.

**Not done, by instruction.** No provider chosen or contacted, no account,
no delivery-report webhook, no purge of old challenges or records, no
change to Turnstile, nothing deployed. SMS for notifications has its
purpose and record but no sender yet (the outbox has no SMS channel).

## D-090 Object storage: one interface, local folders, MinIO, Amazon S3 and Cloudflare R2

**Follows** blueprint F.6 ("S3-compatible object storage behind an
adapter", a public bucket for pictures behind the CDN, a private bucket for
documents), G.11 (documents are "Sensitive"), H.2 and H.3, and closes the
engineering half of D-020's **Open** part. **Built and tested against a
local MinIO server only. No Amazon or Cloudflare account was created,
contacted or configured; no document was copied anywhere.** Which provider
holds sellers' documents is still the founder's F-01: nothing here makes
that choice.

**What was there before.** `PrivateStorage.put(key, data)` and `get`, and
`PublicStorage.put(key, data, content_type)` and `get`, each with one
local-disk adapter that raised on staging and production at the moment of
use. A real server could *start* with them; it then failed every document
upload and every picture.

**The interface** (`markx/core/storage.py`, `ObjectStore`): `put(key, data,
content_type)`, `get`, `head` (size, content type, last modified),
`exists`, `delete`, `signed_url(key, expires_in)`. `PrivateStorage` and
`PublicStorage` remain its names at the call sites, so the features that
store files (seller documents, picture sources and renderings, problem
photos) changed only to pass the content type they already knew. The
factories `get_private_storage()` and `get_public_storage()` choose the
adapter from `MARKX_FILE_STORAGE_PROVIDER`:

| Provider | Adapter | Where it is allowed |
| --- | --- | --- |
| `local` | `LocalObjectStore`: `private/` and `public/` under `MARKX_STORAGE_DIR` | Laptop and tests (the default) |
| `minio` | `S3ObjectStore`, path-style, no encryption header | Laptop, Compose and tests |
| `s3` | `S3ObjectStore`, virtual-hosted, `ServerSideEncryption=AES256` | Any; the region is required |
| `r2` | `S3ObjectStore`, path-style, region `auto`, R2 encrypts by itself | Any; the endpoint must be `https://<account>.r2.cloudflarestorage.com` |

**The SDK** is the AWS SDK for Python, `boto3` (with `boto3-stubs[s3]` for
the strict type checks; both in `uv.lock`, both audited by `pip-audit` in
CI). It is maintained by AWS and is the client Cloudflare and MinIO
themselves document for their S3 APIs. One client per configuration is
shared by the two stores. It is built with MarkX's own keys only, never
the AWS credential chain (environment variables, `~/.aws`, instance
metadata), because the founder's other AWS resources must never be reached
by accident (AGENTS.md section 2), and with the endpoint always given, so an
`AWS_ENDPOINT_URL` variable cannot send files elsewhere (both tested).
Timeouts are 5 s to connect and 15 s to read, with one retry, so a dead
provider fails a request in seconds. MarkX sends its own Content-MD5 on
every write (S3, R2 and MinIO all check it) and compares a single-part
object's ETag with the MD5 of what it reads; the SDK's newer default
checksums are turned off because not every S3-compatible service accepts
them.

**Configuration** (`markx/core/config.py`): `MARKX_STORAGE_ENDPOINT_URL`
(a bare `http(s)://` origin, no user, path, query or fragment),
`MARKX_STORAGE_REGION`, `MARKX_STORAGE_ACCESS_KEY_ID` and
`MARKX_STORAGE_SECRET_ACCESS_KEY` (both `SecretStr`, absent from logs, reprs
and validation errors), `MARKX_STORAGE_PRIVATE_BUCKET` and
`MARKX_STORAGE_PUBLIC_BUCKET` (3 to 63 lowercase letters, digits and
hyphens, **and two different buckets**), the two timeouts,
`MARKX_STORAGE_MAX_OBJECT_BYTES` (20 MB) and
`MARKX_STORAGE_SERVER_SIDE_ENCRYPTION` (`auto`, `AES256` or `none`). A
missing or malformed value stops the start with a message naming it.
**Staging and production now refuse to start** with `local` or `minio`
(MinIO is a laptop and test stand-in; files on the server's own disk are
lost with it and have no backup of their own, F.6), with an `http://`
storage endpoint, or with a `MARKX_PUBLIC_MEDIA_BASE_URL` that is not an
`https://` address on a host other than the site's (F.6: "a separate
cookieless domain"). The factories still refuse local storage there as a
second barrier.

**Security rules, kept and added.**

- **Documents and problem photos stay behind the API's own links.** The
  five-minute link signed for one signed-in person, the check that the
  person may *still* see the file when it is opened, and the audit row for
  every view (D-020, D-062) are unchanged: the API reads the object and
  answers with its bytes. **No bucket address, object key or provider link
  is ever given to a browser for a private file.** A provider's presigned
  link would work for anyone who holds it, which is exactly what D-020's
  identity-bound links exist to prevent, so `signed_url` exists in the
  interface (for operations, capped at five minutes, refused by the local
  adapter) and **no route uses it**. Tested: the link is the API's, a
  stranger, a visitor and staff without the capability are refused, a
  demoted staff member's unexpired link stops working, expiry still applies,
  and an anonymous request for the object, the bucket or its listing gets
  403 from MinIO.
- **Only pictures are stored.** Every store, whatever the caller checked
  before, refuses a content type other than JPEG, PNG or WebP, bytes that
  are not what the declared type says (from their signature), an empty file
  and anything over the size limit, and refuses to *read* an object over
  the limit. The upload checks before it (decode and re-encode, metadata
  stripped, `images.max_upload_bytes`, `sellers.document_max_bytes`) are
  unchanged and still run first. Keys are generated by the server, carry no
  personal data, cannot be guessed, and must match the same strict pattern
  as before, on every operation.
- **The two buckets.** Private objects are written with `Cache-Control:
  no-store`; rendered pictures with `public, max-age=31536000, immutable`
  and `image/webp`. MarkX never sets an access list on an object: whether
  the public bucket is readable through the CDN is the bucket's own setting.
  On a laptop both MinIO buckets are private and the API serves pictures
  itself (`/api/v1/media`, dev tools only, as before).
- **Failures name nothing.** Any provider failure becomes
  `StorageUnavailable`: a 503 `storage_unavailable` ("Files cannot be stored
  or read right now"), logged with the store, the operation and the
  provider's error code only (no key, bucket, endpoint or credential, and
  the SDK's own exception is not chained into the traceback). A missing
  object stays "not found"; a missing *bucket* is an outage, never "not
  found". An upload that cannot be stored leaves no row and no audit entry;
  a render that cannot reach the store stays `processing` and the outbox
  retries it.
- **The watch** (`markx/ops/checks.py`, `file_storage`, every five
  minutes): `storage.unreachable:private` / `:public` (critical) when a
  bucket does not answer with MarkX's keys, and
  **`storage.private_bucket_public`** (critical) when a one-pixel canary,
  `ops/privacy-canary.png`, written to the private bucket can be read
  without credentials. On R2 the S3 endpoint always asks for credentials,
  so this check cannot see a public `r2.dev` or custom domain on the
  private bucket; that setting must simply never be turned on.

**MinIO for tests and Compose.** MinIO no longer publishes images on Docker
Hub (`minio/minio` is gone there, and `quay.io` is not reachable from the
building session), so the image is Bitnami's last build of MinIO
2025.7.23, `bitnamilegacy/minio:2025.7.23-debian-12-r5`, pinned by digest
in `infra/compose/compose.yaml` and `.github/workflows/ci.yml`. It is a
frozen image used only on laptops and in CI, never on a server. If it ever
disappears, any S3-compatible test server will do; only the image line
changes. The Compose file now runs MinIO with the buckets `markx-private`
and `markx-public`, and the API and worker use it; the browser journeys on
GitHub therefore store every document, picture and problem photo in MinIO.
CI starts MinIO beside PostgreSQL for the API tests and sets
`MARKX_TEST_MINIO_REQUIRED=1`, so a missing MinIO fails the run instead of
skipping its tests; on a laptop without MinIO those tests skip.

**Moving existing files** (`scripts/copy_files_to_object_storage.py`). Not
run by anyone, and never by itself. It reads the database's references
(seller documents, picture sources, both renderings of every rendered
picture, problem photos), reads each file from a local `MARKX_STORAGE_DIR`,
and copies it into the configured buckets under the **same key**, so every
row keeps pointing at its file. A dry run by default; `--execute` writes and
then reads each copy back to compare it. It never deletes or changes a
local file, never changes a row, and never overwrites an object already in
a bucket (one with the same key and different bytes is reported "in the
way"). `--execute` also requires `--founder-approved`, because it copies
sellers' identity documents to a provider: that flag is given only with the
founder's written approval (F-01). Its report names rows by database id,
never by file key. Today there is nothing to move: no real document has
ever been uploaded (F-01).

**Tests.** `tests/storage/`: `test_object_store.py` (the contract on both
the local folders and MinIO: round trips for each picture type, delete,
missing objects, refused types, lying bytes, unsafe keys on every operation,
size limits on write and read, cache headers, two separate buckets, the
checksum, signed links that expire after one second and never live more than
five minutes, anonymous readers refused, wrong secret, unknown key, missing
bucket, a closed port and a server that never answers, each failing in
seconds and naming no key, bucket, endpoint or secret in the error or in any
field of any log record); `test_storage_config.py` (what each provider needs,
what a real server refuses, each provider's endpoint, region, addressing and
encryption, AWS environment variables ignored, switching providers by
configuration alone); `test_storage_on_minio.py` (the real API and worker on
MinIO: documents, their links and their permissions, pictures through the
worker into the public bucket and back through the media route, problem
photos, an upload and an opening while the store is away, a render that
waits for the store and then finishes, and the three watch findings);
`test_copy_tool.py` (dry run, copy, verify, never overwrite, missing and
lying files, every table's references, the founder's flag, end to end).
Each new protection was also checked the other way: the rules were taken
out one at a time (the byte check, the missing-bucket rule, the fixed
endpoint, the privacy canary, logging the provider's error text, MinIO on a
real server, one bucket for both, the re-check at opening, the private
cache header) and each time a test failed.

**Not done, by instruction.** No account, bucket, CDN or DNS name created;
nothing deployed; no real document uploaded or copied; no automatic copy;
nothing deleted. Not built: the buckets' own backups (versioning or
replication, F.6 "the buckets need their own protection"; F-14), the CDN in front of the public bucket and its domain (F-15), the
store logo and order-line pictures (columns without behaviour, as before).

## D-091 The production deployment foundation: one server, Compose, nginx, prepared and rehearsed, not deployed

**Follows** blueprint F.0 and F.13 (containers, one reverse proxy on one
domain, Compose on one small server, secrets outside the repository, one
command to deploy and one to roll back, nightly encrypted dumps), F.12
(health), F.16 (`infra/` holds the proxy configuration; `docs/runbooks/`),
H.2 and M.3. **Nothing was deployed, bought or created**: no server,
domain, certificate, bucket or account. The founder asked for the
foundation only, on 18 November 2026.

**What was built** (details: `docs/DEPLOYMENT.md`):

- **Images.** The API image is pinned to Python 3.13.18 and starts uvicorn
  without a `Server` header and with a 20-second graceful shutdown. A new
  web image (`apps/web/Dockerfile`): three stages, Next.js's standalone
  server only (`MARKX_NEXT_OUTPUT=standalone` at build time; `npm run
  build` and `next start` elsewhere are unchanged), the `node` user, no
  sources or development tools. Both accept an optional `build_ca` BuildKit
  secret for builders behind a TLS-inspecting proxy, never written into a
  layer.
- **`infra/production/compose.yaml`**, separate from the laptop file:
  proxy, web, API, worker (also the scheduler, D-035), PostgreSQL 17.12
  with data checksums, a backup service and a `migrate` step in its own
  profile. Four networks: `edge` (the proxy only, the only published
  ports), `frontend` (proxy, web, API; internal, a fixed subnet that becomes
  `MARKX_TRUSTED_PROXIES`), `backend` (API, worker, migrations, backups,
  PostgreSQL; internal), `egress` (API and worker only). Unprivileged users,
  read-only root file systems, no capabilities, `no-new-privileges`,
  `init`, memory limits for a 2 GB server, log rotation. Settings come from
  root-only files in `/etc/markx`, one per service, so the web app never
  sees a database password and only the migration step has the schema
  owner's.
- **nginx** (`nginxinc/nginx-unprivileged:1.28.2-alpine`; `infra/production/nginx/`):
  HTTP to HTTPS on the one configured hostname, certificate challenges,
  unknown names refused at the handshake, TLS 1.2 and 1.3 with
  forward-secret ciphers, HSTS once, `/api/v1/dev/`, the docs and the API
  description hidden, 1 MB bodies except the five upload routes (21 MB),
  generous edge rate limits, `X-Forwarded-For` set (never appended), JSON
  access logs with paths only, Docker's resolver so recreated containers
  are found. Cloudflare in front is prepared, not enabled.
- **Health** (`markx/ops/health.py`): liveness and readiness separated;
  readiness checks the schema against the shipped migration head and both
  file stores, in fixed words. `python -m markx.ops.preflight`. The worker's
  heartbeat file and `--check-heartbeat`. The web app's `/healthz`.
- **Migrations**: an advisory lock in `migrations/env.py`; one runner.
- **`infra/production/deploy.sh`**: `check`, `deploy RELEASE` (build,
  preflight, backup, migrate, preflight, start, verify), `rollback
  RELEASE` (no migration), `backup`, `status`.
- **`infra/production/rehearsal/rehearse.sh`**, run by CI: the whole stack
  on the runner with throwaway settings and MinIO.
- Runbooks: `docs/runbooks/`.

**Configuration rules added for staging and production** (the existing
rules of D-084, D-085, D-089 and D-090 stay): `MARKX_ENCRYPTION_KEY` must be
a well-formed Fernet key (it failed only at first use before);
`MARKX_TRUSTED_PROXIES` must be set explicitly (behind a proxy the default
made every visitor one address); `MARKX_LOG_LEVEL` must not be `DEBUG`, and
an unknown level is refused everywhere; `MARKX_PUBLIC_ORIGIN` must be a bare
origin. A real server without an alert destination says so at start-up
(a warning, not a refusal: the founder has no alert group yet). The web
container refuses to start on staging or production without its settings
(`apps/web/deploy/check-env.mjs`).

**Defects found and fixed on the way** (each with a test that fails on the
old code):

1. **A refused start-up printed part of the raw configuration**, a database
   password included (pydantic's `input_value`). `hide_input_in_errors`.
2. **Every page's server-side search counted as one visitor**: the web
   server called the API from its own address, so behind a proxy the whole
   site would share one search limit (120 a minute, D-059). The web server
   now passes the single address the proxy set, and the request id
   (`apps/web/src/lib/api/forwarded.ts`); the API believes it only from the
   proxy network.
3. **`bootstrap.sh` reset every role's password to the laptop default on a
   re-run without the variables**, which `restore.sh` does: a restore on a
   real cluster would have stopped the API and left `dev-only` passwords on
   production roles. A password is now reset only when its variable is
   given; laptops, CI and the tests behave as before.
4. **A missing bucket made the storage watch fail instead of alert**
   (D-090): S3 answers a `HEAD` on a missing bucket with a bare 404, which
   the adapter read as a missing file. `check_reachable` now reports it as
   an outage (`NoSuchBucket`).
5. Readiness on a database no migration had touched said `unknown`; it is
   `behind`, so the first deploy's preflight accepts it.

**Choices, and the alternatives not taken:**

- **nginx, not Caddy or Traefik.** Caddy's automatic certificates need the
  public domain and Let's Encrypt from the first start, and would sit
  awkwardly with Cloudflare's origin certificates if the founder chooses
  Cloudflare (M.2); nginx with mounted files works with either. Traefik
  adds a dynamic configuration nobody here needs.
- **Images built on the server from the commit**, no registry: one server,
  no paid registry, and the commit is the release name. A registry and
  signed images belong to a second server or CI deployments.
- **The worker is the scheduler**; no separate cron container (D-035
  already makes a second worker safe).
- **Readiness refuses a newer schema** unless `MARKX_ALLOW_NEWER_SCHEMA`
  acknowledges a compatible rollback: running old code on a schema it does
  not know should be a decision, not an accident.
- **The edge limits are generous** because Ethiopian mobile carriers put
  many users behind one address; the API's limits stay the precise ones.

**Not done, on purpose or because it needs the founder**: any deployment;
off-server copies of the dumps (F-16); backups of stored files (F-14, still
open); the certificate tool and the domain (F-17); an outside uptime
monitor and error tracking (F-18); zero-downtime deploys (one copy of each
service; the web server does not drain on SIGTERM); the host's firewall,
updates and spending alarm. F-01, F-14 and F-15 stay open.

---

## D-092 Notifications that survive a missing provider: delivery records, Telegram and SMS adapters, the deadline reminder

**Follows** blueprint D.11, D.16, F.8, F.9 and F.12, and the independent
read-only audit of 18 November 2026, which named seller notifications the
most important remaining functional blocker. **Built and tested against
fakes and stand-ins only. No Telegram bot exists, no SMS provider is chosen,
nothing was sent to Telegram or to any SMS provider, and notification SMS is
OFF by default.** Seller notifications remain a **launch blocker** until at
least one real channel is connected and tested (N-1).

**The defect fixed first.** `push.get_push_sender()` raised `RuntimeError`
on staging and production. Every notification for a person with a linked
Telegram therefore failed its `notify.push` outbox row eight times over
about four hours and ended `failed`, a CRITICAL log line and an
`outbox.failed` alert per message, while nothing recorded *why* the person
was never told. Now it returns `None` when no provider is configured, and
the delivery is recorded `unavailable` with the reason
`telegram_provider_not_configured`; the outbox row is `done` at once.
Configuration: `MARKX_TELEGRAM_PUSH_PROVIDER` is `none`, `fake` or
`bot_api`; unset means `fake` on a laptop and in tests and `none` on a real
server; a real server refuses `fake`; `bot_api` needs
`MARKX_TELEGRAM_BOT_TOKEN`; a real server with `none` starts and says so in a
start-up warning.

**The delivery record.** `notification_deliveries` (migration `0016`): one
row per notification and outside channel (unique), with status `sending`,
`retrying`, `accepted`, `failed`, `unknown`, `skipped` or `unavailable`, a
reason (required by the database for every outcome but `accepted` and
`sending`), the provider, its message id, the SMS attempt's record id,
attempts and times. **Never the text, a phone number or a Telegram id.** The
`notifications` row with channel `telegram` that D-034 wrote on success is
still written (with the outcome), for compatibility.

**The adapters.** Telegram: `PushSender` keeps its interface
(`send(*, telegram_id, template, params, language, idempotency_key)`), now
returning a `PushResult` or raising `PushSendError` with a
provider-independent code and a status (`failed` or `unknown`).
`BotApiPushSender` calls the Bot API's `sendMessage` over HTTPS with the
standard library (no redirects, a timeout, a bounded answer, one attempt),
reusing the SMS adapter's transport; the token is part of the address, so the
address is never logged. 400, 403 (the person blocked the bot), 401/404,
429, 5xx, a timeout, a refused connection and an unreadable 2xx answer are
mapped and tested **against stand-ins only**. SMS: the existing D-089
interface, `SmsPurpose.NOTIFICATION`, `record_message` and `send_recorded`;
no competing SMS code.

**Texts** (`notifications/texts.py`). Short English and Amharic texts for 18
order alerts, each at most two SMS segments. The only placeholder allowed is
`{code}`, filled only with a real order code (`is_order_code`); anything else
is refused (`UnsafeText`). No name, phone number, address, handover code,
price or product ever leaves the server; a parametrised test renders every
text with a buyer's name, phone, landmark and handover code in the
parameters and checks none appears. Other templates go to Telegram as a
generic "You have a new message from MarkX" line and never by SMS.

**Who receives what.** Seller order alerts go to `_order_handlers`: active
members whose role has HANDLE_ORDERS (owner, manager, orders), unchanged. At
delivery time `recipient_may_receive` checks again that the person is still
an active member with that capability, of a store that is not closed, and
that the order is that store's; otherwise `skipped`,
`recipient_not_authorized`. Inactive accounts are skipped too.

**SMS rules.** Only order alerts. `notifications.sms_enabled` (off; a super
administrator's setting, audited) must be on. With
`notifications.sms_only_without_telegram` (on) SMS goes only to a person
Telegram cannot reach: not linked, or no push provider. Its own daily budget
`notifications.sms_daily_budget` (200) in the bucket `sms:notification:daily`
— the sign-in codes keep `auth.sms_daily_budget` and `sms:daily`, so neither
can spend the other's (tested both ways). A per-person limit
(`notifications.sms_per_person_per_hour`, 6) and a per-number cooldown
(`notifications.sms_cooldown_seconds`, 120) under an advisory lock per
number. A message refused by any of them is `skipped` with its reason; the
in-app message stays.

**Delivery semantics: not exactly-once, said plainly.** A message that
leaves the server cannot join a database transaction, so a local row alone
cannot make delivery exactly-once. That needs the provider to refuse a
repeated request by a key. **Telegram's Bot API has no idempotency key or
client message id for `sendMessage`** (engineering knowledge of the Bot
API; the documentation host was not reachable from this session's network,
so it was not re-read on 18 November 2026 — check it again when the bot is
built). **No SMS provider is chosen (F-11)**, so whether one supports a
client reference that deduplicates is unknown; the adapter already sends the
record id as `reference`, so a provider that honours one could be used
without changing this design. Until then:

- Each attempt is committed as `sending` *before* the provider is called and
  its outcome right after, in short transactions of their own; the worker's
  own transaction holds only the outbox row. An attempt interrupted between
  the two is visible to the next one.
- **Telegram is at-least-once** (as D-034): an interrupted attempt is sent
  again, and the delivery keeps the reason `interrupted` even once accepted.
  A crash after Telegram took the message and before MarkX stored that shows
  the message twice; a test proves exactly that and that both carry the same
  idempotency key.
- **SMS is at-most-once**: an interrupted attempt becomes `unknown`
  (`interrupted`) and is never sent again, nor is a timeout or an unreadable
  2xx answer. A second SMS is a second paid message, the in-app message is
  always there, and the monitoring reports every unknown delivery. The cost:
  a crash just before the provider was called looks the same and loses that
  SMS (tested, and reported).
- A failure that certainly sent nothing and may pass (Telegram 429, 5xx, a
  refused connection, a timeout; SMS `rate_limited`, `provider_unavailable`,
  `connection_failed`) raises `DeliveryRetry`, so the outbox row is retried
  after its growing delay. A failure that will not pass (a wrong key, a
  blocked bot, a bad number) is `failed` at once. After six attempts
  (`MAX_DELIVERY_ATTEMPTS`, fewer than the outbox's eight) the delivery is
  `failed` or `unknown` and the row ends `done`: the record says what
  happened, not a given-up outbox row. A worker that keeps dying mid-send is
  now bounded too: its attempts are counted in the committed record.
- Each SMS attempt has its own `sms_messages` record (D-089).

**Order events.** The audit's names map onto existing templates, which are
not renamed (the web app and stored notifications use them):

| Audit's event | Template(s) |
| --- | --- |
| `order.placed_for_seller` | `order.placed_for_seller` |
| `order.approaching_response_deadline` | **new**, to the store's order handlers |
| `order.confirmed` | `order.seller_confirmed` |
| `order.declined` | `order.seller_declined` (+ `order.next_best_offer`) |
| `order.expired` | `order.seller_did_not_answer` (buyer), `order.expired_unanswered` (store) |
| `order.dispatched` | `order.out_for_delivery`; `order.ready_for_collection` for collection |
| `order.delivered` | `order.delivered` |
| `order.completed` | `order.completed`, `order.completed_for_seller` |
| `order.problem_reported` | `order.problem_reported`, `order.problem_reported_for_seller` |
| `dispute.decided` | **new** `dispute.decided` / `dispute.decided_for_seller` when staff decide "no action"; a refund keeps `order.refunded` / `order.refunded_for_seller` |

**The reminder.** `orders.remind_approaching_deadline`, a job every minute
after the expiry: a seller order still `placed` whose deadline is within
`orders.response_reminder_minutes` (10) and not passed, and that was placed
more than that before its deadline. Locked as the expiry locks it and
re-checked under the lock; `seller_order_reminders` (primary key: order and
kind) makes "once" a database rule, in the same transaction as the
notifications. Confirmed, declined, cancelled and expired orders are never
reminded (tested).

**Monitoring** (`ops/checks.py`, in the five-minute watch):
`notifications.delivery_failures` (critical: at least
`notifications.failure_alert_min`, 3, failed or unknown deliveries in the
last hour, counted by channel and reason), `notifications.sms_budget`
(warning at 80%, critical when spent; says sign-in codes are unaffected),
`notifications.channel_unavailable` (warning: deliveries with no provider in
the last day) and `notifications.stale` (warning: `sending` or `retrying`
for longer than `notifications.stale_alert_minutes`, 30). No phone number or
Telegram id in any of them. The existing `outbox.*` and `sms.*` checks are
unchanged.

**Web.** Words in both languages for the three new templates; the
notifications test lists them.

**Tests** (`tests/api/test_notification_delivery.py`, 72 cases, plus
additions to existing tests): the production configuration without a
provider; `unavailable`, `skipped` and `accepted` records; SMS off by
default and on through the switch; Telegram-first; who is told and the
check again at delivery; every text in both languages free of personal
data and within two segments; the Bot API adapter's mapping against
stand-ins; both budgets independently; cooldown and hourly limit; the
reminder once, never for answered, cancelled, expired or too-late orders,
and from the worker; failures opening an alert; stale deliveries; Telegram
retries to an explicit `failed`; simulated crashes before and after the
provider accepted, for Telegram and for SMS; an SMS timeout never retried;
an SMS outage retried with a record per attempt; no channel delivered twice
by later passes; no text or number in the records or logs.

**Changed existing tests** (strengthened or kept current, none weakened):
the worker's list of jobs gains the reminder; the preflight test read the
head revision as the literal `0015` and now reads the real head; the
production start-up warning test now expects the push warning too, and its
fully configured server sets `bot_api` and still has no warning; the dispute
test also expects `dispute.decided` and `dispute.decided_for_seller`.

**Not done, by instruction.** No bot created, no Telegram or SMS account, no
provider chosen, nothing sent, nothing deployed, no paid service. Retention
of delivery records is not set (as F-12). Delivery reports (webhooks) do not
exist, so `accepted` is the last word.

## D-093 Connecting a person's Telegram: a one-time link through the bot, a secret-checked webhook, off by default

**Follows** blueprint D.2 ("one Telegram identity per account"), D.16, F.4,
the route `/telegram/webhook` of section F, and D-092's next task. **Built and
tested locally and in CI only. No bot exists, no webhook is registered,
nothing was sent to or received from Telegram, and the feature is OFF by
default everywhere.** Seller notifications remain a launch blocker (N-1).
Protocol, settings and activation steps: `docs/runbooks/telegram-linking.md`.

**Why a bot link, not the existing route alone.** `POST /me/telegram`
links from a Mini App's start-up data, which Telegram signs with the bot
token; it is secure, but it only works inside Telegram's Mini App, which is
not built. A seller on the website needs a way to prove control of a
Telegram account from a phone's browser. Telegram's deep link
(`t.me/<bot>?start=<payload>`) sends the bot `/start <payload>` *from* the
account that opened it, and Telegram, not the person, states who sent it.
So the payload is a one-time token MarkX made for the signed-in account,
and the webhook links the sender of that token. The Login Widget was
considered and not used: it needs the bot's domain set with BotFather and a
third-party script on our page (the CSP allows none), and gives nothing the
deep link does not.

**The token.** `secrets.token_urlsafe(32)` (256 bits, 43 characters that
Telegram allows in a start parameter). Only `HMAC-SHA256(MARKX_SECRET_KEY,
token)` is stored (`telegram_link_tokens.token_hash`, exactly 32 bytes by
constraint), with the account, the session that asked, the expiry
(`MARKX_TELEGRAM_LINK_TTL_MINUTES`, 10 by default) and how it ended. One
pending link per account (partial unique index); asking again revokes the
earlier one. Any use ends it, linked or refused, so a replay is "not valid".
At completion the account must still be active and the asking session not
signed out or expired. The token is returned once, in the creating
response, and never logged, audited or shown again.

**One Telegram account, one MarkX account.** `users.telegram_id` was already
unique. Completion locks the user row (`FOR NO KEY UPDATE`, D-027) and takes
an advisory lock per Telegram id (`0x4D585447`, "MXTG"), so two accounts
linking one Telegram account at once serialise; the unique constraint inside
a savepoint is the backstop. An account already connected must disconnect
before connecting another (409 `telegram_already_connected`). Locks are taken
in one order everywhere: the user's row, then their links, then the
Telegram account's advisory lock. The first version locked the link before
the user during completion; a person asking for a new link at the moment
Telegram confirmed the old one deadlocked (found in review, reproduced by a
contention test that failed on that order and passes now).

**Not leaking who is linked.** A refused link says the same thing whatever
the reason, in the bot and on the page ("could not be connected; if it is
connected to another MarkX account, disconnect it there first"). The
existing Mini App route said "linked to another number"; it now gives one
message for both refusals and keeps its code `telegram_already_linked` (its
existing test is unchanged and a new one checks the messages match).

**The webhook.** `POST /api/v1/telegram/webhook` checks
`X-Telegram-Bot-Api-Secret-Token` in constant time before reading the body
(401; 429 after 30 refusals an hour per address), accepts at most 64 KiB of
JSON with a positive integer `update_id`, records each update id once
(`telegram_updates`; a repeat answers `{"ok": true}`), and acts only on
`message` in a private chat from a person whose chat id is the sender's id,
whose text is exactly `/start` or `/start <payload>`. Everything else is
acknowledged and ignored, so Telegram does not resend it and nothing
changes. 20 attempts an hour per Telegram account (keyed by a hash of the
id, so the rate-limit table does not hold Telegram ids). The bot's answer
travels in the webhook response (`{"method": "sendMessage", ...}`), so
linking makes no outbound call to Telegram. The path is the first entry in
`CSRF_EXEMPT_PATHS` (SEC-6): the parametrised test that listed it among
paths that must *not* be exempt now lists `/api/v1/telegram/webhook/`
instead, and `test_every_exempt_path_is_an_exact_existing_route` now reads
the API's routes from the OpenAPI paths, because `app.routes` lists the
`/api/v1` router as one nested entry and the test had been passing without
looking at any API route.

**The switch.** `MARKX_TELEGRAM_LINKING_ENABLED` (default `false`) with
`MARKX_TELEGRAM_BOT_USERNAME` and `MARKX_TELEGRAM_WEBHOOK_SECRET` (SecretStr,
32 to 256 characters), all three required together or the API refuses to
start; staging and production also refuse a webhook secret containing
`dev-only`, `test-only` or `change-me`. Off: the link is 503
`telegram_linking_unavailable`, the webhook 404 (it does not exist), the Mini
App link 503 too, and the page offers no button. **Disconnecting always
works.** Environment variables rather than a `settings` row because turning
it on needs the secret and the bot, which are server configuration, and a
staff switch could not supply them.

**Notifications.** Linking only sets `users.telegram_id`; it sends nothing.
A message reaches Telegram only while `MARKX_TELEGRAM_PUSH_PROVIDER` is
`bot_api` (D-092); the status's `telegram_messages_on` says whether any
provider carries messages, so the page never implies messages that are not
sent. Connecting does not resend anything recorded `skipped` or
`unavailable` before; disconnecting makes the next delivery `skipped` /
`no_telegram_linked`. A manual resend is a separate task.

**Schema (migration `0017`).** `telegram_link_tokens`, `telegram_updates`,
`users.telegram_linked_at` (set exactly when `telegram_id` is, by a new
constraint; existing linked rows were given their `updated_at`) and
`users.telegram_unlinked_at` (so the page can say "disconnected"). Two test
helpers that arrange a linked person by writing `telegram_id` directly now
set `telegram_linked_at` too; no assertion changed. Retention: update ids
after 7 days, links 30 days after creation, in `retention.prune`, as fixed
periods (neither table is a record anyone reads later).

**Who may do it.** Every route acts on the caller's own account; none takes
another person's id. Starting a link needs a customer session (a staff
session gets 403 `customer_session_required`). Store owners cannot see or
change a team member's connection, and no store screen shows one. The audit
log records `telegram.link_requested`, `telegram.linked` (method
`bot_link` or `mini_app`), `telegram.link_refused` (reason) and
`telegram.unlinked`, never a token or Telegram id.

**The web app.** The account page's "Telegram messages" section shows every
state; while a link waits it polls `GET /me/telegram` every three seconds and
when the tab regains focus, and announces "Telegram is connected." in a
live region. The link opens with `rel="noopener noreferrer"`, and only a
`https://t.me/<name>?start=<token>` link is ever shown. The seller overview
has a card with the person's own state and a link to the section.

**Not done.** No bot, no `setWebhook`, no real message; the reply-in-response
form and the update shapes are as known when written and must be re-read
against Telegram's documentation when the bot is connected. No staff tool
to disconnect someone; no Telegram sign-in on the web; no resend of old
notifications; the bot's texts need a native speaker's review.

## D-094 Off-server backup and disaster recovery: signed, encrypted sets of the database and the files, provider-independent, not connected

**Follows** blueprint F.6 ("the buckets need their own protection"), F.13
and H.2 (a nightly encrypted dump away from the server, a monthly restore
drill, 24 hours of loss and 4 hours to restore at most), G.11 ("encrypted
before they leave the database host"), H.7 (a restore drill before launch).
**Replaces** the backup part of D-063 and the backup service of D-091.
**Built and tested locally and in CI against PostgreSQL 17 and MinIO only.
No destination, bucket, account or key exists for a real server; nothing was
uploaded anywhere outside this machine and CI; MarkX has NO off-server backup
until the founder's decisions F-16, F-19 and F-20 are made and the
activation steps in `docs/runbooks/backup-and-restore.md` are done.**

**What the audit said, checked against the code** (`infra/backup/*.sh` at
`866a184`):

| Finding | Verified |
| --- | --- |
| Dumps stay on the same server | **True.** `scheduled.sh` wrote to `MARKX_BACKUP_HOST_DIR` only; nothing copied them away |
| AES-256-CBC without authentication | **True.** `openssl enc -aes-256-cbc -pbkdf2`; the `.sha256` beside the file catches accidents, not someone who changes both |
| The key on the same host | **True.** `/etc/markx/backup.key`, beside the database passwords; the same passphrase decrypts every dump |
| Stored files not backed up | **True.** F-14 open; no code copied either bucket |
| Failures not brought to a person | **True.** Only an `unhealthy` container and a log line; the watch knew nothing of backups |
| Restore testing does not prove database-plus-file recovery | **True.** `drill.sh` restored the database only and compared row counts |

**The design** (`apps/api/markx/backup/`, `python -m markx.backup`):

- **A backup set** is the dump and every stored file, taken together, with a
  signed manifest written last. Nothing is a recovery point until that
  manifest exists, verifies and says `complete`. Layout, steps and the
  operator's view: the runbook.
- **Consistency.** One REPEATABLE READ transaction exports its snapshot;
  `pg_dump --snapshot` dumps that instant, and the same transaction reads
  every table's row count and every file reference. Files are listed after
  the snapshot. Because uploads write the file before the row commits and
  nothing deletes stored files (D-062, D-090), every referenced file exists
  by then; a missing one makes the set `incomplete` (refused by a restore
  by default, alerted). **A future feature that deletes files must delete
  the row first.**
- **Dump checks.** Exit status; a custom-format archive; `pg_restore
  --list` reads the table of contents and finds every table of the
  snapshot, `alembic_version`'s data included. The plaintext streams into
  the encryption and `pg_restore --list` and is never written to disk.
  Credentials travel only in the child's PG* environment, never an argument;
  the child gets no MARKX_* or AWS_* variable.
- **Encryption: public-key, authenticated (MXB2).** X25519 + HKDF-SHA256 to
  a per-file key, AES-256-GCM in 1 MiB chunks with the STREAM nonce (counter
  and last-chunk flag), the header authenticated in every chunk, from the
  `cryptography` library already in use. **Why public-key:** the server
  must encrypt every night but should not be able to decrypt; with a
  symmetric key on the server, the server's compromise or loss is the
  backups' too. The server holds only the recipient's public key; the
  **recovery key** (private) is kept off the server by the founder (F-19).
  Because the public key lets anyone encrypt, authorship comes from an
  **Ed25519-signed manifest** recording every piece's SHA-256; a restore
  checks the hash, decrypts the whole piece once without using it, and only
  then writes. `age` was considered (same construction, but one more
  binary and a second format to verify); GnuPG (heavier, harder to use
  correctly). A cloud key service was not invented: none exists, and the
  founder chooses custody.
- **Never the application's keys.** `MARKX_SECRET_KEY` and
  `MARKX_ENCRYPTION_KEY` are not read by `markx.backup.crypto` (a test
  says so). Keys are separate files made by `keygen`, labelled by kind so a
  public key cannot be loaded as a private one; private key files readable
  by others are refused; `keygen` never overwrites.
- **Files.** Both buckets are listed (read-only by construction: the
  source interface has `list` and `open` only), each object encrypted to a
  blob named by an HMAC of its content (keyed by the signing key, so a name
  reveals nothing). Unchanged objects (same size and ETag) are not read
  again; existing blobs are not uploaded again; an interrupted run's blobs
  are reused by the next. The encrypted index keeps each file's store,
  key, size, SHA-256 and type: private files are restored only to the
  private target. Symbolic links and unsafe keys in a folder source are
  skipped and counted, never followed.
- **Destinations.** One interface (`destination.py`): `S3Destination` for
  any S3-compatible bucket (S3, R2; MinIO in tests) with its own
  credentials, never the machine's; `LocalDestination` for a laptop. Every
  upload is verified by size and a full read-back hash. A failed multipart
  upload is aborted; parts left by a killed process are aborted after a day.
  The destination is refused if it lists without credentials. Errors are
  `DestinationUnavailable` (retried) or `DestinationError` (a setting);
  neither carries a credential.
- **Refusals on staging and production** (`config.py`): a destination that
  is `local` or `minio`, or not https; a backup bucket that is a file
  bucket; and, for the service, file stores read from a folder or MinIO,
  the file stores' key reused for backups, no explicit retention, no keys,
  no release. MinIO is never reported off-server.
- **Restore** (`restore.py`): into a NEW database (refuses one that exists,
  the source's own name, a system database, a confirmation that does not
  repeat it) and EMPTY file targets that are not the live buckets. Then it
  checks the migration version, every table's row count against the
  snapshot's, invalid indexes and unvalidated constraints, the audit log's
  protection, every file's checksum after reading it back, every database
  reference against the restored files, and that the private target cannot
  be read anonymously. A failed database restore drops only the database
  it created.
- **Drill** (`drill.py`): backup, deep verification, restore into a new
  database and disposable targets (MinIO buckets in CI; a temporary folder
  on a server, so no bucket is bought), comparison, then seven injected
  faults on a copy under a separate prefix (a changed dump byte, a cut index,
  a missing manifest, an edited manifest, a missing blob, a wrong recovery
  key, and a restore of an altered set that must create nothing). It
  removes only what it created and records the result.
- **Concurrency.** A PostgreSQL advisory lock and a file lock; a second run
  is `skipped`. Runs left `running` by a dead process are marked
  `abandoned` by the next one.
- **Failures** never delete anything at the destination: the last good set
  stays. The attempt's folder (encrypted pieces, tool output, a report
  with the error and its trace, kept on the server only) moves to
  `failed/`. Transient failures are retried by the service (3 attempts,
  10 then 20 minutes apart by default); each attempt is its own record.
- **Retention** (`retention.py`): founder-set days and minimum sets, the
  newest complete set always kept, only this service's signed manifests
  trusted, blobs collected only when unneeded and older than 48 hours, and
  none at all if a kept set's blob list cannot be checked.
- **Monitoring.** Migration `0018`: `backup_runs`, written by the backup
  service as the schema owner; the application role may read it only (a
  test). The worker's watch adds `backup.failed`, `backup.incomplete`,
  `backup.stale` (no verified **off-server** set within 26 hours, or none
  ever), `backup.drill_failed` and `backup.drill_overdue` (35 days), on
  staging and production (`MARKX_BACKUP_MONITORING`). **An alert generated
  is not an alert received:** it reaches a person only once the Telegram
  alert group is configured (F-18); until then, the log.
- **Deployment.** The API image gains a `backup` stage (the same code plus
  PostgreSQL 17.12's client tools copied from the `postgres:17.12-bookworm`
  image; the default `postgres:17.12` tag is now Debian trixie, whose C
  library the bookworm-based Python image lacks). The Compose `backup`
  service runs `python -m markx.backup serve` as uid 999, read-only root,
  on the backend and egress networks, with the public and signing keys
  mounted and the recovery key absent; `deploy.sh check` refuses a recovery
  key in `/etc/markx`; `deploy.sh` takes a set before every migration.
- **Old format.** `backup.sh`, `scheduled.sh` and `drill.sh` are removed:
  no new CBC dump is ever made. `restore.sh` is kept as
  `restore-legacy-cbc.sh` so a dump in the old format never becomes
  unreadable. MarkX was never deployed, so no real dump in that format
  exists; one on a laptop can be restored and backed up again in MXB2.

**Tested** (commands and results in `docs/DEVELOPMENT_STATUS.md`): 33
encryption and signature tests (every size across chunk boundaries, a bit
changed anywhere, truncation at every boundary, extension, chunks swapped,
dropped or repeated, a foreign header, wrong keys, key rings, legacy files,
key files), 16 configuration tests, 11 retention tests, 16 monitoring tests,
22 PostgreSQL-and-MinIO recovery tests (a full database-and-file recovery
from data made through the API, incremental runs, a missing file, a source
file that does not match its ETag, a key rotation, an unmigrated database, a failed,
empty or foreign dump, an unreachable destination, an interrupted backup
resumed, overlapping runs, a dead run, a public or missing bucket, a
read-back mismatch, an aborted multipart upload, path and link escapes,
every restore refusal, tampering at the destination, a wrong key, the drill
and a failed drill); the CI drill on the demo data; the drill inside the
built `backup` image; and the production rehearsal.

**Not done, and not claimed:** no real destination, bucket, key or alert
channel; no restore on a real server; no measurement of the 4-hour target
on real data volumes; no object lock or versioning on a backup bucket (part
of F-16); files larger than memory are streamed for backup but a restore
reads one file into memory (MarkX stores pictures of at most 20 MB); the
weekly copy to the founder's drive (blueprint F.13) is the founder's choice
of destination and is not automated (a second destination can be a second
`backup` service with another `backup.env`).

## D-095 How the founder works with Claude: the planning Project, the mobile app, branches and reports

**The founder's decisions** (19 November 2026). **Decided.** They concern
how work is asked for, done and reported; they change no code and no
product rule.

(a) A separate Claude Project is the architect and planning hub, and
ChatGPT no longer writes prompts.

(b) The founder works only from the Claude mobile app. Claude Code pushes
its own branches, and `main` changes only on a merge the founder approves.

(c) Each task comes as one prompt in plain words.

(d) Every report is also given as one Markdown file to download.

**Where it is applied:** `AGENTS.md` section 4 (every session starts from
the latest `main` and works on its own new branch; never merge into `main`
without the founder's written approval) and section 4a (the founder's
working rules, including updating `docs/DEVELOPMENT_STATUS.md`,
`docs/DECISIONS.md` and `docs/HANDOFF.md` at the end of every session
before reporting); `CLAUDE.md`. Until this decision every session worked on
`claude/project-scaffold`, which was merged into `main` through pull
request #1 on 19 November 2026.

## D-096 Backup trust hardening: the server cannot delete a backup, an object lock, verified reuse, drills and restores away from the server

**Engineering decision, 19 November 2026** (the independent audit's BK-1,
BK-2, BK-3, BK-6, BK-7 and BK-17; `docs/reports/2026-11-19-independent-audit.md`
sections 3 to 6, 17 and 20). **Built and tested with PostgreSQL 17.12 and
MinIO only. Nothing is connected; no account, bucket or key exists.**
Several parts are **PROVISIONAL**: listed at the end, each for the founder.

**What changed, and why.**

- **BK-1. The server can no longer delete backups.** The backup service
  (`run`, `serve`) only adds, reads and lists; its key is given no delete
  right. `serve` no longer applies retention after each set. Retention is
  `python -m markx.backup prune`, which refuses to run on staging and
  production: it runs on a separate machine with its own key that may
  delete. It removes every version of an object (so space is really freed
  on a versioned bucket and no delete marker is left), leaves what an
  object lock still holds and says so, leaves a set whole when its manifest
  is still locked, and also removes objects already hidden behind a delete
  marker once they are older than the retention period (never what a kept
  set needs). It trusts only the signer PUBLIC key it is given and takes no
  lock: a running backup is protected by the 48-hour blob grace period.
  **The alternative**, the storage provider's own expiry ("lifecycle")
  rules, is documented in the runbook: simpler, but they delete by age
  alone, without knowing which sets are complete or which blobs a kept set
  still needs, so they must never expire objects under `objects/`.
- **BK-1. Object lock.** On staging and production the backup bucket must
  have S3 Object Lock in COMPLIANCE mode with a default retention of at
  least `MARKX_BACKUP_OBJECT_LOCK_MIN_DAYS` (30); `serve` refuses to start
  otherwise (`destination.py`, `check_access`). Every object the server
  writes is checked to be locked after its upload. A blob that a new set
  reuses has its lock lengthened (COMPLIANCE never allows shortening, and
  the server's key cannot), so every object of the newest set stays locked
  at least the minimum period. A laptop and the tests ask for the same
  check with `MARKX_BACKUP_REQUIRE_OBJECT_LOCK=1`.
- **BK-3. A damaged upload is never reused.** The blob ledger
  (`blob-ledger-<keys>.json` in the working folder) records each blob whose
  full read-back matched: its encrypted size, the SHA-256 of its encrypted
  bytes and the destination's own fingerprint (ETag) right after the check.
  A later run reuses a blob only when the destination lists it with that
  size and that ETag; otherwise it uploads it again, over it (the server
  cannot delete it, so "treat it as never uploaded" is the fix). A blob
  whose check fails is dropped from the ledger at once; even an interrupted
  run keeps the ledger. Every index entry now records its blob's
  `ciphertext_bytes` and `ciphertext_sha256`; `verify` checks each blob's
  size without decrypting, and `verify --deep` reports a blob uploaded
  again since a set (its bytes differ, it still decrypts to the file). A
  set is written `complete` only when every one of its blobs passed in
  this run or is unchanged since it did (`files.verified_blobs`).
- **BK-2. Drills and restores never run on the server.** `verify`,
  `restore`, `drill` and `prune` refuse to run when `MARKX_ENV` is staging
  or production: the recovery key must never come to the server. `drill
  --from-destination` is the monthly drill on a separate, throwaway
  recovery machine: it takes no backup, reads the newest complete set (or
  `--set`) with the bucket's READ-ONLY key, restores it into a temporary
  folder and a throwaway PostgreSQL, and puts a LOCAL copy of the set
  through the seven injected faults, so it never writes to or deletes from
  the bucket. `infra/backup/recovery-host.sh` starts that PostgreSQL: the
  pinned 17.12 image, `--network none`, reached through a Unix socket only,
  no secret. The drill's report is entered on the server with `python -m
  markx.backup record-drill --report FILE`, which checks that the set it
  names exists and verifies, so `backup.drill_overdue` keeps working.
- **BK-6. A restore cannot harm the recovery machine.** `pg_restore` runs
  logged in as `markx_migrator` (the owner), never the superuser, and the
  restored copy is checked as `markx_migrator` and `markx_app`. A `SET
  ROLE` would not do: the archive could `RESET ROLE`. The superuser only
  checks the target is new, runs bootstrap.sh (our own SQL) and drops a
  database the restore made. Proved by a test: a forged, correctly signed
  set whose restore runs `COPY ... TO PROGRAM` runs it as the superuser and
  is refused as the owner. Found while doing it: bootstrap.sh's default
  privileges would have given `markx_app` UPDATE and DELETE on every table
  the owner creates during the restore (the archive's grants only add), so
  the audit log would have lost its protection. The restore now clears
  those default privileges in the new, empty database first; the archive
  restores the source's own at its end. A test compares every table's
  owner and grants with the source's. Sets made after a suspected break-in
  on the server must not be trusted (runbook).
- **BK-7. A restore never resets a password.** When the MarkX roles
  already exist on the target PostgreSQL, the restore never passes
  `MARKX_DB_*_PASSWORD` to bootstrap.sh, and refuses to run when they are
  given. It logs in with `MARKX_RESTORE_OWNER_PASSWORD` and
  `MARKX_RESTORE_APP_PASSWORD` (else bootstrap's defaults, right on a
  throwaway container). The BK-2 refusal alone does not cover this: a
  machine with `MARKX_ENV` unset could still point `PGHOST` at production.
  The production rehearsal's drill now passes those login passwords
  instead of the reset ones.
- **BK-17. Least privilege in the tests and CI.** `infra/backup/minio-least-privilege.sh`
  makes five MinIO users (development values only): the server's backup
  key (add, read, list, lengthen a lock, abort its own uploads; no delete),
  the recovery machine's key (read and list), the retention key (read, list,
  delete every version), the file stores' reader, and a key for the drill's
  own `markx-drill-*` buckets. The tests' file buckets are named
  `markx-test-files-*` so the reader's policy can name them (MinIO matches a
  wildcard at the end of a bucket name only). CI's PostgreSQL service and
  client tools are pinned to `postgres:17.12`.

**Not done here, recorded for later.** Moving manifest signing off the
server (a co-signer away from it) would stop a compromised server from
forging sets (audit 3B, BK-6's optional part); it is a later option with
an operating cost, not built. Still open from the backup findings: BK-4
(alerts that work without the server), BK-5 (an off-server escrow of the
application secrets), BK-8 to BK-16 and BK-18; scheduled deep verification
(BK-11) is not built either.

**PROVISIONAL, for the founder to confirm.**

- **P-096-1. An object lock is required on staging and production**
  (`config.py`, `object_lock_required`). It costs storage: nothing can be
  removed before its lock ends, so the bucket holds at least the lock
  period of sets. Confirm with F-16.
- **P-096-2. COMPLIANCE mode, not GOVERNANCE** (`destination.py`,
  `_checked_lock`). Nobody, not even the account owner, can delete a
  locked object early; a mistake costs storage until the lock ends. Confirm
  with F-16.
- **P-096-3. The minimum lock is 30 days** (`MARKX_BACKUP_OBJECT_LOCK_MIN_DAYS`,
  the blueprint's backup period, H.2). Confirm with F-16 and F-20.
- **P-096-4. The bucket's default retention should be the minimum plus 14
  days** (44), so that a reused blob's lock is lengthened about once every
  two weeks instead of every night (each lengthening is one request per
  blob). A runbook recommendation, not enforced. Confirm with F-16.
- **P-096-5. Retention is run by hand, monthly, at the drill**, from the
  recovery machine with the retention key (`prune`, dry run first), rather
  than by the provider's expiry rules. Confirm with F-20.
- **P-096-6. The recovery machine is the recovery-key holder's own laptop**
  by default; a free CI runner works the same way (CI does it on every
  push with test keys), but holding the real recovery key in a CI system
  is a custody choice for F-19.
- **Cloudflare R2 is NOT VERIFIED.** R2 has its own "bucket locks"; whether
  they answer the S3 object-lock calls this code makes, whether a per-object
  lock can be lengthened there, and how R2 answers a delete of a locked
  object are all UNKNOWN. Nothing contacted R2. If R2 does not answer the
  S3 call, the service refuses an R2 bucket on staging and production, by
  design. To test once F-16 is decided (runbook, "To test on the real
  provider").

**Where:** `apps/api/markx/backup/` (`config.py`, `destination.py`,
`runner.py`, `retention.py`, `database.py`, `restore.py`, `drill.py`,
`__main__.py`); tests `apps/api/tests/storage/test_backup_trust.py`,
`apps/api/tests/unit/test_backup_commands.py` and the least-privilege
fixtures in `apps/api/tests/storage/test_backup_recovery.py`;
`infra/backup/minio-least-privilege.sh`, `infra/backup/recovery-host.sh`;
`.github/workflows/ci.yml`; `infra/production/rehearsal/rehearse.sh`;
`docs/runbooks/backup-and-restore.md`; `docs/DEPLOYMENT.md`;
`infra/production/env/backup.env.example`.

## D-097 Checks run once per change, documents-only changes skip the heavy jobs, a narrower secret-scan allow-list

**Engineering decision, 20 November 2026.** CI configuration, the
secret-scan settings, `.gitignore` and documents only: **no product code
changed, nothing was deployed, no account was created, no money was spent.**

**The problem.** `ci.yml` ran on `push` (every branch) and on
`pull_request`. A push to a branch with an open pull request therefore
started the full CI twice (pull request #4: runs 144 and 145 on `adf128a`,
146 and 147 on `3085cc7`, 148 and 149 on `f7df3ec`). The concurrency group
was `ci-${{ github.ref }}`, which is `refs/heads/<branch>` for the push and
`refs/pull/<n>/merge` for the pull request: two different groups, so
neither run could cancel the other.

**What changed, and why.**

- **One run per change (`ci.yml`).** CI runs on pushes to `main`, on pull
  requests and by hand (`workflow_dispatch`). A push to a branch without a
  pull request no longer runs it: open a pull request or start it by hand.
- **Grouped by pull request number.** Runs of one pull request share the
  group `ci-pr-<number>` with `cancel-in-progress`, so a newer push cancels
  the older run of that pull request. Every other run (main, by hand) has a
  group of its own (`ci-run-<run id>`) and is never cancelled. **Not by
  branch name**: on a public repository a fork's pull request may come from
  a branch also called `main`, and a branch-named group would let it cancel
  main's runs.
- **Documents-only changes skip the heavy jobs.** A new first job, "What
  changed (documents only?)", compares the change with its base (a pull
  request: its base commit; a push to main: the commit before the push;
  `git diff --no-renames`, so a file moved into `docs/` also counts where it
  left). A change is documents only when every changed file ends in `.md`
  and is outside `apps/`, `infra/` and `.github/`. Then API, Web app,
  Containers and the Production stack rehearsal are skipped. Anything it
  cannot decide (started by hand, a new branch, a base it cannot find, an
  empty comparison) counts as code: every job runs. **The Security job
  (Gitleaks, pip-audit, npm audit) always runs**, documents included,
  because a document can leak a secret as easily as code.
- **Documents a test or check reads.** Searched before writing the rule:
  no test, script, Dockerfile or workflow reads the text of any `.md` file
  (they are only named in comments and messages, e.g.
  `docs/runbooks/rollback.md` in `deploy.sh`; `test_provisional_decisions.py`
  reads code under `markx/`, not `docs/DECISIONS.md`). The one reader is
  Gitleaks, which always runs. The `.md` files inside `apps/`
  (`apps/web/AGENTS.md`, `apps/api/migrations/README.md`) are inside the
  images' build folders, so they count as code. The rule keeps a list,
  `read_by_checks`, for any document a check reads in future.
- **A single "CI result" job** runs last, always. It passes only when "What
  changed" and Security passed and each heavy job passed (code change) or
  was skipped (documents-only change). A failure, a cancellation, or a
  heavy job skipped on a code change fails it. A documents-only pull request
  therefore shows a passing result instead of waiting.
- **A code change still runs every job it ran before**: API (with both
  recovery drills), Web app, Security, Containers and the Production stack
  rehearsal. Nothing in those jobs changed.
- **Browser journeys (`journeys.yml`)** run on pull requests and on pushes
  to `main` that touch `apps/`, `infra/` or the workflow (the same file
  filters as before), and by hand on any branch. A pull request's runs
  share the group `journeys-pr-<number>` (by number, never by branch name),
  so a newer push cancels the older run of that pull request: one run per
  push. A run on main has its own group (`journeys-main-<run id>`), so a
  newer run never cancels it, running or waiting; started by hand on
  another branch, a newer run of that branch supersedes the older. A push
  to a branch without a pull request does not start them.
- **Changed before merging, at the founder's request (20 November 2026).**
  The first version of this pull request ran the journeys only on `main`
  and by hand. The founder withdrew that instruction: a pull request that
  changes the screens could then be merged before they ran. They start by
  themselves on such pull requests again, as described above.
- **W-1, the secret-scan allow-list (`.gitleaks.toml`).** The independent
  audit (section 9: "Gitleaks line-level allowlist can hide real secrets")
  found that `regexTarget = "line"` ignored a whole line containing
  `dev-only`, `test-only` or `not-a-real-secret`, so a real key with a
  "dev-only" comment beside it was never reported. The allow-lists now test
  each pattern against the value Gitleaks found (`regexTarget = "secret"`),
  and the three exact values (the development encryption key, the tests'
  Fernet key, the public Turnstile test site key) are anchored with `^...$`.
  Proved in a throwaway repository: a random key on a line commented
  `# dev-only` was hidden by the old file and is reported by the new one;
  `markx-dev-only-token-...` and the development key are still allowed.
  Over the whole history (every branch and pull request) the new file finds
  nothing.
- **`.gitignore`** ignores `*.pem` and `*.key` (TLS, backup and signing
  keys). No tracked file matched either pattern.

**The whole-history secret scan (20 November 2026).** Every branch and
every pull request's commits fetched (8 branches, pull requests #1 to #4;
140 commits, 4 of them merges). Gitleaks 8.28.0 and TruffleHog 3.90.0 from
their GitHub releases, checksums verified.

- Gitleaks, default rules only, config kept outside the repository: 7
  findings, all `generic-api-key`, all one of two labelled values: base64
  of `test-only-not-a-real-key-32bytes` (the tests' Fernet key, 6) and of
  `dev-only-encryption-key-32bytes!` (the development key in
  `markx/core/config.py`, which staging and production refuse, 1). **Not
  secrets.**
- Gitleaks with the repository's `.gitleaks.toml`, old and new: no leaks.
  Gitleaks reported 135 commits scanned where Git has 136 non-merge
  commits; two of them only delete lines and cannot add a secret. Which
  one Gitleaks did not count: UNKNOWN.
- TruffleHog (`--no-verification`, so no candidate value was sent to any
  provider): 0 verified, 2 unverified, both the test URL
  `https://user:pass@...example` in tests that check such addresses are
  refused. **Not secrets.**

**Not verified.** Whether `main` has branch protection with required
checks: UNKNOWN (no tool here reads it). Either way: GitHub counts a skipped
job as passed, and "CI result" gives one name to require. The
documents-only path ran locally against real commits; it runs on GitHub
only once a documents-only pull request or push to main exists.

**On GitHub (pull request #5, `ec64a85`):** the branch push started no
run; opening the pull request started one, CI 151, which passed every job
(What changed found code, so all ran, the production rehearsal included);
Browser journeys 28, started by hand on the branch, passed. The next
commit (`65d1669`, documents) started one run again, CI 152, which passed
every job. The commit that makes the journeys start on pull requests
again (`45f4f35`): CI 153 and Browser journeys 29 passed. (Added by D-098:)
merged into `main` on 20 November 2026 as `d01fef7`; CI 154 and Browser
journeys 30 passed on `main` there.

**Where:** `.github/workflows/ci.yml`, `.github/workflows/journeys.yml`,
`.gitleaks.toml`, `.gitignore`; `docs/SETUP.md` and `docs/ARCHITECTURE.md`
(the journeys and CI triggers).

## D-098 One staff conflict-of-interest check for every staff decision (H1); phone numbers in any digits (B-3)

**Engineering decision, 20 November 2026.** Follows the blueprint (C.5:
nobody decides their own case; P.1: one stored form of a phone number).
Product code, tests and documents. **Nothing deployed, no account created,
no money spent.** Branch `claude/staff-conflict-phone-fixes-qkiixq`, from
`main` at `d01fef7`.

### H1: staff conflict of interest

**The problem (independent audit, §8, §9, §11; earlier finding b).** The
check `_refuse_own_seller` (`sellers/service.py`) was used only by seller
verification. A member of staff who belonged to a store could still decide
its disputes, hide or publish its reviews, take its offers down or restore
them, close reports about it, dispatch its orders and reissue its handover
codes; a member of staff who placed an order could do the same to their own
order (reissuing one's own handover code resets the lock after wrong
codes). A refused attempt was not recorded anywhere.

**What changed.** One shared check, `refuse_conflict` in
`markx/trust/conflict.py`. Each staff action calls it as soon as it has
found the thing it acts on and before it changes anything. It refuses:

- an active member of any store concerned (`conflict_of_interest`, the
  existing code and message: "You belong to this seller, so another staff
  member must decide.");
- the buyer of the order concerned (`conflict_own_order`: "You placed this
  order, so another staff member must handle it.");
- the author of the review or report concerned (`conflict_own_submission`:
  "You wrote this yourself, so another staff member must handle it.").

Each refusal is HTTP 403 and is written to the audit log as
`staff.conflict_refused` (the actor, the thing, `after.attempted` the
action, `after.reason` `own_store`, `own_order` or `own_submission`, and
the store). The row is written in its own short transaction
(`session_scope`, as `notifications/delivery.py` does), because the
request itself fails and rolls back. The web app shows the two new codes
in English and Amharic (`apps/web/messages/*.json`; the Amharic wording,
like the rest, awaits a native editor). `_refuse_own_seller` now calls the
shared check, so seller verification behaves as before and its refusals are
recorded too.

**Every staff action covered** (19):

| Action (route under `/admin`) | Store checked | Also refused |
| --- | --- | --- |
| Seller: request documents, approve, reject, verification level, recheck, suspend, reinstate (`/sellers/{id}/...`) | the seller | (already checked before D-098; now recorded) |
| Seller document review (`/sellers/{id}/documents/{doc}/review`) | the seller | (already checked; now recorded) |
| Offer takedown, restore (`/offers/{id}/remove`, `/restore`) | the offer's seller | |
| Staff dispatch (`/orders/seller-orders/{id}/dispatch`) | the seller order's seller | the order's buyer |
| Reissue handover code (`.../reissue-code`) | the seller order's seller | the order's buyer |
| Resolve a problem (dispute) (`.../resolve-problem`) | the seller order's seller | the order's buyer |
| Moderate a review, publish or hide (`/reviews/{id}/moderate`) | the reviewed seller | the review's author |
| Resolve a report, one or all on its target (`/reports/{id}/resolve`) | the store of the reported offer, store or review; for a product, the store that proposed it | every reporter of the reports closed, and the author of a reported review (P-098-2) |
| **Not in the audit's list:** remove a picture (`/catalog/images/{id}/remove`) | the store whose real photo it is (none for a catalogue picture) | |
| **Not in the audit's list:** approve, archive (reject), merge a product (`/catalog/products/{id}/...`) | the store that proposed or owns it (both products of a merge) | |

**Searched and not covered, with the reason.** Every mutating route behind
`require_staff` was listed from the routers. The rest decide nothing about
a particular store, order, offer or review: categories, attributes,
brands, creating catalogue products and pictures, restricted terms,
delivery zones and rates, search synonyms, settings, staff accounts
(`/admin/staff`), exports (reading), opening a seller's document (reading,
a five-minute link), and seller invitations (an invitation names a phone
number, not a store; approving the application it leads to is checked).
Editing the text, variants or aliases of a product a store proposed is not
checked either: it is editing, not a decision, and the approval is checked.
Whether the founder wants those checked too: a question, not decided here.

**PROVISIONAL, for the founder to confirm.**

- **P-098-1. No override.** When no other member of staff can act (for
  example only one person holds the role), the case waits. There is no
  "act anyway" path, by instruction. The question is F-21 below
  (`markx/trust/conflict.py`).
- **P-098-2. Whoever filed a report may not close it**, nor a report about
  their own review, so a member of staff cannot report a rival store and
  then action the report (`markx/reports/service.py`). The safest default;
  the founder may prefer to allow it.

**Proof.** `tests/api/test_staff_conflict.py`, 22 tests: for each action
above the insider (a store member, or the order's buyer, or the author) is
refused with the right code and message, the attempt is in the audit log
with its reason, nothing changed, and an unrelated member of staff is then
allowed; a refusal asked twice is recorded twice; someone removed from the
team is no longer refused. With the check switched off, 22 of 23 tests
(these and the existing `test_a_staff_member_cannot_decide_about_their_own_store`)
fail; the one that passes is the "left the team" test, as it should.

**One existing test changed, not weakened.** Three tests in
`tests/db/test_dispute_contention.py` decided disputes with
`Actor(type="staff", user_id=<the buyer's id>)` ("any real user id will do
here"): the buyer deciding their own dispute, which D-098 now refuses. They
now act as the bazaar's own member of staff (`_staff`); every assertion is
unchanged, and all four tests in the file pass.

### B-3: phone numbers with non-English digits

**The problem.** `markx/core/phone.py` checked the last eight digits with
`\d`, which in Python matches a decimal digit of any script, while every
phone column's database check accepts only `0` to `9`. A number such as
`09١١٢٣٤٥٦٧` (the first two digits plain, the rest Arabic-Indic) passed the
check and the database refused it: a server error (500), at sign-in,
addresses, applications, team members, product requests and the rider's
phone. A number typed entirely in another script was refused with the
ordinary message, which is not helpful either.

**Choice: convert, not refuse** (the friendlier option). Before the number
is read, every decimal digit (Unicode category Nd: Arabic-Indic, Persian,
Devanagari, Bengali, full-width and the rest) becomes the ASCII digit it
stands for; the pattern now says `[0-9]`, so nothing else can reach the
database. Characters that are not decimal digits are refused as before with
"Enter an Ethiopian mobile number" (422): the Ethiopic numerals ፩ to ፱ (no
zero; not used for phone numbers), superscripts, letters. Every place that
reads a phone number goes through `normalize_phone` (searched): code
sign-in, staff sign-in, staff accounts, seller invitations, addresses
(`phone`, `phone2`), seller applications and contact phone, team members,
product requests, the rider's phone (seller and staff dispatch), the SMS
sender (`to_e164`, `phone_reference`) and the development SMS inbox. The
last raised an unhandled error for any bad number; it now answers 422. The
web app does not check phone numbers itself (searched), so nothing changed
there.

**Proof.** `tests/unit/test_phone.py` (new cases; a test builds
`0911234567` in every decimal-digit script Unicode has and checks the
result against the database's own pattern); `tests/api/test_phone_digits.py`,
45 tests, at every entry point above, in Arabic-Indic, Persian, full-width
and the mixed form, each with an Ethiopic-numeral refusal. Run against the
old `phone.py`, these tests fail with the database's check violations on
`users`, `otp_challenges`, `shipments` and `product_requests`.

### Documents

The documents said pull request #5 was not merged, and called the D-096
fixes "on the D-096 branch". Both are merged: #4 as `773bbb6`, #5 as
`d01fef7` (20 November 2026; CI 154 and Browser journeys 30 passed on
`main` at `d01fef7`). Corrected in `docs/DEVELOPMENT_STATUS.md` and
`docs/HANDOFF.md`.

**Where:** `apps/api/markx/trust/conflict.py` (new), the staff services in
`sellers`, `offers`, `orders`, `reviews`, `reports`, `images`, `catalog`;
`apps/api/markx/core/phone.py`, `apps/api/markx/main.py`;
`apps/web/messages/en.json`, `am.json`; the tests named above.

## D-099 Order life-cycle hardening: stalled deliveries go to staff (M6), limits on unanswered holds and a cancellation cool-down (H2), the commission cap applied; a phone-digit test for sign-in limits

**Engineering decision, 20 November 2026.** Follows the independent audit
(`docs/reports/2026-11-19-independent-audit.md`, section 8 and section 17
item 8), D-086, D-087 and D-088. Product code, one migration (`0019`),
tests and documents. **Nothing deployed, no account created, no money
spent, no commission rule created.** Branch
`claude/order-lifecycle-hardening-1djdof`, from `main` at `c70b338` with
the complete history.

### M6: parts on the road or after a failed handover never expired

**The problem (audit §8, confirmed in the code first).** The overdue job
(`cancel_overdue_fulfilment`, D-043) covers only `confirmed` and `ready`. A
part `out_for_delivery` or `delivery_failed` that the shop never moved on
kept its held stock and one of the buyer's open-order places for ever, and
nobody was told. Only the shop can move a part out of these two states.

**What changed** (`markx/orders/stalled.py`, new; `orders/service.py`
`open_order_count`; `ops/checks.py` `stalled_deliveries`):

- Each state has a time limit, counted from the moment the part last
  entered it (its latest status event), so a retry starts the clock again.
  A part on the road is never called stalled before its own promised
  delivery time (rates allow up to 720 hours).
- Once the limit passes, the operations watch reports the part to staff by
  order code: `orders.stalled_on_the_road` and
  `orders.stalled_after_failed_handover` (warnings). Staff follow it up with
  the shop through the orders desk. The part keeps its status; the buyer and
  the shop still see it and can still act (the buyer's code still works, the
  shop can still record a failure, a retry or the return).
- It stops counting against the buyer's open orders. **Safe:** the buyer
  cannot move it on, and no goods, stock or money move. A part that the shop
  returns becomes final and frees the place anyway, so a buyer who refuses
  at the door gains nothing from this.
- **Its stock is never released by the system, and the part is never
  ended by it.** The goods are with a rider, the buyer or somewhere unknown:
  releasing the hold could sell a unit the shop no longer has. A paid part
  must never end undelivered without staff (D-086); since D-087 a payment
  can only be recorded from the handover on, so only a part paid before
  D-087 can be in these states with a payment. The stock comes back when the
  shop records the return (`return_to_seller`) once the goods are on the
  shelf, or leaves the shelf for good when the part completes. Only the
  shop's own stock is held, and only by the shop's inaction: a buyer cannot
  keep a part in either state.
- A paid part after a failed handover is left out of the new check: it is
  already reported a day after the failure by `orders.paid_delivery_failed`
  (D-086), so staff are not told twice.

**Not built:** a staff button that closes a stalled part or releases its
stock (P-099-7 below). Staff can already dispatch on a shop's behalf and
reissue the handover code (D-065, D-098).

### H2: a rival could keep a shop's stock held

**The problem (audit §8, §9, confirmed).** Every order holds its units at
once, until the shop answers or the response window passes. One buyer
could hold up to 20 units of an offer with a single unanswered order (the
cart's line limit), and order, cancel and order again with no limit. The
only bound was three open orders per buyer.

**What changed** (`place_order` in `orders/service.py`, under the buyer's
cart lock, so two checkouts of one buyer cannot both pass):

- **Per offer and per shop:** the units one buyer's unanswered (`placed`)
  parts may hold: at most 5 of one offer and 10 of one shop, all its offers
  together. Refusals: `unconfirmed_offer_limit` and
  `unconfirmed_store_limit` (409), with the limit in the details. A part
  the shop confirmed or declined, or that expired, no longer counts.
- **Cool-down:** a buyer who cancelled 3 orders within 24 hours may not
  place another until the oldest of those is 24 hours old
  (`cancellation_cooldown`, 409, `order_again_at` in the details). Only the
  buyer's own cancellations count; an order counts once however many of its
  parts were cancelled; a shop's decline or an expiry never counts, so a
  shop cannot use declines to block a buyer.
- The web app shows the three refusals in English and Amharic
  (`apps/web/messages/*.json`; the Amharic awaits a native editor, like the
  rest).

**Why per buyer, not one limit for all buyers together (a choice for the
founder to confirm, P-099-3/4).** A limit on how much of an offer all
unanswered orders together may hold would refuse every other buyer once a
rival filled it: it would make blocking a shop's online sales cheaper, not
harder. Per-buyer limits never stop one buyer because of another. Several
accounts working together are bounded by the same limits on each account
(5 units of an offer, 10 of a shop, 3 open orders, 3 cancellations a day),
and each account needs its own verified phone number (D.2). The shop can
also decline suspicious orders, which frees the stock at once. What this
does not stop: many accounts with many phone numbers. A buyer reliability
score (blueprint D.10, Release 2) is the further step; not built.

### The commission cap was stored but never applied

**The problem (audit §11, D-086 §5, D-088 item 1, confirmed).**
`commission_rules.cap_santim` was never read and `fee_charges.cap_applied`
was always false: a capped rule would have charged its full rate.

**What changed.** Applied, not refused:

- Migration `0019` adds `order_items.commission_rule_id` and
  `order_items.commission_cap_santim`, with two checks: a cap is never
  negative, and a capped line names its rule. Both are empty on every
  existing line (no rule exists, D-088); nothing is changed or deleted.
- At placement the line copies the rule and its cap with the rate
  (`commission_rate`, which replaces `commission_bps`), so a later rule
  never changes a placed order (J.8).
- One calculation, `markx/payments/fees.py` `seller_order_fee`, used for
  the estimate the shop sees before confirming and for the fee charged at
  completion: each line's share at its rate, then each rule's cap on the sum
  of the part's lines under that rule. `cap_applied` is now set.
- **Reading of "cap per order"** (blueprint: "an optional cap per order"):
  per seller's part (the thing a shop is charged for), per rule. This is the
  stricter reading for the shop: two phones in one part under a 500 birr cap
  pay 500 birr, not 1,000. The founder may read it differently when setting
  caps (F-10); the code then changes in one function.
- **Commission stays at zero (D-088).** No rule was created; with no rule
  the fee is zero, nothing is copied and nothing reaches the ledger, as
  before. D-088's other mandatory items (a staff tool for rules, fee reversal,
  invoicing, statements, payouts) are still not built.

### Phone numbers in other digits: sign-in limits (pull request #6 review)

A saved test, `tests/api/test_phone_digit_limits.py`, proves that typing the
same number in Arabic-Indic, Persian, full-width or mixed digits is never a
way around: the resend cool-down, the hourly code limit per number, the lock
after five wrong codes (in every style, the right code included), the staff
lock after five failed sign-ins, and the checks that one number is one
account, one staff member (`staff_exists`), one open invitation
(`invitation_exists`) and one team member (`already_member`). No product
code changed for it: D-098 already keys every limit on the stored number.
The test fails with the phone code from before D-098 (8 of 8) and passes on
`main`.

### PROVISIONAL values (THE FOUNDER MUST CONFIRM OR CHANGE THEM BEFORE MARKX GOES LIVE)

Each is a setting in `markx/core/settings_store.py` (the one place), marked
`PROVISIONAL (P-099-n)` there, in its description on the admin settings
screen, and checked by `test_the_new_limits_are_provisional_settings`. Staff
can change each one in the settings screen, audit-logged.

| | Setting | Value | Why this value |
| --- | --- | --- | --- |
| P-099-1 | `orders.out_for_delivery_limit_hours` | 48 hours, never less than the part's promised delivery time | A rider delivery in town is promised within a day (the test zones use 24 hours); two days leaves room for a late rider or a busy day before staff are troubled |
| P-099-2 | `orders.delivery_failed_limit_hours` | 72 hours | A retry or a return normally follows within a day or two; three days covers a weekend. Unpaid parts only; paid ones are already reported after one day (D-086) |
| P-099-3 | `orders.max_unconfirmed_units_per_offer` | 5 units | A household buys one or two of an item; five covers a family or a small office. A buyer who needs more orders them once the shop confirms |
| P-099-4 | `orders.max_unconfirmed_units_per_seller` | 10 units | Two full offers' worth from one shop before it answers; ordinary baskets are far smaller |
| P-099-5 | `orders.cancellations_before_cooldown` | 3 orders | One or two cancellations a day (a changed address, a better price) are ordinary; a third in a day is not |
| P-099-6 | `orders.cancellation_cooldown_hours` | 24 hours | The same day: an abuser is limited to three cancel-and-reorder rounds a day per account |
| P-099-7 | (a rule, not a setting) | A stalled part keeps its stock until the shop records the return or the handover | Releasing it could sell goods the shop no longer has; F-22 asks whether staff should get a button |

**How an honest buyer is affected.** Not at all in ordinary buying. They
meet a limit only by ordering more than 5 of one item or 10 items from one
shop before the shop has answered (they wait for the shop's confirmation,
usually under 30 business minutes, then order the rest), or by cancelling a
third order within a day (they wait until the first of those is a day old).
Each refusal says so in their language, and nothing is held for a refused
order. A buyer whose delivery stalled is helped: that order no longer takes
one of their three open-order places.

**Proof.** Every test below fails on `main` at `c70b338` and passes here,
except the four marked "guard", which check that nothing ordinary changed
and pass on both:

- M6: `tests/api/test_stalled_deliveries.py`, 8 tests (8 fail on the old
  code: no check, and the stalled part still refuses the buyer's next order
  with `too_many_open_orders`).
- H2: `tests/api/test_stock_hold_limits.py`, 7 tests (4 fail on the old
  code: 6 units accepted, a fourth order accepted after three cancellations;
  3 guards: other buyers unaffected, a confirmed or declined order frees the
  units, an ordinary buyer is never paused).
- Cap: `tests/unit/test_fees.py`, 7 tests (the module is new);
  `tests/api/test_commission_cap.py`, 5 tests (4 fail on the old code: the
  fee charged was 1,185 birr instead of the 500 birr cap, and the rule and
  its cap were not copied onto the line; 1 guard: an uncapped rule charges
  as before).
- Phone digits: `tests/api/test_phone_digit_limits.py`, 8 tests (8 fail with
  the phone code from before D-098).

No existing check or test was weakened, removed or changed.

**Where:** `apps/api/markx/orders/stalled.py`, `markx/payments/fees.py`
(new); `markx/orders/service.py`, `selectors.py`, `models.py`;
`markx/ops/checks.py`; `markx/core/settings_store.py`, `settings_am.py`;
`migrations/versions/20261120_0900_commission_cap_on_order_lines.py`;
`apps/web/messages/en.json`, `am.json`; the tests named above.

## D-100 Frontend resilience: one safe way to call the API, "try again", error pages in both languages, a network-cut journey, axe in the journeys

**Engineering decision, 20 November 2026.** Follows the independent audit
(`docs/reports/2026-11-19-independent-audit.md`, section 10 and section 17
item 9) and known defect **e** in `docs/DEVELOPMENT_STATUS.md`. The website,
its tests, the browser-journeys workflow and documents only. **The API is
not changed. Nothing deployed, no account created, no money spent.** Branch
`claude/frontend-resilience-errors-g4z33c`, from `main` at `fae2514` with
the complete history.

### The problem (checked in the code first)

Every browser call used `browserApi` (openapi-fetch) or `sendForm`, and
about 20 components awaited them without a `try`. When the connection
dropped, `fetch` threw, the code after the `await` never ran, and the
button or form stayed disabled for good with no message. **Seen on `main`
(`fae2514`) in Chromium:** after "Add to cart" with the browser offline,
the button still read "Adding…" and was disabled 20 seconds later, and
still 5 seconds after the connection came back; no message. A crash's
plain "Internal Server Error" or a proxy's HTML 502 page gave the generic
"something went wrong" at best. There was no `error.tsx` or
`global-error.tsx`: a page whose server render failed showed Next.js's
unlocalized default page.

### What changed

- **One safe call** (`src/lib/api/browser.ts`). `browserApi` keeps the same
  typed client and the same header middleware (the `X-MarkX-Client` header
  and the CSRF token are sent exactly as before; their code is unchanged).
  Around it: every method is guarded and **never throws**; a call is given
  up after **30 seconds** (uploads **120 seconds**, both PROVISIONAL), the
  time limit also covering a body that stops halfway; a failure becomes one
  of two codes shaped like the API's own errors: `network_unavailable` (no
  connection, time-out, unreadable answer) and `server_unavailable` (an
  answer of 500 or more that does not carry the API's error code: a proxy
  page, a crash). The API's own refusals, its 5xx ones included
  (`storage_unavailable`), pass through unchanged. `sendForm` (photos,
  documents) and a new `getSafely` (the staff CSV download) follow the same
  rules. `isConnectionProblem(code)` tells the two apart from refusals.
- **One notice** (`src/components/Resilience.tsx`, `ProblemNotice`). For a
  connection or server failure it shows the shared words ("No connection.
  Check your internet, then try again." / "MarkX could not answer just now.
  Please try again in a moment.", and their Amharic) and a **"Try again"**
  button; inside a form the button sends the form again with what the
  person typed, elsewhere it repeats the call. For the API's own refusals
  it shows the component's words as before, without the button (trying
  again would not help). The alert stays a `<p role="alert">`, so screen
  readers and the journeys read the same element as before.
- **Every part of the website that calls the server uses them** (22
  component files, 104 calls to the server):
  add to cart; the cart (reading it and each change, which keeps the cart
  on screen when a change does not get through); checkout (reading the
  cart, review, place order, new address); the buyer's order buttons and
  problem report; problem messages; reviews; reports; product requests;
  photo uploads and withdrawals; account forms and "sign out everywhere";
  sign out (a connection failure now keeps the person on the page instead
  of sending them home still signed in; any answer from the API leads home
  as before); buyer and staff sign-in; the Telegram connection; the shop's
  check-in, offer rows, order actions, review replies, every seller form
  and opening a document; the product form; every staff form, the staff
  account form, document links, synonym removal and the CSV export. The
  search box's suggestions already caught failures and stay silent by
  design. Four places that used to fail **without any message** now say
  so: the shop's check-in, staff document links, synonym removal and
  checkout's cart reading.
- **Placing an order twice is impossible by retrying.** Checkout keeps its
  idempotency key across "try again" (a new key only after a new review),
  and the API returns the existing order for the same key (G.5). The
  journey proves it with the answer lost after the server took the order.
- **Error pages** in the page's language, never showing the error (no
  message, code, digest or stack): `app/[lang]/error.tsx` (the whole site
  under a language, and a section frame that fails), `(shop)/error.tsx`
  (inside the shop's header and footer), `admin/error.tsx` and
  `admin/(desk)/error.tsx`, `seller/error.tsx` and
  `seller/[sellerId]/error.tsx`. Each has "Try again" (Next.js `retry()`,
  which fetches the section again) and a way back (home, the seller area
  or the staff area), and says "You seem to be offline" when the browser
  knows it is. `app/global-error.tsx` replaces the root layout when even it
  fails: both languages, Amharic first, like the 404 page.
- **The words** live in both message files (`apiErrors.network_unavailable`,
  `apiErrors.server_unavailable`, `errors.tryAgain`, `errors.retrying`,
  `errors.pageTitle`, `errors.pageLead`, `errors.offlineLead`,
  `errors.goSeller`, `errors.goAdmin`); the root layout hands them to every
  page once. `global-error.tsx` cannot read the message files (they would
  go into every page's script), so `src/lib/fallback-text.ts` holds a copy
  that a unit test keeps identical to the message files. The Amharic is
  the engineer's; a native editor has not reviewed it (as for all Amharic
  text, audit §10).

### Tests

- `src/lib/api/browser.test.ts` (14 tests): a dropped connection, a request
  that hangs, a body that stops halfway, a proxy page, a crash's text, an
  unreadable success, the API's own refusals kept, success unchanged, and
  the app header and CSRF token still sent on a change and not on a read;
  the same for uploads and the CSV download.
- `src/components/error-pages.test.ts` (26 tests): every section's error
  page in both languages, with try again and the right way back, without
  the error's message, digest or stack; the whole-site page; the notice;
  the copy of the words equal to the message files.
- `e2e/network-recovery.mjs`, in the browser-journeys workflow after the
  other purchase journeys: add to cart offline; a proxy's 502 page on the
  cart; "Place order" offline (nothing placed); the answer lost after the
  server took the order; "Try again" shows that same order and exactly one
  new order exists; then the API is stopped by the journey itself: the
  error page in English and Amharic with no details, the API started
  again, "Try again" shows the page. The shop then declines the test order
  (a buyer's cancellation would count towards the D-099 cool-down).
  **Against `main` it fails at step 1** (no message; the button stuck).

### Accessibility check in the journeys (axe)

`axe-core` 4.14.0 (released 5 October 2026, no dependencies, pinned
exactly; the newer 4.14.1 was four days old and not taken) runs through
`e2e/a11y.mjs` against the WCAG 2.1 A and AA rules on every page the new
journey visits, the notices and error pages included, and on the main
public pages in both languages; any violation fails the journey. It found
two problems on every storefront page, both fixed: the header's MarkX link
had a label different from its own words (`label-content-name-mismatch`;
the label is removed and the drawn X gets screen-reader text, so it still
reads "MarkX"), and the search field pointed to a suggestion list that was
not there (`aria-valid-attr-value`; now only while the list is shown).
**For later:** the 404 page for an address that matches no route has no
`lang` on its `<html>` (axe `html-has-lang`). Next.js serves it without the
app's layout; the fix (`global-not-found.js`) needs an experimental Next.js
setting, so it is not done here. The other journeys do not yet call the
check; adding it to them is a small follow-up.

### Limits (UNKNOWN or not covered)

- When the connection is lost **while moving to another page**, Next.js
  falls back to a full page load and the browser shows its own offline
  page; only a service worker (PWA, not built) could change that.
- The 30- and 120-second limits are PROVISIONAL; how they suit real
  Ethiopian mobile networks is UNKNOWN until measured.
- A change that reached the server but whose answer was lost is reported
  as "no connection". Trying again is safe for checkout (idempotency key);
  for other actions the API answers the second attempt with its usual
  refusal if the first one already took effect (for example "already
  confirmed"), which the notice then shows.

**Files:** `apps/web/src/lib/api/browser.ts`, `browser.test.ts`;
`src/lib/fallback-text.ts`; `src/components/Resilience.tsx`,
`error-pages.test.ts` and the 22 component files above; the seven error pages;
`src/app/[lang]/layout.tsx`; `SiteHeader.tsx`, `Wordmark.tsx`,
`SearchBox.tsx`; `messages/en.json`, `am.json`; `e2e/network-recovery.mjs`,
`e2e/a11y.mjs`; `package.json`, `package-lock.json` (axe-core);
`.github/workflows/journeys.yml` (one step).

## D-101 Sign-in with Telegram for everyone (decision SI-1); SMS switched off; the audit's sign-in findings M2, M3, M4; saved tests for one buyer's simultaneous orders

**Founder's decision SI-1, recorded 21 November 2026:** everyone (buyers,
sellers and staff) signs in with Telegram only. SMS is kept, switched off,
as a later backup. Staff keep their existing second step on top of
Telegram. **Engineering decisions below, 21 November 2026.** Follows the
independent audit (`docs/reports/2026-11-19-independent-audit.md`, section
9 and section 17 item 10), D-089, D-093 and N-1. Product code, two
migrations (`0020`, and `0021` for the recycled-number fix in section
2a), tests, one journey and documents. **Nothing deployed;
no bot, token, SMS provider or account created; nothing sent to or
received from Telegram; no money spent.** Branch
`claude/telegram-signin-audit-fixes-q318w6`, from `main` at `b79caab` with
the complete history.

### 1. How a person signs in with Telegram, and why this way

**The choice: the bot's deep link, then Telegram's own "share my phone
number" button.** On the sign-in page the person taps **Sign in with
Telegram**, then **Open Telegram**. On a phone the link
(`https://t.me/<bot>?start=si-<token>`) opens the Telegram app directly;
the person presses **Start**; the bot answers with one button, **📱 Share my
phone number**; they press it and come back to the page, which signs them
in by itself (it asks the API every 2.5 seconds and at once when the tab
is shown again). Nothing is typed. Code: `markx/accounts/telegram_sign_in.py`
(new), routes `POST /auth/telegram/sign-in` and
`POST /auth/telegram/sign-in/check`, `GET /auth/methods`; the page:
`apps/web/src/components/TelegramSignIn.tsx`.

**Why, for Ethiopian mobile phones:**

- **No typing and no SMS.** The person never types a number or a code,
  which is where most sign-in mistakes happen on a small screen; MarkX pays
  nothing per sign-in (an SMS costs money every time, D-089).
- **The number comes from Telegram, already confirmed.** Telegram verified
  it when the account was made; the bot receives it with the account's own
  id. Deliveries need a working number; this is that number.
- **Light on slow networks.** No third-party script or frame is loaded
  (the page's Content-Security-Policy allows none); the waiting page sends
  a small request every 2.5 seconds.
- **It survives the browser being closed in the background.** Low-memory
  Android phones often reload a tab when the person comes back from another
  app. The browser's half of the sign-in is an HttpOnly cookie, so a
  reloaded page carries on where it was.
- **Considered and not used:** the Telegram Login Widget (a script and
  frame from telegram.org, the bot's domain set with BotFather, and on a
  phone it asks the person to type their number and confirm in Telegram:
  more steps, and it does not give MarkX the number); the Mini App alone
  (works only inside Telegram; its route stays, with M4 fixed); SMS (off,
  by SI-1).
- **UNKNOWN:** how many MarkX customers have Telegram installed; how the
  link behaves in every Ethiopian Android browser and in Telegram Desktop.
  Not measured; nothing here was tried on a real phone or with a real bot.

**What protects it.**

- **Two secrets.** The link's token (256 bits) and a second 256-bit
  secret that only the browser that started holds, in an HttpOnly cookie
  sent only to the two sign-in routes (`markx_tg_sign_in`, path
  `/api/v1/auth/telegram/sign-in`). Only keyed hashes of both are stored
  (`telegram_sign_ins.token_hash`, `.browser_hash`, 32 bytes by
  constraint). A copied link alone signs nobody in, and only the browser
  holding the secret can collect the session, **once** (row lock; four
  simultaneous collections give one session, tested).
- **Telegram says who.** The webhook (D-093: secret header, update ids
  once, private chats with people only) accepts `/start si-<token>` from
  one Telegram account; a second account opening the same link is told it
  is not valid. A shared contact is accepted only when its `user_id` is the
  sender's own id and it is not forwarded; otherwise the bot asks again.
- **Short and single.** Each link works once and for
  `auth.telegram_sign_in_minutes` (10, PROVISIONAL P-101-1), start to
  finish; a new start in the same browser, or a new link opened by the same
  Telegram account, ends the earlier one. 60 starts an hour per address
  (P-101-2) and 20 bot attempts an hour per Telegram account.
- **The residual risk, said plainly: a forwarded link.** Someone who sends
  their own sign-in link to a victim ("open this") and gets the victim to
  press Start *and* share their number would sign the sender's browser in
  to the victim's account. The bot's message therefore says, in Amharic and
  English, to continue only if they started signing in themselves; the
  person is told in the app of every new sign-in (`auth.new_sign_in`, as
  with SMS codes); the link lives ten minutes. A matching code shown on both
  screens would reduce this further at the cost of one more step: **F-25**.
  **Decided by the founder and built on 23 December 2026: D-130.**
- **UNKNOWN, to re-read when the bot is connected:** the exact shape of
  Telegram's `contact` message and of `reply_markup` in a webhook reply
  were written from what is known of the Bot API; this session did not
  reach Telegram's documentation. The runbook says to check before
  activation.

**Switched on with the bot.** Signing in with Telegram uses the same bot,
webhook and secret as connecting Telegram (D-093) and is on exactly when
`MARKX_TELEGRAM_LINKING_ENABLED` and its two values are set (still OFF by
default everywhere). With SMS off and the bot off, nobody can sign in, and
the page says so ("Signing in is not available right now") instead of
offering a button that fails.

**Staff.** Staff sign in with Telegram like everyone (a customer session,
with no staff powers), then the staff page asks for their **existing
second step**, the password and the authenticator code
(`POST /auth/staff/step-up`, `StaffStepForm.tsx`); no phone number is
typed: it comes from the signed-in account. The Telegram session is
replaced by a short staff session (unchanged lifetimes). Replayed codes are
refused as before; five failures lock the staff account (only the person
holding that Telegram account can get this far, so this lock cannot be
used by an outsider). The old way (phone, password and code without
Telegram) is **refused while SMS is switched off** (403
`staff_telegram_required`, the same for every number; PROVISIONAL
P-101-8), so a Telegram-only server has no way around Telegram; it stays
for when SMS is switched back on, and on a laptop.

### 2. The confirmed phone number, and changing Telegram account or number

An account is made only once Telegram has confirmed the number, so every
account signed in this way has a confirmed number. It must be an Ethiopian
mobile number (`+2519…` or `+2517…`, `core/phone.py`); anything else is
refused with "MarkX needs an Ethiopian mobile number". One number is one
account; one Telegram account is one account (both unique in the
database). **PROVISIONAL P-101-6, the rules when something changes** (T is
the Telegram account, P the number Telegram confirmed):

| Situation | What happens | Why |
| --- | --- | --- |
| An account has both T and P | That account signs in | The normal case |
| Neither exists | A new account with P and T | A new person |
| An account has P and has **never had any** Telegram account (made by SMS before SI-1, by an invitation, or by staff for a new staff member) | T is connected to it; it signs in with its history, and belongs to T from then on | Telegram has just confirmed P belongs to this person, as an SMS code did. (**Changed by D-121:** a phone number never connects Telegram to an existing account; the person gets in with an invitation link, or signs in with email and password first and then connects Telegram.) |
| An account has P and a **different** Telegram account, **connected or disconnected** | **Refused**; the page says to sign in with that Telegram account or contact support | Ethiopian numbers are recycled: a new owner of an old number must not take over the old owner's account, orders or shop. Support decides (F-24). See section 2a |
| The account T belongs to was disconnected from Telegram | It signs in, and Telegram is connected again | Only T can; disconnecting stops messages, nothing more |
| The account with T has another number, and P belongs to nobody | The account's number becomes P; recorded in the audit log (masked numbers) and told to the person in the app (`auth.phone_changed`) | The same person changed number; deliveries need the current one, and Telegram confirmed it |
| The account with T has another number and P belongs to a second account | **Refused** | One number, one account; support decides |
| The account is blocked or deleted | Refused | As before |

Locks: the users' rows (ascending id), then the Telegram account's advisory
lock (D-093's order), then one per number; the unique constraints inside
savepoints are the backstop. Two Telegram accounts sharing new numbers at
the same moment make two accounts (tested).

### 2a. A recycled number never takes over an account (rule P-101-6, fixed after the independent review of pull request #9)

**The defect.** An independent review of pull request #9 found that
"Disconnect Telegram" made MarkX forget which Telegram account an account
had. Person A signs in with Telegram, then disconnects; later the phone
company gives A's old number to a stranger, who signs in with Telegram and
the row "an account has P and no Telegram" put the stranger into A's
account, with A's orders, addresses and shop.

**The rule now applied (the founder's rule P-101-6: a recycled number must
never take over someone else's account), recorded 21 November 2026:**

- Once an account has had a Telegram account, MarkX **always remembers
  which one**, even after "Disconnect Telegram". Disconnecting only stops
  messages.
- **Only that same Telegram account may sign in to it again.** Any other
  Telegram account bringing the same number is refused
  (`phone_on_other_telegram`) and told to contact support (F-24, later).
- An account that has **never** had any Telegram account (made by an
  invitation, by staff, or by SMS before SI-1) may still be claimed by the
  first Telegram sign-in with its number, as before. (**Changed by D-121:**
  no longer; a phone number never connects Telegram to an existing account.)

**How.** A new column `users.bound_telegram_id` (migration `0021`), the
Telegram account the account belongs to. It is set the first time **any**
Telegram account is attached, by any of the three ways (signing in with
Telegram, the bot's connection link, the Mini App), and is never cleared:
"Disconnect Telegram" clears only `telegram_id`, which carries messages.
The database backs it three times: it is unique (one Telegram account
belongs to at most one MarkX account), `telegram_id` when set must equal
it (a CHECK), and a trigger refuses to change or clear it once set, for
every role. Existing connected accounts were bound to their Telegram
account by the migration. **UNKNOWN for real data, and irrelevant today:**
an account that disconnected before `0021` has no record of its Telegram
account (the id was cleared and was never written to the audit log), so it
would stay unbound; nothing is deployed, so no real account is in that
state.

**Every other way a different Telegram account could reach an existing
account, searched in the sign-in and account code, and closed the same
way:**

1. **Connected by the bot's link or the Mini App, then disconnected** (not
   signed in with Telegram at all). Same takeover; closed because those
   ways bind too.
2. **"Connect Telegram" with a different Telegram account after a
   disconnect** (bot link or Mini App). It would have bound the account to
   a second Telegram account, which could then sign in. Now refused (the
   link ends `failed`/`already_connected`; the Mini App answers 409
   `telegram_already_linked`, the same words as every refusal). Only the
   account's own Telegram account can be connected again.
3. **A remembered Telegram account connected to, or signing in to, a
   second MarkX account** after disconnecting from the first. Refused
   (`telegram_in_use`; signing in with the second account's number is
   `phone_in_use`).
4. **Found on the way, not a takeover but a split:** a person who
   disconnected and then changed number signed in with their own Telegram
   account and got a new, empty account. Now the lookup by Telegram uses the
   remembered account, so they reach their own account and the number
   follows (as section 2 says for connected accounts); their old number is
   free for its next owner, who gets a new account of their own.

Checked and not a way in: Mini App sign-in (`POST /auth/telegram`) finds
only a *connected* Telegram account, so after a disconnect it answers
`telegram_not_linked` for everyone; collecting a sign-in (`check`) uses
the account chosen when Telegram confirmed it; staff and team-member
creation make accounts with no Telegram account. **Outside this rule, said
plainly:** signing in by SMS code (switched off by SI-1) proves only the
number, so a stranger with a recycled number could sign in by SMS if SMS is
switched back on. That is the SMS backup's own question, not changed here;
it should be decided with F-24 before SMS returns.

**A refused sign-in does not reconnect anything.** When the account's own
Telegram account signs in with a new number that belongs to someone else,
the sign-in is refused and Telegram stays disconnected (tested).

**Website words changed** (English and Amharic, native review still
pending): the connection page no longer says "disconnect it first to
connect another" or "disconnect it there first", which would no longer
work; it says a MarkX account can only be connected to the Telegram
account it first used and to contact MarkX support to change it.

**Tests:** `tests/api/test_telegram_recycled_number.py`, 13 tests. The
first, `test_a_recycled_number_cannot_take_over_an_account_after_disconnect`,
plays exactly the review's steps (A has a shop and an address, signs in
with Telegram, disconnects; a stranger brings the number with another
Telegram account): **on the branch before the fix (`b89aeff`) it fails
because the bot answers the stranger "✅ You are signed in"**; after the
fix the stranger is refused with `phone_on_other_telegram`, gets no
session and no account, and A still signs in. On `b89aeff` 12 of the 13
fail (the takeover, the bot-link and Mini App ways, the second Telegram
account connected, the remembered account reaching a second account, the
split account, and the database guards); one guard passes on both (no
answer names the Telegram account). Web: one test that the refusal's words
say to contact support, in both languages. **No existing check or test was
weakened, removed or changed.**

### 3. SMS switched off

`MARKX_SMS_PROVIDER` takes a third value, **`off`**: no login code and no
notification SMS is sent, and no provider is needed. **A real server may
start with SMS off; it still refuses the fake sender** (unchanged check,
unchanged tests) and still needs every provider setting when SMS is `http`.
Switching SMS off relaxes nothing else (tested: the fake bot check, the
fake push sender and insecure cookies are still refused). With SMS off,
`POST /auth/otp/request` and `/auth/otp/verify` answer 403 `sms_sign_in_off`
before anything is counted or sent; notification SMS are recorded
`skipped`/`sms_disabled`; `get_sms_sender()` refuses as a last barrier.
The SMS code is all kept: switching it back on is choosing a provider
(F-11) and setting `http`. `infra/production/env/api.env.example` now says
`off`. On a laptop and in the tests the default stays `fake`, so every
existing journey and test runs unchanged; the new journey runs the API with
`off`.

### 4. M4: Telegram start-up data accepted once, for minutes

Mini App start-up data was accepted for an hour and any number of times.
Now: **five minutes** (`auth.telegram_init_data_max_age_seconds`, 300,
PROVISIONAL P-101-3, at most the old hour), and a sign-in with it **marks it
used**: a keyed hash of Telegram's signature goes into
`telegram_init_data_uses` (committed at once in its own transaction), and
the same data again is 403 `telegram_data_used`, however its fields are
ordered. It is used up only by a sign-in that succeeds, so a person whose
Telegram is not linked yet can link it and then sign in with the same
start-up. Linking keeps the shorter window but not single use (it needs a
MarkX session already, and linking the same Telegram account again
changes nothing; two existing tests rely on that and are unchanged).
Rows are deleted after two days by `retention.prune`.

### 5. M3: no staff lock-out by an outsider, no telling which numbers are staff

Before, five wrong passwords for a staff member's number locked the
account for 15 minutes for everyone, repeatable for ever, and a locked
account answered 429 `staff_locked` where any other number answered 401:
an outsider could lock staff out and find staff numbers. Now, on the
phone-and-password way: failures lock that staff account **only for the
network address they came from** (`auth.staff_failures_before_lock` 5,
`auth.staff_lock_minutes` 15, PROVISIONAL P-101-4), counted in the
rate-limit table; **a lock answers exactly like a wrong password** (401
`staff_credentials_invalid`, no details, no `Retry-After`, the same
password-hashing work); an unknown number, a wrong password and a lock
cannot be told apart. Because one guesser can now spread over many
addresses, **10 failures on one staff account within an hour, from any
addresses, alert the founder** (`staff.sign_in_failures`, a warning, staff
id only; `auth.staff_failure_alert_per_hour`, PROVISIONAL P-101-5). The
existing per-address limit (30 attempts in 15 minutes) is unchanged. With
SMS off this way is closed anyway (P-101-8), and the Telegram way cannot
be reached by an outsider at all.

**Two existing assertions changed, and why it is not weaker.**
`tests/api/test_auth_staff.py::test_five_failures_lock_the_staff_account`
and `tests/api/test_phone_digit_limits.py::test_five_failed_staff_sign_ins_in_mixed_digit_styles_lock_the_account`
expected the lock to answer 429 `staff_locked`. That answer *is* finding
M3 (it tells a stranger the number is staff). They now expect 401
`staff_credentials_invalid`; the lock itself is checked as before (the
right password and code are still refused while it holds), and the first
test's line that ends the lock also clears the per-address counters, where
the lock now lives. Nothing else in either test changed.

### 6. M2: no one person, number or address can spend the SMS budget

For when SMS is switched on again. Before, one daily budget (500) was the
only daily limit, so anyone with enough numbers and addresses could spend
it and stop everyone's codes. Now each code also counts against three
**daily shares of the budget**: per phone number 2% (10 codes a day; one
number is one account, which is the only "person" MarkX knows before
sign-in), per network address 5% (25) and per network 10% (50: the same
first three parts of an IPv4 address, or the same /64 of IPv6, so hopping
addresses inside one connection does not help) (PROVISIONAL P-101-7). A
share is never smaller than one hour's allowance under the hourly limit,
so a small budget cannot lock an honest person out of a retry. A refused
share answers 429 `sms_share_spent` and does not touch the budget. **The
shared budget stays the final limit** (503 `sms_budget_spent`), and the
worker's existing `sms.budget` check warns at 80% and is critical at 100%
(tested). **Why per network is generous:** many Ethiopian mobile customers
reach the internet through one shared address (carrier-grade NAT; how many
per address is UNKNOWN), so a strict per-address share would refuse honest
people who happen to share one.

### 7. Saved tests from the pull request #7 review

`tests/db/test_buyer_limit_contention.py` (23 tests): two checkouts of one
buyer at the same moment, through the API, make one order; two orders of
one buyer at the same moment, from two browsers changing the same cart,
never pass the per-offer limit, the per-shop limit or the open-order
limit together (each run five times); an expired order counts for neither
unit limit, takes no open-order place and never starts the cancellation
cool-down. **They pass on `main`:** the protection already existed (D-099);
the tests save the proof. Checked by breaking the code on purpose: without
the unit-limit check the per-shop race fails every round and the per-offer
race fails in some rounds; counting expired orders makes all three expiry
tests fail. **Found on the way:** removing only the buyer's cart lock does
not make them fail, because the shop and offer locks taken next serialise
the same orders (`AGENTS.md` lock order); the cart lock is the first of two
barriers, not the only one.

### PROVISIONAL values (THE FOUNDER MUST CONFIRM OR CHANGE THEM BEFORE MARKX GOES LIVE)

The limits are settings in `markx/core/settings_store.py` (the one place),
each marked `PROVISIONAL (P-101-n)` there and on the admin settings screen
(in Amharic too), checked by
`tests/api/test_sign_in_abuse.py::test_the_new_limits_are_provisional_settings`;
staff can change them, audit-logged. The two rules are marked in the code
where they live (checked by `test_the_rules_are_marked_provisional_where_they_live`).

| | Setting or rule | Value | Why this value |
| --- | --- | --- | --- |
| P-101-1 | `auth.telegram_sign_in_minutes` | 10 minutes | Long enough to open Telegram, press Start and share the number on a slow phone and network; short enough that a forgotten or forwarded link soon stops working. The same as a connection link (D-093) |
| P-101-2 | `auth.telegram_sign_ins_per_ip_per_hour` | 60 | A Telegram sign-in costs nothing to send, and many customers share one mobile address; the limit only protects the database |
| P-101-3 | `auth.telegram_init_data_max_age_seconds` | 300 seconds | A Mini App sends its start-up data as it opens; five minutes allows a slow network and a phone clock a little wrong, instead of the hour before (M4) |
| P-101-4 | `auth.staff_failures_before_lock`, `auth.staff_lock_minutes`; the lock per address | 5 failures, 15 minutes, per address | The values staff had before; only who is locked changes (the address that failed, not the account) |
| P-101-5 | `auth.staff_failure_alert_per_hour` | 10 in an hour | Twice what locks one address: a person mistyping does not reach it; a guess spread over addresses does |
| P-101-6 | (a rule) changing Telegram account or number | The table in section 2, and section 2a: an account that ever had a Telegram account belongs to it for good, even after "Disconnect Telegram" | Telegram's confirmation is trusted for a new number on the same Telegram account; never for moving a number or an account to another Telegram account, because numbers are recycled |
| P-101-7 | `auth.sms_daily_share_per_phone_percent`, `..._per_ip_percent`, `..._per_network_percent` | 2%, 5%, 10% of the daily budget, never under one hour's allowance | 10 codes a day is far more than one honest person needs; an address and a network get more because customers share them (CGNAT); 20 networks would be needed to spend the whole budget |
| P-101-8 | (a rule) staff without Telegram | Refused while SMS is off; allowed (with M3's fixes) when SMS is on again | SI-1 means no way around Telegram; when SMS is back as the backup, staff need a backup too |

**How an honest person is affected.** A buyer or seller taps one button,
presses Start and Share in Telegram, and is signed in; they type nothing.
Someone without Telegram cannot sign in while SMS is off (the page tells
them to install Telegram). A person who changed their number signs in as
before and their MarkX number follows; a person who got a new Telegram
account for an old number is asked to contact support. Staff do one extra
step they already knew. Nobody honest meets the M2 or M3 limits.

### Tests

Each new test fails on `main` at `b79caab` and passes here, except the
guards, which pass on both (they check that nothing that should stay the
same changed):

- Items 1 and 2: `tests/api/test_telegram_sign_in.py`, 32 tests (all fail
  on `main`: the feature does not exist). Uses `tests/telegram_play.py`,
  which plays Telegram through the webhook with the test-only secret.
- Items 3 to 6: `tests/api/test_sign_in_abuse.py`, 37 tests: 28 fail or
  error on `main`, 9 guards pass on both (the fake sender still refused;
  switching SMS on still needs every setting; the budget still the final
  limit and its alert; shares scale; failures still audited; linking again
  harmless).
- Item 7: `tests/db/test_buyer_limit_contention.py`, 23 tests: pass on both
  (see section 7 for how they were shown to catch a breach).
- Web: `src/lib/telegram-sign-in.test.ts`, 3 tests.
- Browser journey: `apps/web/e2e/telegram-sign-in.mjs`, in the journeys
  workflow with the API recreated with SMS `off` and test-only bot values:
  a new person at 360 px signs in with Telegram (played through the
  webhook) and places an order; a foreign number is refused in English and
  Amharic; the staff page asks for Telegram first; axe on each page.
- Changed: the two assertions in section 5. No other existing check or
  test was weakened, removed or changed.

**Not done:** no bot, no real message, no real phone; the matching-code
step (F-25); a staff tool to move a number between Telegram accounts
(F-24); sign-in from inside the Mini App with the contact step; a native
speaker's review of the new Amharic (website and bot).

## D-102 Telegram finished for orders: alerts with buttons, the seller bot's inbox and commands, buyer updates, the weekly message

**Date:** 21 November 2026. **Branch:** `claude/markx-telegram-pr9-completion-nneqom`,
from `main` at `fe4546f` (pull request #9 merged after an independent
review). **Blueprint:** S-07, S-24, S-26, C-10, D.16, S-08. **Nothing
deployed; no bot, token or account; nothing sent to or received from
Telegram; no SMS; no money.** Everything is behind the switches that already
exist: the webhook exists only with Telegram linking on (D-093), and
messages leave only with a push provider configured (D-092). No migration.

### What a seller and a buyer now get in Telegram

1. **New-order alert with buttons (D.16, S-07).** "MarkX: new order
   MX-…. Tap Accept or Decline below before the deadline." with ✅ Accept,
   ✖ Decline, 📥 Orders waiting and "Open in MarkX". **The reminder before
   the order expires** (the existing job, `orders.response_reminder_minutes`,
   10 minutes, D-092) now says so with the same buttons. Sent once (its
   database row) and in the person's language.
2. **The order inbox in the bot (S-07).** `/orders` (or the 📥 button)
   lists up to 10 orders with a next step, the soonest deadline first:
   waiting for an answer (with minutes left), accepted (to pack), paid (to
   pack), packed (to send), delivery failed (to send again). Each opens a
   card with the buttons its state allows: Accept / Decline (then one of
   three reasons), 📦 Packed and ready, 🛵 On its way. A pressed button turns
   the message into the result ("✅ You accepted order MX-…") and the next
   step. A collection order and an order on its way say: enter the buyer's
   handover code **in MarkX, never here** (D-044).
3. **Commands (S-24, S-08).** `/help`, `/orders`, `/offers` (the store's
   listings: a six-character reference, product, price, available stock,
   "price to confirm" or "paused"), `/price REF AMOUNT` (birr, up to two
   decimals), `/stock REF COUNT`, `/checkin` (every live listing is still
   right today). `/start` alone shows the commands to a connected person.
4. **Order updates to buyers (C-10).** Every update the buyer already got
   in the app now has its own words in Telegram, in English and Amharic
   (before, eight of them said only "You have a new message from MarkX"):
   placed, accepted, declined, not answered, another shop has it, packed, ready to collect, on
   its way, delivery failed, returned, delivered, payment recorded, new
   handover code, completed, problem received, shop answered, decision,
   refunded, cancelled. Each has a button: the "order placed" message
   opens the **secure tracking link** made for it (no sign-in, never the
   handover code, D.14); later ones open the order page, which asks the
   buyer to sign in.
5. **The weekly message (S-26).** "MarkX weekly report, week from
   2026-11-16: 4 orders received, 3 accepted, 2 completed. 1 of your prices
   need checking: send /checkin if they are all still right." with a ✔ All
   still right button. Before, Telegram said only "You have a new message".

### The rules, and how each is kept

- **The same permissions as the website, checked again on the server at
  every press.** The website's seller check is now one function,
  `accounts.deps.seller_membership` (an active member of a store that is
  not closed, whose role holds the capability, blueprint C.3); every
  `/seller/{seller_id}/...` route and every bot action call it. Then the
  bot calls the very service function the website's button calls
  (`orders.seller_respond`, `mark_ready`, `seller_dispatch`,
  `offers.update_offer`, `set_stock`, `confirm_offers`), which locks the
  row and checks the order's state, deadline and the store's status. So:
  only `owner`, `manager` and `orders` answer and move orders; only
  `owner`, `manager` and `catalogue` change prices, stock and the
  check-in; any member lists offers. Another store's order answers "That
  order was not found." exactly like a missing one. Nothing in a button or
  a command is trusted: a button carries an action and an order id only.
- **Who is pressing.** The webhook secret proves the call is Telegram's
  (D-093); Telegram proves the sender. The sender must be the Telegram
  account **connected now** to an **active** account (`users.telegram_id`).
  A disconnected one (remembered in `bound_telegram_id`, D-101 section 2a)
  or a blocked account is told how to connect and can do nothing. Groups,
  channels, bots and someone else's chat are ignored. A stranger's unknown
  command stays ignored (D-093).
- **Never twice, never lost after a restart.** Each Telegram update's id is
  stored in the same transaction as what it changed (`telegram_updates`,
  D-093). A press Telegram delivers again (after a restart, a timeout or an
  answer lost on the way back) changes nothing a second time, and is
  answered with the *current* state of what was pressed, so the seller
  still sees the outcome. Messages MarkX starts itself are written to the
  outbox with the change that caused them, so a restart never loses one,
  and a delivery recorded as `accepted` is never sent again (D-092). **The
  one case left, said plainly:** if the worker dies in the instant between
  Telegram accepting a message and MarkX recording it, MarkX cannot know
  and sends it again, marked as a possible duplicate (at-least-once,
  D-034, unchanged): Telegram offers no way to refuse a repeat, and an
  order alert seen twice is safer than one never seen.
- **Every new text in English and Amharic**, the person's language
  (Amharic unless they chose English). A test checks every key and that
  both languages fill the same fields. Native review of the Amharic:
  **UNKNOWN** (not done).
- **Nothing personal leaves the server.** Notification texts still carry
  only the order code (D-092); the weekly one adds only its week and whole
  counts, each checked (`texts.render_telegram`). The bot's own answers name
  only the order code, its state, its number of items and minutes left,
  and, for listings, the store's own public listing. Never a buyer's name,
  phone number or address, never the handover code, never what a buyer
  ordered (F-26).
- **The weekly message is re-checked when it is sent:** only to an active
  member who may still see the store's performance, of a store that is not
  closed (before, someone who had left the store still received it).

### PROVISIONAL values and rules

| # | What | Value | Why |
| --- | --- | --- | --- |
| P-102-1 | Bot presses and commands per Telegram account | 120 an hour, then silence for the hour | A busy shop answers a few dozen orders a day; the limit only stops a runaway script |
| P-102-2 | Decline reasons in the bot | Three: "Out of stock", "The price has changed", "Cannot deliver to this area in time", stored in the seller's language | The website takes free text (at least 3 characters); in Telegram a button is quicker and always passes that rule |
| P-102-3 | Orders in one inbox message | 10, the soonest deadline first, then "…and N more: open MarkX" | Fits a phone screen and Telegram's message limit |
| P-102-4 | Listings shown by `/offers` | 20 | The same reason |
| P-102-5 | Buyer's buttons | The "order placed" message opens the secure tracking link; the others the signed-in order page | The tracking link was made for exactly that message (D.14); a newer one is not issued per message |
| P-102-6 | What the bot shows about an order | Code, state, items, minutes left; not the products, prices or buyer (**replaced by D-104:** the product names are shown, F-26) | The D-092 rule for anything that leaves the server; see F-26 |
| P-102-7 | Weekly message in Telegram | Counts only: received, accepted, completed, prices to confirm; no money | Earnings are the store's own, but money figures stay inside MarkX until the founder says otherwise |
| P-102-8 | Handover in the bot | Not offered: the code is entered on the website only; "On its way" from the bot records no rider name or number (the website can add them) | The handover code is never stored, logged or shown outside MarkX (D-044); Telegram keeps every message |
| P-102-9 | A listing's reference | The last six characters of its id, for example `4F2A9C` | Random in a UUIDv7, so short and almost never alike; if two of one person's listings ever match, the bot says it found none and the website still works |

Each is marked in the code where it lives. **The engineer's guesses; the
founder must confirm or change them before MarkX goes live.**

### What changed in the code

- `markx/telegram_bot/` (new): `service.py` (the inbox, the buttons, the
  commands), `keyboards.py` (buttons), `texts.py` (the bot's words).
- `markx/accounts/deps.py`: `seller_membership`, the one seller check, now
  shared; `load_seller_context` calls it (no change for the website).
- `markx/accounts/telegram_link.py`: button presses and bot commands go to
  the bot; a repeated update is answered with the current state.
- `markx/notifications/push.py`: `send(..., reply_markup=None)`; the fake
  also records the buttons and the words a real bot would send.
- `markx/notifications/texts.py`: `TELEGRAM_TEXTS` and `render_telegram`
  (Telegram only: SMS still uses `ORDER_TEXTS` alone, so no new paid SMS).
- `markx/notifications/delivery.py`: the buttons; the weekly message's
  recipient check.
- `markx/performance/service.py`: the weekly notification also carries
  `orders_confirmed` and `prices_to_confirm`.
- The webhook's description (both copies of `openapi.json`).
- `docs/runbooks/telegram-linking.md`: `allowed_updates` must include
  `callback_query` (with `message` alone every button would do nothing);
  a new step 9 for the bot.

### Tests

`tests/api/test_telegram_bot.py`, 24 tests. On `main` at `fe4546f`, with
only this file added, it cannot load (the bot does not exist); with the new
imports replaced by stand-ins, **all 24 fail** for the missing behaviour:
the webhook answers nothing to a press or a command (`{"ok": true}`),
alerts carry no buttons, buyer updates never move on because the seller
cannot press, Telegram's words do not exist, and the weekly message reaches
someone who left the store. They cover: the alert and its buttons; the
reminder, once, after repeated runs; accept, ready, on its way; decline
with a reason, the stock back; **refusals in the bot: the `catalogue` and
`finance` roles, another store, a member removed after the alert, a
disconnected and a blocked Telegram account, a closed store, too late,
already answered, a forbidden move, a collection order**; a press and a
price change delivered twice (once); the commands and the website's limits
(no zero price, no stock below what open orders hold); the `orders` role
may not change prices; a stranger and malformed updates; the buyer's
updates in Amharic with their buttons (the tracking link opens); the weekly
message's words, once, and not to someone who left; every text in both
languages; only codes, dates and whole numbers in a Telegram text; every
button within Telegram's 64 bytes; and every order message the order code
sends (27, read from the code itself) has its own Telegram words.

No existing test or check was weakened, removed or changed.

**Not done or not verified:** a real bot and a real phone (UNKNOWN: the Bot
API shapes in the runbook, step 9, and how Telegram shows a pressed button
without `answerCallbackQuery`); a native speaker's review of the Amharic;
the website does not show anything new (none was needed); the bot cannot
answer a reported problem or record a direct payment (the website does);
staff alerts in Telegram are not part of this.

## D-103 Server readiness: certificate install, renewal and expiry alert; rollback by prefix with the backup service; no half-working site after a failed deployment; images by digest, CPU and process limits, fixed user ids

**21 November 2026.** From `main` at `9b3658f` (pull request #10 merged
after an independent review). Answers the infrastructure defects of the
independent audit of 19 November 2026 (`docs/reports/2026-11-19-independent-audit.md`,
section 13). **No server exists; nothing was deployed, no domain,
certificate authority, account or paid resource was used.** Every fix is
proven in the production rehearsal on GitHub's machines
(`infra/production/rehearsal/rehearse.sh`) and, for the alert, by tests.

### 1. The certificate can no longer expire silently

The audit: "Certificate renewal missing: certificates will silently
expire." The runbook named a deploy hook that did not exist.

- **The install step** (`deploy.sh certificate install DIR`): checks the
  new pair first (it parses, the key is the certificate's own, it names
  `MARKX_SITE_HOSTNAME`, at least one more day of validity) and refuses it
  otherwise; writes both files with the owners `deploy.sh check` requires
  (root 644; uid 101, 400), renames them over the old ones, then the proxy
  tests its configuration and reloads **without a restart**; if it refuses,
  the previous pair is put back. `certificate temporary` makes a 7-day
  self-signed one for the very first start.
- **Automatic renewal**: `MARKX_TLS_RENEWAL=certbot` makes `certificate
  issue` get a Let's Encrypt certificate (HTTP challenge, the path the proxy
  already serves) with `deploy.sh certificate install-renewed` as certbot's
  deploy hook, and `certificate renew` run `certbot renew`.
  `certificate install-timer` installs a systemd timer
  (`infra/production/systemd/`) that runs `renew` twice a day at a random
  minute, catching up after a boot. **Off by default** (`MARKX_TLS_RENEWAL=none`):
  there is no domain (F-17). With renewal off the timer still runs the check.
- **The alert before expiry, independent of renewal**: the worker's watch
  has a new check, `tls_certificate` (`markx/ops/checks.py`). The production
  Compose file mounts the proxy's certificate folder read-only into the
  worker (`MARKX_TLS_CERTIFICATE_FILE`); the check reads the first
  certificate of `fullchain.pem` and raises `tls.certificate_expiring`
  21 days before expiry (warning), critical in the last 7 days and once
  expired, and `tls.certificate_unreadable` when it cannot be read. It goes
  through the existing alert channel (the founder's Telegram group once it
  exists, the log until then), once, again on escalation, and resolves when
  a renewed certificate is in place. The folder is mounted, not the file,
  so a renamed-in renewal is seen; the private key in it (uid 101, mode 400)
  is unreadable to the worker (uid 999, no capabilities), which the
  rehearsal checks. `deploy.sh certificate check` (exit 1 inside the
  warning time) and `deploy.sh check` (refuses an expired certificate, a
  foreign key or another hostname; warns inside the warning time) say the
  same on the server.

### 2. Rollback uses the image prefix and rolls back the backup service

The audit: rollback hard-coded `markx/`, ignoring `MARKX_IMAGE_PREFIX`, and
left the backup service on the newer release. `deploy.sh` now reads
`MARKX_IMAGE_PREFIX` (an exported value wins, as it does for Compose),
checks that **all three** images of the release (`api`, `web`, `backup`)
exist, starts the API, worker, web app and proxy (waited for) and then the
backup service (not waited for: it reports healthy only once a set newer
than 26 hours exists, which is not the rollback's to decide), and verifies.
The whole rehearsal now runs with `MARKX_IMAGE_PREFIX=markx-rehearsal`.

### 3. A failed check after the migration never leaves a half-working site

The audit: "A failed post-migration verify leaves the system half-up"
(before this, `up` replaced the worker with the new release even when its
API never became ready). Now, after the migration, any failure of the new
release's preflight, its start or the readiness checks goes to recovery:

1. **Back to the last working release** (the last `deploy`, `rollback` or
   `auto-rollback` in `releases.log`; a failed release is never recorded)
   when its images are present **and its own preflight accepts the
   migrated database**. Every service, the backup service included, runs it
   again, verified; `releases.log` says `auto-rollback`; `deploy` exits 1.
2. **Otherwise a safe stop**: the API, the worker and the web app are
   stopped (PostgreSQL and the backup service keep running; the proxy
   answers 502 or 504), `MARKX_CONFIG_DIR/deploy-halted` (mode 600) records the
   failed and the last working release, and the script prints the three
   ways out in order: roll forward; only for a backward-compatible migration
   `MARKX_ALLOW_NEWER_SCHEMA=true` and `rollback`; only with the founder's
   written approval a restore from the backup taken just before. `status`
   and `check` show the stop; a successful `deploy` or `rollback` ends it.

Recovery never sets `MARKX_ALLOW_NEWER_SCHEMA` itself: whether a migration
is backward-compatible is a person's judgement (`docs/runbooks/rollback.md`).
Since the review fix (section 5 below) it also never *reads* it: it checks
the old release with the setting forced off. A failed migration changes
nothing (PostgreSQL runs it in one transaction) and `deploy` now says so.

### 4. Containers

- **Digests**: PostgreSQL 17.12, nginx-unprivileged 1.28.2, and the Python
  3.13.18, PostgreSQL 17.12-bookworm and Node.js 22.23.5 base images are
  pinned to the digest of their multi-platform index, besides their tag,
  in the production and laptop Compose files, both Dockerfiles and CI.
  `infra/check-image-pins.sh` (new CI step) refuses a tag alone.
- **CPU and process limits** next to the memory limits, on every service
  and the migration step (`MARKX_*_CPUS`, `MARKX_*_PIDS`). PROVISIONAL
  (P-103-2): no CPU limit above 1.0, so every service starts on a one-CPU
  server (a limit above the server's CPU count stops a container from
  starting); process limits 64 to 256.
- **User ids set in the Dockerfiles**: the API, worker and backup images
  create `markx` as uid and gid 999 explicitly (`ARG MARKX_UID`, checked at
  build) and run as `999:999`; the web image checks that the base image's
  `node` user is 1000:1000 and runs as `1000:1000`. CI and the rehearsal
  check the ids.

### 5. The founder's rule: go back to an older release only when it truly accepts the database

**Added on 21 November 2026, after an independent review of pull request
#11 at `9d0c888`.** The defect it found: the compatible rollback told the
operator to switch on `MARKX_ALLOW_NEWER_SCHEMA` and to switch it off "with
the next deploy", but nothing made sure of that, and the rehearsal itself
ended with it on. Left on, the next failed deployment's automatic return
asked the old release whether it accepted the database; the setting made
it say yes to any newer database, and `deploy.sh` started old code against
an unchecked change and reported it as "verified". That can lose data.

**The rule (the founder's):** return to an older release only when it truly
accepts the database. `MARKX_ALLOW_NEWER_SCHEMA` exists for one thing only:
an operator, for one compatible rollback, vouching that a newer database's
migrations are backward-compatible with that release. It never decides
anything by itself. So:

1. **The automatic return checks the old release with the setting forced
   off**, whatever `api.env`, a Compose file or anything else says
   (`preflight_strict` in `deploy.sh`: the old release's preflight with
   `docker compose run -e MARKX_ALLOW_NEWER_SCHEMA=false`, which wins over
   every settings file and works with every release, including one built
   before this rule). A database newer than the old release is refused and
   the deployment stops safely. After starting the old release it also
   checks that the running API reports the schema as `current`; anything
   else is stopped as well.
2. **A deployment refuses to start while the setting is on**, before it
   builds, backs up or migrates anything, with the message "MARKX_ALLOW_NEWER_SCHEMA
   is on in …/api.env (left from a compatible rollback). A deployment never
   runs with it on. Remove that line …, then run deploy again. Nothing was
   changed." Any value but an explicit false (`0`, `off`, `f`, `false`,
   `n`, `no`) counts as on. **And the new release refuses it itself**,
   wherever it is set: `deploy.sh` runs every preflight of the new release
   with `--deploying`, which fails while the setting is on
   (`markx/ops/preflight.py`).
3. **Other ways closed the same way** (found while looking for any other
   way an old release could be started against a database it does not
   truly accept):
   - **A rollback by hand with the setting left on.** `deploy.sh rollback
     RELEASE` now also checks the release with the setting forced off. If
     the database is newer than that release, it starts nothing unless the
     operator vouches **twice**: `MARKX_ALLOW_NEWER_SCHEMA=true` in
     `api.env` (which the release needs to stay ready) **and**
     `--accept-newer-schema` on the command line. A setting left on from an
     earlier rollback is no longer enough.
   - **The backup service in a safe stop.** When the deployment failed
     before the new release started, the old release's backup service kept
     running against the migrated database; an older backup may not know a
     new table of file references. The safe stop now restarts the backup
     service as the release that migrated the database.
   - **`deploy.sh backup` after a safe stop** ran the last *working*
     release's backup image, which is the older one. It now uses the
     release that migrated the database (`failed_release` in
     `deploy-halted`) unless `MARKX_RELEASE` names another.
   - `check` and `status` warn while the setting is on; `rollback` reminds
     the operator to remove it.
4. **Not changed, and why** (UNKNOWN whether the founder wants more): during
   every deployment the running release keeps serving while the migration
   runs, until the new release replaces it. That is the normal window of a
   deploy without downtime, it does not *start* an older release, and it
   relies on migrations being written so the running code still works
   (`docs/runbooks/migrations.md`). Closing it would mean stopping the site
   for every deployment: the founder's decision, not this fix's.

The way out of a safe stop for a compatible migration is now: add
`MARKX_ALLOW_NEWER_SCHEMA=true` to `api.env`, run `deploy.sh rollback
<release> --accept-newer-schema`, and **remove the line again before the
next deploy** (which refuses until it is gone).

**Proof.** New `tests/deployment/test_deploy_newer_schema.py` (17 tests)
runs the real `deploy.sh` against a stand-in for `docker`, and
`tests/deployment/test_preflight_and_worker_heartbeat.py` has 3 new tests
of `--deploying`. On `9d0c888` all 20 new tests except 2 fail (the 2 that
pass check that what must still work does: a rollback to a release that
accepts the database, and a backup with no safe stop); with only a line
added to let the old script be loaded by the tests, the reviewer's case
still fails there with "rehearsal… running again, verified", the defect
itself. The rehearsal's new checks (section "the setting left on"): the
setting alone never decides a rollback; `deploy` refuses while it is on and
changes nothing; `check` warns; the new release refuses it when it is set
outside `api.env`; **the reviewer's case** (a database carrying a later
change, the setting on for every container, a failed update of a release
made before this rule): the automatic return checks the old release with
the setting forced off, refuses and stops safely, with the backup service
running as the release that migrated; then a roll forward (schema
`current`); and **the rehearsal ends with the setting off** (not in
`api.env`, not in the running API or worker). No existing test or check was
weakened or removed; the existing compatible-rollback check now also
passes `--accept-newer-schema`.

### PROVISIONAL values (the engineer's guess; the founder confirms or changes them before going live)

- **P-103-1**: the certificate warning starts 21 days before expiry
  (`MARKX_TLS_WARN_DAYS`, 8 to 90), critical in the last 7.
- **P-103-2**: the CPU and process limits above, for a server whose size is
  not chosen yet (blueprint M.3 says 2 GB of memory; the CPU count is
  UNKNOWN).
- **P-103-3**: renewal twice a day at a random minute (03:00 and 15:00
  UTC plus up to an hour).

### Settings left for the founder (switched off or unset)

- `MARKX_TLS_RENEWAL` (`none`) and `MARKX_ACME_EMAIL` (unset): F-17, the
  domain and how its certificate is made.
- `MARKX_TLS_WARN_DAYS`, `MARKX_*_CPUS`, `MARKX_*_PIDS`: defaults above.

### Tests

- `tests/api/test_tls_certificate_watch.py`, 7 tests: nothing checked
  without a file; quiet with time left; a warning with the date; critical
  in the last week and once expired; the first certificate of the chain
  counts; a missing or broken file is critical; through the scheduled
  watch: one alert, sent again only when critical, resolved after renewal.
  All 7 fail on `9b3658f` (the check does not exist; through the scheduled
  watch no alert is raised at all).
- The rehearsal's new checks (each listed in "Tests executed",
  `docs/DEVELOPMENT_STATUS.md`): limits, user ids and digests of every
  container; the worker reads the certificate but not its key; the alert
  opens for the rehearsal's 2-day certificate and resolves after a new one;
  a certificate for another host and one with a foreign key refused, the
  old one still served; install served without a proxy restart, with the
  required modes; renewal off says so, `issue` refuses; renewal on, through
  a stand-in for certbot, installs via the deploy hook; the timer's units
  accepted by `systemd-analyze verify`; rollback of every service by
  prefix, and refused when the backup image is missing; a broken release
  after its migration: back on the last working release, every service,
  never recorded as deployed; a broken release with a newer migration: the
  safe stop, its record, `status`, 502 or 504 from the proxy, the old release still refused, then
  the documented way out (`schema: ahead`).
- No existing test or check was weakened or removed. Two existing
  rehearsal checks now ask more: the rollback check also requires the
  worker's and the backup service's images, under the prefix; `deploy.sh
  check` also checks the certificate itself.

### Not done or not verified

- A real server, domain, certificate authority and certbot (UNKNOWN: Let's
  Encrypt's real challenge from outside; the rehearsal uses a stand-in).
- Where alerts reach a person: the Telegram alert group does not exist yet,
  so an expiry alert reaches the log only (as every other alert today).
- A visitor-facing maintenance page during a safe stop (the proxy answers
  502 or 504), zero-downtime deploys, log shipping: unchanged from the audit.

## D-104 Three small fixes after pull request #11: product names in the seller bot (F-26), the review confirmation that vanished, a connected account always remembers its Telegram account

21 November 2026. Branch `claude/markx-pr11-review-fixes-3uf2ts`, from
`main` at `7093e6c` (pull request #11 merged after an independent review;
see `docs/DEVELOPMENT_STATUS.md`). One migration (0022). Nothing deployed;
no server, domain, account, bot, SMS or paid resource.

### 1. F-26, decided by the founder: the seller bot names the products

The founder chose option (b) without quantities: **product names only, never
any buyer detail**, in English and Amharic, shortened sensibly when long.

- **Where:** every Telegram message about one of the store's orders (the
  new-order alert, the reminder before it expires, and the others: expired,
  cancelled, problem reported, completed, ...), and the bot's `/orders`
  inbox and an order's card. A line of its own under the words:
  "Products: Samsung Galaxy A16" / "ምርቶች፦ ሳምሰንግ ጋላክሲ A16".
- **What:** the names the order line copied when the buyer ordered
  (`order_items.title_en`, `title_am`; never live catalogue text), in the
  reader's language, the other language if that one is empty. No quantity,
  price, variant, buyer name, phone number, address or handover code.
- **Shortened** (`markx/telegram_bot/products.py`, one rule for every
  message): control characters and line breaks become spaces, so a name is
  one line of plain text (Telegram is sent no formatting mode); each name at
  most 40 characters, cut at a word near the end, with "…"; the same product
  twice is named once; at most three names, then "and N more" / "እና ሌሎች N".
- **Only to whom it may go:** the names are read when the message is sent,
  and only for a person `recipient_may_receive` already let through (an
  active member who handles that store's orders, of a store that is not
  closed, about one of that store's orders). They are never stored with the
  notification and never go into an SMS (`render` still takes the order
  code alone). `render_telegram` takes them only on a store's order message
  (an `order.` template with a seller order), only as one plain line of at
  most 200 characters, and fills them in last and alone, so a name that
  looks like `{code}` stays text.
- **Changed from D-102:** P-102-6 ("not the products") is replaced by this.
  The test comment that said "no product" now says "the order code and the
  product names"; its assertions (no buyer name, no price) are unchanged.

### 2. "Your review is saved" vanished: a website bug, not a slow test

The browser journey "Reviews, reports, pictures and problem evidence"
failed now and then (four times so far, by the founder's count), waiting
30 seconds for "Your review is saved". Checked for this record: 18 November
locally (`docs/DEVELOPMENT_STATUS.md`), Browser journeys #44 first attempt
(the pull request #10 review's report) and #46 first attempt (its log: step
4, the order page, right after the order was completed). Which run the
fourth was: UNKNOWN (not checked).

**The cause**, seen in the browser with a probe on the old site: after
"Send review" the form showed the message and asked for a page refresh.
The refreshed order page no longer offers the item just rated, so the
item's form was removed, and the message with it. The message appeared
and was removed about 75 milliseconds later, for good. The journey passed
only when its check happened to fall inside that moment; a real buyer
mostly never saw the confirmation at all. The same happened on "Your
reviews" for an item rated from its list.

**The fix (the website):** a small holder, `ReviewNotices`, around each
list of items to rate (the order page, and the list on "Your reviews").
The form gives it the message; the holder sits outside the items, so the
refresh that removes the rated item leaves it, and the message, in place.
A form without a holder (changing a review, which stays on the page) shows
the message itself, as before. No timeout was lengthened, no retry or skip
added.

**The proof:** the journey now also waits until the rated item has gone
and requires the confirmation to be still there. On the old site that check
failed 3 runs out of 3; on the fixed site the journey, run on its own, passed **20 times out of
20 in a row** (36 to 43 seconds each, each on a fresh demo database
prepared as the journeys workflow does).

### 3. The database refuses a connected account with no remembered Telegram account

Found in the pull request #9 review. Migration 0021's rule, `telegram_id is
null or telegram_id = bound_telegram_id`, let one state through:
`telegram_id` set and `bound_telegram_id` empty, because comparing with an
empty value is "unknown" in SQL, not "false", and a check constraint only
refuses "false". No part of the program creates that state. Migration 0022
states the rule in full: `telegram_id is null or (bound_telegram_id is not
null and telegram_id = bound_telegram_id)`, under the same name. An
existing row in that state (none is expected; nothing is deployed) is bound
to the Telegram account it is connected to first, as migration 0021 did; if
another account is already bound to it, the migration stops with an error
rather than guess.

Two test helpers (`tests/api/test_notification_delivery.py`,
`tests/worker/test_worker.py`) set `telegram_id` alone, which is that very
state; they now also set the remembered account, as every way of
connecting does. No assertion changed.

### PROVISIONAL values

| # | What | Value | Why |
| --- | --- | --- | --- |
| P-104-1 | The longest product name a Telegram message shows | 40 characters, cut at a word, then "…" | About one line of a phone screen |
| P-104-2 | Product names shown for one order | 3, then "and N more" | Most orders have one or two lines; the inbox shows up to 10 orders in one message |

**The engineer's guesses; the founder must confirm or change them before
MarkX goes live.**

### What changed in the code

- `apps/api/markx/telegram_bot/products.py` (new): the names of an order,
  cleaned and shortened.
- `apps/api/markx/telegram_bot/service.py`, `texts.py`: the inbox and the
  order card show the names.
- `apps/api/markx/notifications/delivery.py`, `texts.py`: the store's order
  messages get the names, at sending time, for an allowed recipient only.
- `apps/api/migrations/versions/20261121_1800_telegram_needs_its_bound_account.py`
  (0022) and `markx/accounts/models.py`: the rule in full.
- `apps/web/src/components/ReviewForm.tsx` (`ReviewNotices`), the order
  page and "Your reviews"; `apps/web/e2e/shop-screens.mjs`: the new check.

### Tests

- F-26: seven new tests in `tests/api/test_telegram_bot.py` (section 7b);
  all seven fail on the old code (the alert and the inbox carried no
  names; the rest need the new rule). One of them checks that a full inbox
  (10 orders) with the longest names still fits Telegram's 4096
  characters.
- The review confirmation: the new journey check (above).
- The database rule: three new tests in
  `tests/api/test_telegram_recycled_number.py`; the two that try the
  forbidden state (for the API's role and the migrations' role) fail on the
  old rule ("did not raise").
- Full results: `docs/DEVELOPMENT_STATUS.md`, "Tests executed", 21 November
  2026 (D-104).

## D-105 Backups finished before any real data: alerts that work without the server (BK-4), a safe copy of the server's secrets (BK-5), and the pull request #4 review notes RN-1 to RN-5

21 November 2026. Branch `claude/backup-audit-findings-0icpm4`, from `main`
at `9daaf57` with the complete history. **Built and tested with PostgreSQL
17.12, MinIO, local containers and stand-ins only. Nothing deployed; no
account, monitor, Telegram group, bucket, server or paid resource; nothing
was sent to Telegram or to any monitoring service.** The audit's findings:
`docs/reports/2026-11-19-independent-audit.md` sections 3H, 3F, 5 and 6.
The review notes: the independent review of pull request #4 (its comment of
19 November 2026); RN-1 is its note 1, RN-2 and RN-3 its note 2, RN-4 its
note 3, RN-5 its note 4. **No item labelled "BT" exists in the repository's
documents** (the task named "the BT items"); what that meant is UNKNOWN,
and D-096 with its PROVISIONAL items P-096-1 to P-096-6 was read instead.

Each finding was first checked against the code at `9daaf57`: all seven
were still true (BK-4: alerts only on the server, no channel; BK-5: no
copy of the secrets; RN-1: verify, restore and the drill read the current
version only; RN-2: `rm -rf "$SOCKET_DIR"` and `docker rm -f "$NAME"`
unchecked; RN-3: `chmod 777` on the socket folder; RN-4: a long socket path
raised `psycopg.OperationalError` out of the drill; RN-5: `passed = report
["passed"] is True`).

### 1. BK-4: alerts that still work if the server is lost

- **The outside heartbeat** (`markx/backup/heartbeat.py`): after each
  VERIFIED, complete set the backup service calls
  `MARKX_BACKUP_HEARTBEAT_URL` (a plain GET, no data). An outside monitor
  expects it daily and alerts the founder when it stops: the dead man's
  switch the audit asked for. Treated as a secret (`SecretStr`: never
  logged, printed or recorded; only its host name is shown); https on
  staging and production; a user name or password in it is refused. Two
  tries; a failure is recorded in the run (`heartbeat: failed:http_500`) and
  never fails the set; an incomplete or failed set sends nothing.
  `python -m markx.backup heartbeat [--send]` says whether it is on and can
  call it once. **Off until F-18**: unset, the service says so at start-up.
- **Alerts without the database** (`markx/ops/notify.py`): `test` sends a
  test alert to the staff Telegram group through the bot and exits 0 only
  when the group accepted it; with alerts off it says "NOT DELIVERED TO ANY
  PERSON" and exits 1. `send` sends one operational alert. Both use the
  same sender as the worker's watch (`ops.alerts.get_alert_sender`), not the
  outbox, so they work while the database or the worker is down.
- **The container watch** (`deploy.sh watch`, `infra/production/systemd/
  markx-watch.{service,timer}`, every 5 minutes; `deploy.sh watch
  install-timer`): postgres, api, worker, web, proxy and backup must be
  running and not `unhealthy`. One that is unhealthy, stopped, restarting,
  paused or missing for `MARKX_CONTAINER_ALERT_MINUTES` (compose.env, 5 to
  720) alerts the group ONCE (from a throwaway container of the worker's
  image, so it works with the worker down), and once more when it is fine;
  an undelivered alert is tried again at the next run; a `compose run`
  container is not the service. The unit fails while a container is bad,
  so `systemctl --failed` shows it. It cannot see the whole server or
  Docker gone: that is the heartbeat's job.
- **`deploy.sh alert-test [--send-heartbeat]`**: the test alert and the
  heartbeat's state; fails unless the group accepted the alert.
- **Not done:** the audit's "second channel" (e-mail or SMS) is the outside
  monitor's own alerting, chosen with F-18; MarkX sends no e-mail. No
  real monitor or Telegram group was contacted: whether a message reaches
  a phone is UNKNOWN until F-18.

### 2. BK-5: a safe copy of the server's secrets

- **The secrets copy** (`markx/backup/escrow.py`; `python -m markx.backup
  escrow-secrets`, `open-secrets`; `deploy.sh escrow-secrets`): one file
  holding `api.env` (with `MARKX_SECRET_KEY` and `MARKX_ENCRYPTION_KEY`),
  `postgres.env` (the four database passwords), `migrate.env`,
  `backup.env`, `web.env`, `compose.env`, the backup signing and public
  keys, and the certificate's `privkey.pem` and `fullchain.pem`.
- **Never in plain form:** `deploy.sh` reads the files as root and pipes
  them as a tar stream (never a file) into the backup image, which keeps
  them in memory, encrypts them with MXB2 to the recovery key's PUBLIC half
  (the server can make a copy and never open one), and signs the envelope
  with the backup signing key (Ed25519). Only names and sizes are printed or
  readable; the file is mode 600, owner 999. It refuses without `api.env`
  and its two keys, without `postgres.env` and its four passwords, with an
  example value left in, with a link or anything but a regular file, and
  with a recovery key in any file.
- **Where it is kept:** written to `/var/backups/markx/escrow/` and put in
  the backup bucket under `escrow/` (read back; held by the object lock;
  retention never touches `escrow/`). The founder keeps a copy with the
  recovery key (F-19); the runbook says how from a phone only: the file is
  sent to the founder, who stores it in the same two places as the recovery
  key and never has to open it.
- **Opening it** needs the recovery key, so `open-secrets` refuses staging
  and production (BK-2), like a restore: `--check` lists and verifies,
  `--out DIR` writes a new private folder (700, files 600) for a new
  server. A copy written again in the bucket is read from its original
  version (RN-1).
- **The drill step the audit asked for** (`drill --from-destination
  --secrets FILE | --secrets-from-destination --staff-phone PHONE`, password
  in `MARKX_DRILL_STAFF_PASSWORD`): after the restore passed, (a) the copy
  opens with the recovery key and the server's signature, and holds both
  keys; (b) every staff authenticator secret in the restored copy decrypts
  with the copied `MARKX_ENCRYPTION_KEY`; (c) **a staff member signs in to
  the restored copy**: the real API (`uvicorn markx.main:app`) is started on
  127.0.0.1 against the restored database as `markx_app`, with only the two
  copied keys from the server (secrets in its environment only), and the
  sign-in goes through `POST /api/v1/auth/staff/sign-in` with the password
  and the code the authenticator shows, asked for at that moment (a code
  lasts 30 seconds; a restore longer); (d) injected: another server's
  `MARKX_ENCRYPTION_KEY` must open none of the staff secrets. The drill
  passes only if all four do.
- **An honest limit:** the drill signs in by phone, password and code
  (`/auth/staff/sign-in`). On a real server that route is refused while SMS
  is off (P-101-8) and staff sign in with Telegram, then password and code
  (`/auth/staff/step-up`); both check the password and the code with the
  same function (`_check_staff_credentials`), which is what the copied key
  decides. The drill's API runs with `MARKX_ENV=local` and the fake SMS
  sender so the route is open; it contacts nothing.
- **What it cannot prove:** that the copied `MARKX_SECRET_KEY` is the old
  server's. Nothing stored depends on it alone (the handover codes are
  derived, never stored). A stale copy shows only as different handover
  codes and dead signed links. Hence: a new copy after any rotation
  (`docs/runbooks/secret-rotation.md`).

### 3. RN-1: an overwritten backup file

- **Reading older locked copies** (`markx/backup/copies.py`): verify,
  restore and the drill read the dump, the index and the blob list by the
  SHA-256 the signed manifest records, and each blob by the file's SHA-256
  in the index: the current version first, then each older version, newest
  first. A set's manifest is the OLDEST version that verifies (a set writes
  it once, so a later different one is someone else's), so an overwritten
  manifest neither breaks nor hides a set (`newest_complete_set`,
  `record-drill`). The drill's injection copy is taken from the versions
  the set verified from. Each object read from an older version, and each
  piece of the set with two different versions or hidden by a delete
  marker, is reported: `WARN ... written again after the set was made`,
  `facts.overwritten`, the drill report's `overwritten`.
- **The alert:** the backup service (each set) lists the versions under
  `sets/` and compares each blob it checked with its ledger (another size
  or ETag = someone else wrote it), and records `overwritten` and
  `overwrite_check` in the run; `record-drill` records the drill's list.
  The watch's new `backup_overwrites` check raises `backup.overwritten`
  (critical) while any backup run or drill in the last 30 days found one,
  and `backup.overwrite_check_unavailable` (warning) when the server's key
  cannot list versions. The same bytes stored twice (an upload the client
  retried) are not an overwrite.
- **Keys:** the server's key needs `s3:ListBucketVersions`; the recovery
  machine's read-only key `s3:ListBucketVersions` and `s3:GetObjectVersion`
  (`infra/backup/minio-least-privilege.sh`, runbook step 3). Neither can
  delete. Without them, the report says the older copies could not be
  listed and only current versions are used.
- **Not verified:** whether S3 and R2 report versions and ETags as MinIO
  does (runbook, "To test on the real provider", item 8).

### 4. RN-2 and RN-3: the recovery script

`infra/backup/recovery-host.sh` now:

- deletes a socket folder only when it carries the script's mark
  (`.markx-recovery-socket`), is a real folder (not a link) and belongs to
  the user; `start` refuses a folder that holds anything else; a relative
  path, a path with `.` or `..`, and `/` are refused;
- removes a container only when it carries the label `markx.recovery=1`,
  which `start` sets; another container of the same name is left alone;
- keeps the socket folder **private**: the folder is mode 700, and the
  socket lives in its `run` subfolder, the only part the container sees
  (the image's start-up opens the permissions of the folder it is given:
  measured, `3777`; it cannot reach the folder around it). PostgreSQL runs
  as the invoking user (`--user`, with its data in a folder it makes); as
  root, as the image's own user. Checked by hand: as an ordinary user the
  owner connects and another user cannot.

### 5. RN-4: a socket path too long

A Unix socket path holds at most 107 bytes on Linux. `drill` checks
`PGHOST/.s.PGSQL.<port>` first and reports FAILED with the reason;
`recovery-host.sh start` refuses such a folder; any `psycopg.Error` in the
drill or the restore (a PostgreSQL that does not answer) is now a FAILED
report too, and the drill's cleanup never raises.

### 6. RN-5: record-drill checks the report

`drill.report_problems` (used by `record-drill`) does not believe the
report's `passed`. A report counts as a passed drill only when: its restore
is of the set it names; every restore check is present (14, by name) and
passed; the six faults every drill injects, plus the blob fault when the set
holds files, were all tried and refused, and no unknown one is named; the
secrets step, when it ran, passed with its injected fault; and the restored
set's time, database name, file count and row count are the signed
manifest's. Otherwise it is recorded as a FAILED drill (`drill_report_not
_a_pass` when the report claimed PASSED; exit 1), so the watch alerts.
**Limit:** a report is not signed by the recovery machine (the server holds
nothing to check such a signature against); someone who can run
`record-drill` on the server and knows the set's facts could still write a
consistent false report. Signing drill reports is a later option.

### PROVISIONAL values, for the founder to confirm

- **P-105-1** One heartbeat call per verified set; the runbook recommends
  the monitor expect one a day with about 3 hours' grace (an alert within
  about 27 hours of the last good set). Confirm with F-18.
- **P-105-2** A container alerts after 15 minutes unhealthy, stopped or
  missing (`MARKX_CONTAINER_ALERT_MINUTES`), the watch every 5 minutes.
- **P-105-3** `backup.overwritten` stays open 30 days after the last run
  that saw an overwrite, so a quiet night does not resolve it unseen.
- **P-105-4** What the secrets copy holds (the list in section 2).
- **P-105-5** A copy of the secrets is also kept in the backup bucket,
  locked, besides the founder's; old copies are never deleted by retention
  (a restore of an old set needs the secrets of its time). Confirm with F-19.
- **P-105-6** A drill report counts only with every injected fault tried
  and refused; the secrets step is checked when it ran but not yet required
  (no copy exists before F-19). Once F-19 is done it should be required.

### Changed

`apps/api/markx/backup/` (`copies.py`, `escrow.py`, `heartbeat.py`,
`staff_sign_in.py` new; `__main__.py`, `config.py`, `destination.py`,
`drill.py`, `restore.py`, `runner.py`), `apps/api/markx/ops/` (`notify.py`
new; `checks.py`), `infra/backup/recovery-host.sh`,
`infra/backup/minio-least-privilege.sh`, `infra/production/deploy.sh`,
`infra/production/systemd/markx-watch.{service,timer}` (new),
`infra/production/env/{api,backup,compose}.env.example`,
`infra/production/rehearsal/rehearse.sh`, `.github/workflows/ci.yml`,
`docs/runbooks/backup-and-restore.md`, `docs/runbooks/secret-rotation.md`.
No migration; no API change (the OpenAPI copies are unchanged).

### Tests

New: `tests/unit/test_backup_d105.py` (29), `tests/deployment/
test_d105_scripts.py` (17), `tests/storage/test_backup_rn.py` (5),
`tests/storage/test_backup_d105.py` (4). The RN tests use only names that
exist on `main`: against `main`'s code all 22 of them fail by assertion or
by the old traceback (run in a worktree of `9daaf57` with only the new test
files); the BK-4 and BK-5 files cannot import there (new features). Every
path the recovery-script tests give stays inside the test's own folder, so
running them against the old script harms nothing (see
`docs/DEVELOPMENT_STATUS.md` for why that mattered). No existing test,
check or rehearsal check was removed or loosened. Results: `docs/
DEVELOPMENT_STATUS.md`, "Tests executed", 21 November 2026 (D-105).

## D-106 Five Release 1 features: the Ethiopian calendar and clock (C-05), order again (C-19), the price-history chart (C-21), a shop's own logo (S-03), a shop's own customers (S-11)

22 November 2026. Branch `claude/sharp-albattani-dp65ad`, from `main` at
`6378764` with the complete history (`6378764` is the merge of pull request
#13, reviewed and merged by this session first: section 0). Pull request
**#14** (https://github.com/shumetmamo21-cyber/markx-marketplace/pull/14). **Follows** the
blueprint: D.1 and I.7 (C-05), D.10 and D.27 (C-19), D.7 and I.5 (C-21),
D.4 and I.5 (S-03, S-11). **No migration**: `stores.logo_key` and
`offer_price_history` exist since `0001`. **Nothing deployed; no account,
server, bucket, bot or paid resource.** Business choices are safe defaults
marked PROVISIONAL (below); every new word is in English and Amharic.

### 0. Before this work: pull request #13 reviewed and merged

Pull request #13 (D-105, backups: BK-4, BK-5, RN-1 to RN-5) was reviewed
read-only at its head `ad774aa` (not changed, commented on or pushed to):
the code, the four new test files, the CI and rehearsal changes (additions
only: no existing test or check removed, loosened or changed), and the
full suite locally with PostgreSQL 17.12 and MinIO, `MARKX_TEST_MINIO_REQUIRED=1`
and `MARKX_TEST_BACKUP_REQUIRED=1`: **2126 passed, 0 failed, 0 skipped**
(26 min 11 s). GitHub on `ad774aa`: CI #180 (8 of 8 jobs) and Browser
journeys #56 passed. **Verdict: no problem that must be fixed first.**
Merged with a normal merge pinned to `ad774aa`: `6378764`; its branch kept.
Main's own runs on `6378764`: see "Tests executed" in
`docs/DEVELOPMENT_STATUS.md`.

Two observations, **not blockers** (both need a full break-in on the server,
which the runbook already says makes everything made after it untrusted),
left for a later backup session:

- **R13-1** `open-secrets --out` writes every file name a validly signed
  secrets copy lists, with nothing checking it is one of the expected names
  (`escrow.ITEMS`). A copy signed with the server's signing key that names
  `../outside.txt` writes a file outside the chosen folder on the recovery
  machine (a probe with test-only keys did; `x` mode means it can create
  files, never replace one). Suggested fix: refuse any name outside
  `ITEMS` in `open_escrow` and `write_items`.
- **R13-2** After a suspected break-in at time T the runbook says to trust no
  backup set made after T, but says nothing of secrets copies, and
  `open-secrets --from-destination` takes the newest copy. Suggested fix: the
  same rule for copies in the runbook (choose one made before T with
  `--name`).

### 1. C-05: the Ethiopian calendar and clock, wherever a date or a time is shown

- **The web app**: `src/lib/ethiopian.ts` converts a Gregorian day to the
  Ethiopian calendar by arithmetic (Julian day numbers; the leap year is the
  year before one divisible by four), so the server and the phone always
  agree and no browser's calendar support is relied on. Its month names and
  the four parts of the day are CLDR's Amharic words (the same data Node and
  the browsers carry). `formatDateTime`, which every date and time on the site
  goes through, now writes Amharic as **"13 ኅዳር 2019 (22 ኖቬም 2026) ጥዋት 3:30"**:
  the Ethiopian date, the Gregorian date in brackets (blueprint I.7), then the
  Ethiopian clock, where 9:30 in the morning is 3:30, after its part of the day
  (በሌሊት 6:00 to 11:59 is midnight to 5:59; ጥዋት 12:00 to 5:59 is 6:00 to 11:59;
  ከሰዓት 6:00 to 11:59 is noon to 5:59 pm; በምሽት 12:00 to 5:59 is 6 pm to
  11:59 pm). English is unchanged ("22 Nov 2026, 09:30").
- A new `formatDate` does the same for a calendar day the API sends as
  `YYYY-MM-DD` ("7 ኅዳር 2019 (16 ኖቬም 2026)"), now used where such a day was
  shown as it came: a document's expiry, a shop's yearly re-check (seller
  overview and staff page), a weekly report's first day. A relative time
  ("3 hours ago") and the countdown in minutes have no calendar and stay as
  they were.
- **The API**: the one place it writes a date into words itself, the weekly
  Telegram message (S-26), names its week in Amharic as
  "7 ኅዳር 2019 (2026-11-16)" (`markx/core/ethiopian.py`, the same arithmetic);
  English as before. A week date that does not exist is now refused like any
  other unsafe value (it had only to look like a date).
- **Checked**: every day from 1 January 1900 to 31 December 2100 (73,414
  days) against ICU's Ethiopian calendar in Node, month names included; the
  part-of-day words against ICU's Amharic for every hour.

### 2. C-19: order again in one tap

- `POST /api/v1/me/orders/{order_id}/reorder` (`orders.service.reorder`):
  every item of one of the buyer's own orders goes back in their cart, the
  same shop's same offer, through `set_cart_item`, so every cart rule holds
  (the offer must still be on sale from a trading shop at the publishing
  level; 30 lines; 1 to 20 each). **The cart holds today's price**; the reply
  gives today's price and the price paid side by side. An item whose offer is
  no longer on sale, or that does not fit a full cart, is left out and named,
  with its product's page when that is shown (another shop may sell it).
  Another buyer's order and one that does not exist give the same "not
  found"; staff sessions are refused, as everywhere in shopping.
- The order page has an **Order again** button (`ReorderButton`): one tap and
  the buyer is on the cart. When a price changed since, or an item could not
  go back, the page first says so ("now ETB 19,000 (you paid ETB 18,500)") with
  a link to the cart. The cart re-checks prices and stock as always (D.10).

### 3. C-21: the price-history chart on a product page

- `GET /api/v1/catalog/products/{slug}/price-history?variant_id=`
  (`offers.selectors.price_history`): for one version (the first active one
  without `variant_id`) and each condition, the **lowest price day by day**
  over the last 90 days, from the prices already recorded
  (`offer_price_history`: every offer's first price and every change).
  Drawn from the offers a buyer can see today, the same ones the offers table
  lists; an offer counts from the day it was made, at its price at the end of
  each day in Addis Ababa (today: now). Each series holds only the days its
  lowest price changed, with today's, the lowest and the highest. **Nothing
  is stored**: like the best offer, it is read, never kept.
- The product page draws it on the server (`PriceHistoryChart`, plain SVG,
  no script, readable without JavaScript): one small step chart per
  condition, so a line is never told apart by its colour alone; the highest
  and lowest prices on the axis; today's, the lowest and the highest in words;
  a native tooltip on each step; every value in a table under "Show the prices
  as a table". The line colour (`#2a78d6`) passes the colour checks of the
  data-visualisation method against the white card (contrast 3:1 or more);
  Highland green and Clay stay for their own meanings (I.3). Price-drop alerts
  are Release 2 (D.27).

### 4. S-03: a shop uploads its own logo

- `POST /api/v1/seller/{seller_id}/store/logo` (a JPEG, PNG or WebP as the
  multipart field `file`) and `DELETE` the same path, both for the roles that
  edit the store page (owner and manager, C.3). The upload is checked like
  every picture (`images.clean_upload`: the upload limit, the bytes must be
  a picture), decoded and drawn again so nothing but its pixels survives (no
  camera metadata), fitted inside 256 pixels and written as one WebP file of
  at most 40 KB in the public store, under an unguessable key with no
  personal data (`markx/sellers/logos.py`). The old logo's file stays (no
  feature deletes a file). Both are audited (`store.logo_set`,
  `store.logo_removed`).
- `StoreOut` and `PublicStoreOut` carry `logo_url` (null without one). The
  store settings page shows it with an upload and a remove button; the public
  shop page shows it beside the name.
- **The backup and the copy tool know a logo is a file to keep.** Before,
  `backup/references.py` counted any `stores.logo_key` as an *unclassified*
  reference, which makes every backup set incomplete: a shop's first logo
  would have stopped complete backups. A logo is now a public file reference
  (`store_logo`), and `scripts/copy_files_to_object_storage.py` copies it.

### 5. S-11: a shop's own customers

- `GET /api/v1/seller/{seller_id}/customers?q=&limit=` for the roles that
  see buyers' contacts (owner, manager, orders; C.3), under `require_seller`,
  so the isolation test attacks it like every seller route.
- **Only what the shop's own order pages already show it**: built from its
  seller orders whose buyer details are visible now (`contact_visible`:
  confirmed by the shop, not ended without delivery), grouped by the phone
  number those pages show. A buyer's account is never named or linked;
  nothing from another shop, and nothing the order page would hide (an order
  not yet confirmed, or one that ended undelivered, adds nothing). Each
  customer: the name and area of their latest order, their phone, how many
  orders and how many completed, the first and last order times, and links
  to their latest orders. Newest first; a name or at least three digits of a
  phone number finds one.
- The seller dashboard has a **Customers** screen (menu: the same roles), its
  explanation in both languages.

### PROVISIONAL values, for the founder to confirm

- **P-106-1** In Amharic, every date is written Ethiopian first with the
  Gregorian date in brackets, and every time on the Ethiopian clock after
  its part of the day, always, with no switch; English is Gregorian. The
  exact words and order are for the native editor's review (blueprint I.3).
- **P-106-2** The price chart looks back 90 days, from the offers on sale
  today, at each day's closing price in Addis Ababa, one chart per condition.
- **P-106-3** Order again: a line already in the cart keeps the larger of its
  quantity and the order's (tapping twice never doubles anything); any of the
  buyer's orders, whatever its state, can be ordered again; the buyer goes
  straight to the cart unless a price changed or an item could not go back.
- **P-106-4** The customer list groups by the phone number shown, names each
  customer's latest 5 orders, shows 200 at a time (500 at most) and is for the
  roles that see buyers' contacts.
- **P-106-5** A logo is drawn within 256 pixels and 40 KB as WebP; a shop may
  send 20 an hour.

### Not built

- Staff cannot take a single shop's logo down (they can suspend the shop,
  or act on a report about the store, C-30); a logo moderation queue like
  the pictures' (AD-03) would be the next step if one is ever needed.
- The logo is shown on the shop's page only, not on offer rows or cards.
- The chart has no offers that are paused or removed today (their history
  is kept and could be added); the customer list has no export.
- The Amharic words of all five features wait for the native editor, like
  every other Amharic text (I.3).

### Changed

`apps/api/markx/core/ethiopian.py` (new), `markx/notifications/texts.py`,
`markx/orders/` (`service.py`, `selectors.py`, `router.py`, `schemas.py`),
`markx/offers/` (`selectors.py`, `router.py`, `schemas.py`),
`markx/sellers/` (`logos.py` new, `service.py`, `router.py`, `schemas.py`),
`markx/backup/references.py`, `scripts/copy_files_to_object_storage.py`,
both OpenAPI copies and the web app's types; `apps/web/src/lib/`
(`ethiopian.ts`, `price-chart.ts` new; `format.ts`, `api/types.ts`),
`src/components/` (`PriceHistoryChart.tsx`, `ReorderButton.tsx`,
`seller/StoreLogo.tsx` new), the product, order, public store, store
settings, seller overview, documents, performance and staff seller pages,
`seller/[sellerId]/customers/page.tsx` (new), the seller menu, both message
files, the buyer and seller-dashboard journeys.

### Tests

- New, all failing on the old code (a checkout of `6378764` with only the new
  test files): `tests/api/test_d106_release1_features.py` (16 tests: 16 of 16
  fail), `tests/unit/test_ethiopian_calendar.py` (16 tests; the module does
  not exist there), and in the web app `src/lib/ethiopian.test.ts` and
  `src/lib/price-chart.test.ts` (new modules), 4 new cases in
  `src/lib/format.test.ts` (3 of them fail on the old `format.ts`; the fourth
  guards the English that must not change).
- Changed: `src/app/[lang]/seller/[sellerId]/menu.test.ts` lists the new
  Customers screen for the owner, the manager and the orders role (each
  role's exact screens are still checked; nothing was removed).
- The journeys: the buyer journey checks the chart on the product page, the
  shop's customer list after it accepts, and "Order again" to the cart; the
  seller-dashboard journey uploads a logo and sees it on the public page, and
  checks the Customers screen at 360 pixels in both languages.

## D-107 Five Release 1 features: the total to the door and delivery speed in search (C-03), a gate photo on an address (C-08), lite mode (C-12), photos made smaller on the phone (S-06), share cards and a QR code (S-10)

22 November 2026. Branch `claude/release-1-five-features-g0sl7o`, from `main`
at `e1849be` (the merge of pull request #14) with the complete history; no
other pull request was open. **Follows** the blueprint: D.8 and D.27 (C-03),
D.10, G.2 and the `addresses` table (C-08), D.1 and I.1 (C-12), F.6 (S-06),
D.4, B and E.2 (S-10). **One migration (0023).** **Nothing deployed; no
account, server, bucket, bot or paid resource.** Business choices are safe
defaults marked PROVISIONAL (below); every new word is in English and
Amharic.

### 1. C-03: the total to the door and delivery speed in search

- `GET /api/v1/search` takes `zone` (a delivery zone's code),
  `max_delivery_hours` (1 to 720) and `sort=total`. With a zone the reply's
  new `delivered` list gives, for each result on the page that is delivered
  there, the **cheapest price plus delivery fee to the door**
  (`total_santim`) and the fastest promised time (`fastest_hours`);
  `zone_code` says which zone. `sort=total` orders by that total (products
  nobody delivers there come last; a paid placement never changes it, D.9);
  `max_delivery_hours` keeps only products delivered there within that time,
  and then the total is the cheapest way to have it in time. `sort=total` or
  a speed without a zone is refused (`zone_required`): a total or a time is
  never guessed for a buyer who has not said where.
- **Computed on every read, never stored** (like the best offer, D.7), from
  exactly the offers the product page lists: active, in stock, from a
  trading shop at the publishing level, on an active version. The total on a
  card is the product page's own total for that zone (tested). Collection at
  the shop is not delivery to the door and counts for neither.
- The product card schema is unchanged (an existing test checks it field by
  field); the totals are a separate list on the search reply.
- The search page has "Deliver to" (the areas) and "Delivery speed" (within
  24, 48 or 72 hours) and the sort "Lowest total to my door"; each card then
  says "ETB 11,350 to your door" and "Arrives within 24 hours", or "Not
  delivered to your area". Without an area, the page asks for one.

### 2. C-08: a photo of the buyer's gate on an address

- `POST /api/v1/me/addresses/{id}/gate-photo` (a JPEG, PNG or WebP as
  `file`) adds or replaces it; `DELETE` the same path removes it from the
  address. `AddressOut.gate_photo_url` is a five-minute link for the buyer.
- **Stored privately, like problem photos** (`markx/images/gate_photos.py`):
  the upload is checked like every picture (`clean_upload`: the upload limit,
  the bytes must be a picture), decoded and written again as WebP within
  1,200 pixels and 300 KB, so nothing but its pixels survives (**no camera
  metadata, no location**), into private storage under an unguessable key.
  Migration 0023: `gate_photos` is append-only (a trigger refuses UPDATE and
  DELETE; the application role has neither), and `addresses.gate_photo_id`
  has a foreign key on (photo, owner), so the database refuses an address
  holding another buyer's photo. A replaced or removed photo's file stays:
  each order keeps the photo's id in its address snapshot, so an order
  always shows the photo it was placed with.
- **Only the people delivering that order see it.** Opened only through a
  five-minute link signed for the viewer (and, for a shop, the order), and
  the viewer must still be allowed when the file is fetched: the buyer who
  took it; or an active member of the order's shop in a role that handles
  orders **and** sees buyers' contacts (owner, manager, orders; C.3), while
  the shop is delivering it to the door: from its confirmation until the
  goods change hands (confirmed, paid, ready, out for delivery, delivery
  failed), by the shop's rider or the partner courier, **never for
  collection at the shop**. **Staff never see it** (they do not deliver; the
  dispatch board shows no address), nor does another shop (the isolation
  test attacks the new route automatically). Every view by a shop is audited
  (`gate_photo.viewed`); setting and removing are audited too.
  `SellerOrderOut.has_gate_photo` says when the shop's link
  (`GET /seller/{id}/orders/{id}/gate-photo`) will answer.
- The backup and the copy tool know gate photos are private files to keep
  (`gate_photo`), as D-106 learnt with the logo.
- The account page has the photo under each saved address (upload, see,
  remove, made smaller on the phone first); the shop's order page shows "The
  buyer's gate" with "Do not save or share it."

### 3. C-12: lite mode

- A remembered choice (`markx_lite` cookie) set by a plain link in the
  footer, "Lite mode (smaller pictures)", which works without JavaScript: the
  switch route sets it and goes back to the page it came from (the path of
  the Referer, judged by `safeNext`, never another site). **Without a
  choice, the phone's own data-saver setting decides** (`Save-Data: on`).
- In lite mode: no photos on product cards; the product page shows one small
  picture (the 320-pixel thumbnail, at most 30 KB) instead of the large one,
  and its picture strips (more pictures, shops' photos) become plain links.
  There was already no carousel anywhere (D.1).

### 4. S-06: photos made smaller on the phone

- Every photo upload (a shop's real photos and logo, problem evidence, the
  gate photo, staff catalogue pictures) is drawn again on the phone before
  it is sent (`src/lib/shrink-photo.ts`): upright, within 1,600 pixels (the
  server's largest size, so nothing it keeps is lost), JPEG at quality 0.82,
  a PNG or WebP as WebP (transparency kept). Drawing it again also leaves the
  location and camera data behind. A photo already within the size and under
  400 KB, anything that is not a picture, and anything the browser cannot
  draw are sent unchanged; the smaller file is sent only if it is smaller.
- **The server's own checks are unchanged**: its size limit, that the bytes
  are a picture, the metadata stripping and its own sizes (D-062).
- Sellers' identity and licence documents are **not** shrunk: staff must be
  able to read them.

### 5. S-10: share cards and a QR code for a shop and its products

- The shop page and the product page each have a "Share" link to a share
  page (`/[lang]/s/{slug}/share`, `/[lang]/p/{slug}/share`); the shop's own
  store settings page shows the same panel once its public page exists. The
  panel: the link, Telegram's own share page (`t.me/share/url`), the **QR
  code** (an SVG picture from `/[lang]/s|p/{slug}/qr`, or `?download=1` to
  save and print), and **two share cards** saved as PNG: 1200 × 630 for a
  Telegram post and 1080 × 1920 for TikTok or a story. A card shows the
  wordmark, the name, the shop's level and "Verified on MarkX" from Level 2
  (or the product's lowest price and number of shops), the QR code, "Scan to
  open on MarkX" and the address, in the page's language.
- The QR code is MarkX's own small encoder (`src/lib/qr.ts`: byte mode,
  error correction level M, versions 1 to 10, the lowest-penalty mask),
  written here because no QR package is installed and adding one was not
  allowed in this session. Its parts are checked against the standard's own
  published values (the format strings of level M, the version strings of
  versions 7 to 10, the Reed-Solomon worked example), and every code is read
  back by a separate reader in the test (mask, zigzag, error correction by
  evaluating each block, the bytes), versions 3 to 10. **Not checked with a
  phone camera** (no camera here): a scan with a real phone is the first
  thing to do on the test device.
- The cards are drawn on the phone, on the share page only, with Noto Sans
  Ethiopic Bold (`apps/web/assets/fonts`, the SIL Open Font License, from
  the npm package `@fontsource/noto-sans-ethiopic` 5.3.0, files unchanged,
  checksums in its README), so Amharic is drawn the same on every phone; the
  font is fetched only when a card is made.
- The QR code and the link use the site's public address
  (`MARKX_PUBLIC_ORIGIN`, which the production web server already refuses
  to start without), never the request's Host header. The journeys workflow
  now sets the same value the Compose API has.

### Page weight (blueprint D.26): what was tried and why the design changed

Main's product page was already 208.9 KB against its 210 KB ceiling. The
first version (cards drawn on the server by `next/og`, the share panel and a
link preview on the product page) measured 215.7 KB. Found by bisecting
builds: `next/og` loads its renderer as an asynchronous module, which makes
Turbopack add 0.45 KB of start-up script to **every** page, wherever it is
used; and the link-preview tags were repeated in every prefetched product
and shop page. So the cards are drawn on the phone, the share panel is on
its own page, and there is no link-preview picture (Telegram shows the
page's title). **The ceiling was not changed.** Result, same machine, same
demo data: product 209.2 KB (main 208.9), its script identical to main's
(156.9 KB).

### 6. A CI failure on this pull request, and its cause: the off-server drill's stand-in code was a replay

CI on `9869524` (the documents-only commit) failed in one step, the
off-server recovery drill: every restore check passed, then "a staff member
signs in to the restored copy" was refused (HTTP 401,
`staff_credentials_invalid`). The same code had passed on `590bee9`. **The
cause is in the D-105 drill harness, not in this pull request's features.**
The demo data signs its staff member in with an authenticator code, so the
database remembers that 30-second step (`staff_members.totp_last_step`, the
guard that refuses a replayed code); the backup made seconds later carries
it into the restored copy; the drill's stand-in authenticator
(`MARKX_DRILL_STAFF_TOTP_SECRET`, CI and the rehearsal only) then computed
the code of the current step, and when that was still the same step the API
rightly refused it as a replay. Whether it failed depended on where the
30-second boundary fell (here the seed signed in at about 14:10:05 and the
drill at about 14:10:18). The existing test never signs in before the
backup, so it could not see this.

**Fix:** `markx.backup.__main__.fresh_code` makes the stand-in wait for the
next 30-second step before reading its code, as a person reading their
phone after the restore would (at most about 31 seconds). The sign-in and
every check on it are exactly as before; the replay guard is untouched; a
person typing a code is not affected. **Proof:** the new
`tests/storage/test_d107_drill_fresh_code.py` reproduces CI's order (a
sign-in, a backup and the drill inside one step): it **fails on the old
line** ("DRILL FAILED", the same refusal) and passes with the fix, with a
unit test of the waiting itself.

### PROVISIONAL values, for the founder to confirm

- **P-107-1** Search: the speed choices are within 24, 48 and 72 hours; only
  delivery to the door (the shop's rider, the partner courier) counts for the
  total and the speed, never collection; with a speed chosen, the total is
  the cheapest way to have it in time; without an area the page asks for one.
- **P-107-2** A gate photo is kept within 1,200 pixels and 300 KB as WebP;
  one per address; a replaced one's file is kept for the orders placed with
  it.
- **P-107-3** The shop sees the gate photo from its confirmation until the
  goods change hands (confirmed, paid, ready, out for delivery, delivery
  failed), only by rider or courier, only for the owner, manager and orders
  roles; staff never.
- **P-107-4** A buyer may send 20 gate photos an hour.
- **P-107-5** Photos on the phone: within 1,600 pixels, JPEG quality 0.82,
  PNG and WebP as WebP; left alone within 1,600 pixels and 400 KB;
  documents never.
- **P-107-6** Lite mode turns on by itself with the phone's data saver and is
  otherwise off; the choice is remembered a year.
- **P-107-7** The share cards: 1200 × 630 and 1080 × 1920, with the name,
  the level ("verified" from Level 2) or the lowest price and number of
  shops, the QR code and the address; no link-preview picture.

### Not built

- The shareable **price list** of S-10 (blueprint D.4) was not asked for in
  this task and is not built.
- No link-preview picture when a link is pasted into Telegram (page weight,
  above); the cards are saved and posted instead.
- The gate photo is added from the account page (saved addresses), not in
  the checkout's new-address form.
- The QR code has not been scanned with a real phone (above).
- The Amharic words of all five features wait for the native editor (I.3).

### Changed

API: `markx/search/` (`selectors.py`, `router.py`, `schemas.py`),
`markx/images/gate_photos.py` (new), `markx/images/` (`router.py`,
`schemas.py`), `markx/accounts/` (`models.py`, `router.py`, `schemas.py`),
`markx/orders/` (`service.py`, `selectors.py`, `schemas.py`),
`markx/backup/references.py`, `scripts/copy_files_to_object_storage.py`,
migration `0023`, both OpenAPI copies, `markx/backup/__main__.py` (the
drill's stand-in code, section 6). Web: `src/lib/` (`lite.ts`,
`lite-server.ts`, `shrink-photo.ts`, `qr.ts`, `qr-file.ts`, `share.ts`,
`share-data.ts` new; `api/types.ts`, the generated schema),
`src/components/` (`ShareCards.tsx`, `SharePanel.tsx` new; `ProductCard`,
`PhotoUpload`, `AccountForms`, `SiteFooter`, `admin/StaffActions`), the
search, home, product, shop, account, seller order and store settings
pages, the lite switch, QR and share routes (new), both message files,
`assets/fonts` (new), `e2e/release1-d107.mjs` (new) and its step in
`.github/workflows/journeys.yml`.

### Tests

- **New, all failing on the old code**: `tests/api/test_d107_release1_features.py`
  (16 tests). On `e1849be` the file cannot be imported (`GatePhoto` is new);
  with that one import guarded in a throwaway copy, **16 of 16 fail** (for
  example `sort` "should be 'relevance', 'price' or 'freshness'", and
  `validation_failed` instead of `zone_required`). The web app's
  `src/lib/lite.test.ts`, `shrink-photo.test.ts`, `qr.test.ts` and
  `share.test.ts` test new modules, which do not exist on the old code.
- **No existing test or check was changed, loosened or removed.** The page
  weight ceilings are as they were. The journeys workflow gained one step
  and one job-wide value (`MARKX_PUBLIC_ORIGIN`, the address the share links
  need); every existing step is unchanged.
- The new journey (`e2e/release1-d107.mjs`), run here against the demo data:
  totals to the door lowest first (ETB 11,350, 11,850, 13,050, 18,050,
  46,150); without an area the page asks for one; lite mode on and off,
  remembered, and on by itself with Save-Data; both cards saved at exactly
  1200 × 630 and 1080 × 1920; an 18.0 MB 3000 × 2000 picture sent as a
  1,027 KB WebP (random noise, the worst case for compression); the buyer
  sees their gate photo; the shop sees it only after accepting. It cancels
  nothing: a first version did, and that started the demo buyer's
  cancellation cooldown (D-099) for the journeys after it, so it now runs
  after every journey that places an order and leaves its order accepted.

## D-108 Guest checkout (C-07) and limits for new accounts (AD-13), as the founder decided

24 and 25 November 2026. Branch `claude/lucid-babbage-38jzfq`, from `main`
at `5794234` (the merge of pull request #15) with the complete history; no
pull request was open. **Follows** the blueprint D.2, D.10, D.22, H.3 and
H.4 (C-07, AD-13), as the founder decided them for sign-in by Telegram only
(SI-1). **One migration (0024).** **Nothing deployed; no account, server,
bot, SMS, bucket or paid resource; nothing sent to Telegram or by SMS.**
Business choices are safe defaults marked PROVISIONAL (P-108-1 to
P-108-8, below); every new word is in English and Amharic.

### 0. The founder's decisions

**C-07 (the task, 24 November 2026).** Sign-in is Telegram only, so a buyer
without Telegram, or anyone while Telegram is blocked, may order as a guest
with a name, a delivery address and a phone number. The number is not
confirmed, so a guest order must never open, join or reveal an existing
account that has that number. Pay at the door only. The existing buying
limits and the bot check apply to guests, counted per phone number and per
network address. The guest gets the secure tracking link and nothing more.
The seller sees exactly what they see for a signed-in buyer.

**AD-13 (the task).** Order-value caps, pay-at-the-door eligibility and caps
for brand-new accounts, as the blueprint describes; guests always count as
brand-new.

**Two answers given during the work (24 November 2026):**

1. *Strict caps for every new account would have made existing tests fail*
   (every test buyer, and the demo buyer of the browser journeys, is a
   brand-new account; existing tests have one place an order of ETB 197,650
   and hold three open orders), and the task forbids changing any existing
   test. **The founder chose: guests get the strict caps from the first
   day; signed-in accounts count as new for 0 days until the founder sets
   the value in the admin settings screen (30 recommended).** Both are
   built and tested.
2. *"Pay at the door only": may a guest collect at the shop?* **The founder
   chose delivery to the door only; a setting lets operations allow
   collection later** (`guest_checkout.shop_collection`, off).

### 1. What this changes in earlier decisions, said plainly

- **Blueprint C-07 and D.2** say "the account is created at the first
  order", and D.10 "the phone number is verified before the first order";
  B.3 has the guest's number "confirmed by code or by Telegram". Since SI-1
  there is no code to confirm it with, and the founder's rule is the
  opposite: **no account is created and the number is not confirmed.** The
  blueprint is left as it is (one source, byte for byte); this record is the
  change.
- **D-036** ("there is no separate guest order path; the order is placed by
  a signed-in account") is replaced for guests: there is now a guest path.
- **D-048** ("the tracking link never shows the handover code") still holds
  for every signed-in buyer's order (its test is unchanged). **For a guest's
  order the link shows the code** (P-108-7), section 6.
- **D-010** (an idempotency key is unique per buyer): for a guest, per
  browser.

### 2. What a guest experiences

1. A visitor fills a cart as before. "Continue to checkout" leads to the
   sign-in page, which now ends with **"No Telegram, or Telegram not
   working? Order as a guest"** (a link: the sign-in page still has no
   phone field when SMS is off, as the Telegram journey checks).
2. `/[lang]/checkout/guest`: name, phone number for the delivery, area,
   landmark, rider's notes; "No account is made, and MarkX does not check
   this number". Each shop's part is **delivered to the door** (the shop's
   rider or a partner courier); collection is not offered. Payment: cash,
   telebirr, bank transfer or ETHQR, **at the door**. "As a guest you pay at
   the door, for orders up to ETB 50,000." Review (the shop's legal name,
   address, return policy, every total, C-27), the bot check (Turnstile,
   when the site has a key), **Place order**.
3. The answer: **"Your order MX-… is placed. Save this link now. It is the
   only way to follow your order and to see your handover code: MarkX cannot
   send it to you again."**, the link, "Open your order page", "Copy the
   link". No session, no account, no sign-in.
4. The order page by the link: the timeline, the shop's phone once it
   confirms, the rider once on the way, **the handover code from "ready"
   until the handover**, with "Give this code only after you have inspected
   the goods", and "You ordered as a guest. This link is the only way back
   to your order: keep it." No action: no cancelling, no "the goods are
   right", no problem report, no review. The problem window passes and the
   part completes by itself. (**Changed by D-109:** a guest may cancel a
   shop's part from the link before the shop answers, F-28.)
5. Refusals are words in the guest's language: above ETB 50,000, one open
   order per number, too many guest orders from one connection, collection
   chosen, guest checkout switched off, a signed-in browser, the bot check.

### 3. Never open, join or reveal the account that has the number

A guest order belongs to **no account**: `orders.buyer_user_id` is empty
and the order carries `guest_phone` (the number as typed, normalised, not
confirmed). Nothing in the guest path looks an account up by that number
(it reads only the caller's own session, to send a signed-in person to
their own checkout):

- **Not opened:** no session, no cookie but the cart's, `/me` stays 401.
- **Not joined:** no user row is made or found; the order is in no
  account's list; signing in later with that number (by the account holder,
  or by a new person: a new, empty account) brings none of it; **the
  account's orders never count against the guest's limits, and guest orders
  never count against the account's** (both ways tested: a guest with the
  number of an account holding an open order still orders, which a shared
  count of one open order would have refused, and so revealed); no message
  goes to the account about it (`_notify_buyer` and the next-best offer do
  nothing for a guest order).
- **Not revealed:** every answer is the same whether the number has an
  account or not. The test places one guest order with an account's number
  and one with an unused number and compares the answers and the tracking
  pages: identical but for the order's own identifiers, and neither holds
  the account's name, address, order code or id.
- The database holds it: `ck_orders_one_buyer` (an account or a guest,
  never both, never neither).

### 4. Pay at the door only

- The guest request has no field for a payment mode (an extra field is a
  422); the order is a direct order, paid to the shop at the handover (D-087:
  a payment is recorded only from the handover on). **The database refuses a
  guest order paid any other way** (`ck_orders_guest_pays_at_the_door`), so
  Protected prepayment (Release 2) can never reach a guest by mistake.
- Delivery to the door only: a part chosen for collection is refused
  (`guest_collection_unavailable`), at the review step and at placing, until
  operations switch `guest_checkout.shop_collection` on (the founder's
  decision). A shop that only offers collection cannot be ordered from as a
  guest.

### 5. The buying limits and the bot check, per number and per address

`place_guest_order`, in this order, all before any stock is held:

- the repeat test (section 6), then the guest's details checked as a saved
  address is (Ethiopian mobile number, active area, a whole map pin or
  none);
- **the bot check:** Turnstile with its own action, `guest_checkout`, so a
  token solved for signing in is refused, and the other way round; before
  anything is counted or held;
- **30 guest checkouts an hour per number** (as for an account) and
  `guest_checkout.attempts_per_ip_per_hour` (30) per network address;
- advisory locks on the number, then the address (after the browser's cart,
  before sellers and offers), so two browsers cannot slip under a limit
  together (tested five times each);
- the order value cap `orders.max_order_value_santim` and a guest's own
  (section 8);
- open orders: `orders.max_open_direct_orders` (3) and the new-buyer cap
  (1) **per number**, and `guest_checkout.max_open_orders_per_ip` (3) **per
  network address**, each over guest orders only;
- units waiting for a shop's answer (D-099): 5 of an offer and 10 of a shop
  **per number and per address**, with the existing settings;
- the cancellation cool-down counts a buyer's own cancellations; a guest
  cannot cancel, so it never applies.

The order never keeps the network address: only a keyed hash of it
(`guest_network_hash`, HMAC with the server's secret), enough to count. The
hourly try counters are keyed on the number and the address themselves,
like every other rate limit (`checkout:guest:phone:…`,
`checkout:guest:ip:…`), and deleted a day after their hour (F-08).
Refusals per address say nothing about whose orders they are.

### 6. The tracking link and nothing more

(**Changed by D-109:** and one action, cancelling a shop's part before the
shop answers, F-28.)

- The answer to placing is exactly `{order_code, tracking_path,
  tracking_expires_at}` (sixty days, D-048), `no-store`. Nothing is sent to
  the guest afterwards: no Telegram, no SMS, no in-app message; **the
  number is never used to send anything**, since it may be someone else's.
- **The handover code on a guest's link (PROVISIONAL P-108-7).** Without it
  a guest could never receive the goods: only the buyer's code closes a
  delivery (C-15). The blueprint's own D.14 has the page "that opens from a
  secure link without signing in" show "the handover code with a warning to
  share it only at handover"; D-048 left the code off the link only because
  a signed-in buyer's link travels by Telegram or SMS and the buyer has
  their signed-in page. A guest's link is handed to nobody but the browser
  that placed the order. The code shows from `ready` until the handover, as
  on the signed-in page; the shop's views, the staff desk and every list
  still leave it out.
- The same submission sent again from the same browser returns the same
  order (200), **before the bot check**, whose one-time token the first
  attempt used; the key is unique per browser
  (`uq_orders_guest_browser_idempotency_key`, on the SHA-256 of the cart's
  secret, as the cart row keeps it), so another browser's identical key gets
  its own order and never the first's link.

### 7. The shop sees exactly what it sees for a signed-in buyer

Both kinds of order are written by one helper, `_write_order`, with the
same address copy: the shop's views read only that copy, so a guest's
order looks the same in the list, the detail, the customer list (S-11) and
the alerts. Tested: a signed-in buyer's order and a guest's with the same
details give the same JSON for the shop, before and after accepting, but
for the identifiers and times. `is_guest` is on the buyer's, the tracking
and the staff views only (staff, for pattern review), never the shop's.

### 8. AD-13: limits for brand-new buyers

- **Who is brand-new:** a guest, always; a signed-in account while it is
  younger than `risk.new_account_days` (0 until the founder sets it;
  recommended 30), counted from when the account was created (P-108-8).
- **Order-value cap:** a brand-new buyer pays at the door for orders up to
  `risk.new_account_max_order_value_santim` (ETB 50,000); everyone else up
  to `orders.max_order_value_santim` (ETB 300,000, unchanged).
- **Caps:** at most `risk.new_account_max_open_orders` (1) open
  pay-at-the-door orders at a time; everyone else 3 (unchanged).
- **Pay-at-the-door eligibility:** in Release 1 paying at the door is the
  only way to pay, so an order outside a brand-new buyer's limits is not
  eligible and is refused, saying why (`new_buyer_order_too_large`,
  `new_buyer_too_many_open_orders`, with the limit in the details); nothing
  is held for it. When Protected prepayment exists (Release 2) such an order
  could be offered prepayment instead; a guest never.
- All are risk limits operations may change (C.4), audit-logged.

### 9. On the web

`/[lang]/checkout/guest` (`GuestCheckout.tsx`, `lib/guest-checkout.ts`),
the sign-in page's link, the handover code and the guest note on the
tracking page, the Turnstile widget's action, and the words in both
message files. The guest page's own refusals are in its own section
(`guest.errors`), not in the shared `apiErrors`: the product page carries
the shared section whole, and D-107 left it about 1 KB under its ceiling.

### 10. PROVISIONAL values (THE FOUNDER MUST CONFIRM OR CHANGE THEM BEFORE MARKX GOES LIVE)

Settings in `markx/core/settings_store.py`, each marked `PROVISIONAL
(P-108-n)` there and in Amharic on the admin settings screen; the three
rules marked where they live; all checked by
`tests/api/test_d108_new_account_limits.py`. Operations may change every
setting; each change is audit-logged.

| | Setting or rule | Value | Why this value |
| --- | --- | --- | --- |
| P-108-1 | `risk.new_account_days` | 0 days (recommended 30); **replaced by D-109:** 30 days, the founder's decision (F-27) | The founder's choice: no existing test changes, and the founder decides when signed-in accounts get the caps. 30 days covers a first order's delivery and problem window several times |
| P-108-2 | `risk.new_account_max_order_value_santim` | ETB 50,000 | Accessories and most entry and mid-range phones fit; a flagship phone or a laptop on a first order, to an address nobody confirmed, waits for Telegram sign-in or an older account |
| P-108-3 | `risk.new_account_max_open_orders` | 1 | One order out at the door at a time until the buyer has received one; a prankster cannot send three shops' riders at once |
| P-108-4 | `guest_checkout.max_open_orders_per_ip` | 3 | The existing per-buyer value, counted per address as the founder asked. **Many customers may share one mobile address (UNKNOWN how many); raise this first if honest guests are refused, above all while Telegram is blocked** |
| P-108-5 | `guest_checkout.attempts_per_ip_per_hour` | 30 | The existing per-buyer checkout rate, per address |
| P-108-6 | (a rule) per-number and per-address counts | The existing values: 3 open orders, 5 units of an offer and 10 of a shop waiting for an answer, 30 checkouts an hour per number; the address exact, kept as a keyed hash; no cool-down (a guest cannot cancel; **changed by D-109:** a guest may cancel, so the cool-down counts per number and per address, P-109-1) | The founder's "counted per phone number and per network address", with the existing limits |
| P-108-7 | (a rule) the handover code on a guest's link | From `ready` until the handover, as on the signed-in page | Section 6: otherwise a guest cannot receive the goods |
| P-108-8 | (a rule) an account's age | From `users.created_at`; a completed order does not end it sooner | What "how long an account counts as new" says; an account made by an invitation counts from then |

The founder's decisions, not provisional: `guest_checkout.enabled` (on;
operations may switch it off in an abuse wave, orders already placed carry
on) and `guest_checkout.shop_collection` (off).

**How an honest person is affected.** A buyer with Telegram: not at all
until the founder sets P-108-1. A guest: one order at a time, up to ETB
50,000, delivered to the door and paid there; they must keep the link. A
shop: nothing new to learn.

### 11. Not built, and what remains risky

- **A lost link cannot be sent again.** MarkX has no confirmed way to reach
  a guest; sending the link to the typed number (when SMS returns) could
  send a stranger the order and its code. The page says so plainly (F-28).
- **A guest cannot cancel, confirm receipt, report a problem or review**
  ("nothing more"). Someone who changes their mind refuses at the door; a
  problem goes to the shop by phone (F-28).
- **Many guests behind one mobile address** may meet P-108-4 (F-29).
- **A shop could place guest orders to itself** to add completed orders to
  its record; it needs a number and an address per open order, the bot
  check and a real handover. The orders desk's answer marks a guest's order
  (`is_guest`; checked by hand on 25 November 2026, no test pins it), but
  the desk's screen does not show the mark yet; no automatic check is built.
- **A guest may type someone else's number**: the shop calls a stranger.
  Nothing joins the stranger's account, and nothing is sent to the number.
- **A guest's details live in the order** like any buyer's (orders are
  never deleted); a guest has no account page for data requests (C-28).
- The Amharic words await the native editor, as all Amharic does (I.3).
- Not tested against Cloudflare itself (as D-085); the guest page's widget
  is exercised only without a site key on this machine.

### 12. Tests

- **New, every one failing on `main` at `5794234`:**
  `tests/api/test_d108_guest_checkout.py` (22),
  `tests/api/test_d108_new_account_limits.py` (6),
  `tests/db/test_d108_guest_limit_contention.py` (11, two races run five
  times each and ten guests at once): **39 of 39 fail** on the old code (the
  routes answer 404, `place_guest_order` and the settings do not exist).
  Web: `src/lib/guest-checkout.test.ts` (21), which cannot load on the old
  code (its module is new). The browser journey
  `apps/web/e2e/guest-checkout.mjs`, added to the journeys workflow after
  the D-107 journey: a guest orders at 360 px, keeps the link, the shop
  accepts and sends it, the link shows the code, the shop hands over with
  it; axe on every page, English and Amharic.
- The test the founder asked for by name:
  `test_a_guest_using_the_number_of_an_existing_account_sees_nothing_of_it`.
- **No existing test or check was changed, loosened or removed**; the
  journeys workflow gained one step; every existing step is unchanged.

### 13. Changed

API: `markx/orders/` (`models.py`, `service.py`, `selectors.py`,
`schemas.py`, `router.py`), `markx/core/` (`botcheck.py`,
`settings_store.py`, `settings_am.py`), `markx/admin/service.py` (the risk
limits), migration `0024`, both OpenAPI copies. Web: `src/components/`
(`GuestCheckout.tsx` new, `TurnstileWidget.tsx`), `src/lib/`
(`guest-checkout.ts` new, `session.ts`, the generated schema), the guest
checkout page (new), the sign-in and tracking pages, both message files,
`e2e/guest-checkout.mjs` (new) and its step in
`.github/workflows/journeys.yml`. Documents: this entry, `AGENTS.md` (the
lock order), `docs/ARCHITECTURE.md`, `docs/DEVELOPMENT_STATUS.md`,
`docs/HANDOFF.md`.

## D-109 F-27 and F-28, decided by the founder: new accounts have the limits for their first 30 days; a guest may cancel before the shop answers

Branch `claude/lucid-babbage-38jzfq`, continued from `main` at `e06bd83`
(the merge of pull request #16, D-108, on the founder's written approval of
25 November 2026, without the independent review, the founder's decision;
`main` passed CI #191 and Browser journeys #67 on it). One small pull
request into `main`; the founder approved its merge in advance, a normal
merge pinned to its last commit, once every check on that commit passes.
**No migration. Nothing deployed; no server, account, bot, SMS, bucket or
paid resource.**

### 0. The founder's decisions (25 November 2026)

1. **F-27:** brand-new signed-in accounts get the new-buyer limits for their
   first 30 days. P-108-1 is 30.
2. **F-28:** a guest may cancel their own order from the tracking link, but
   only before the shop answers. The held stock is released at once. After
   the shop answers, there is no cancel button. Every message in English and
   Amharic.

The rules as before: no test or check weakened or removed; new tests fail on
the old code and pass on the new.

### 1. F-27: 30 days

- `risk.new_account_days` defaults to **30** (it was 0). Its description,
  in both languages, now says it is the founder's decision (F-27), not
  PROVISIONAL. Operations may still change it (0 to 365) in the settings
  screen; each change is audit-logged.
- An account made less than 30 days ago (`is_brand_new`) pays at the door
  only for orders up to ETB 50,000 (P-108-2) and holds one open
  pay-at-the-door order at a time (P-108-3); from day 30 on, the ordinary
  limits (ETB 300,000, three open orders). A guest always counts as new.
  P-108-8 (an account's age counts from its creation; a completed order does
  not end it sooner) is unchanged and still PROVISIONAL.
- **At the launch** every account is new, so for the first month nobody who
  signs in can pay at the door for more than ETB 50,000 at once or hold two
  open orders (F-27's warning). Operations can lower the days at once if
  that holds honest buyers back.

### 2. F-27, the existing tests and the browser journeys

**Measured:** the whole suite with only the default changed to 30: **74 of
the 2,219 tests fail** (2,145 pass). Nearly all sign a test account in a
moment before it orders, then place an order above ETB 50,000 (the shared
test shop's two-shop order is ETB 55,050) or hold several open orders, to
test other rules: stock limits, two-shop orders, deliveries, reviews, the
dashboard, the races. The 30 days refuse those orders at checkout, as they
should. Three ways were weighed:

- (a) **chosen:** the tests written before D-109 run with the days at 0, as
  when they were written;
- (b) refused: every test account made a year old: it would change what
  other tests read about accounts (the dashboard counts new accounts by when
  they were made);
- (c) refused: the 74 tests edited one by one: the largest change, to tests
  that check other rules.

So `tests/conftest.py` gains **one autouse fixture that stores
`risk.new_account_days = 0` at the start of every test**, unless the test
carries the marker `founders_new_account_days`, which runs it with the
shipped 30 days. Each of the 74 runs unchanged and checks exactly what it
checked. The three new test files carry the marker. The code ships 30; the
fixture sets only the test database.

**Existing tests changed because the founder's decisions changed what they
assert** (each stays at least as strict):

- `tests/api/test_d108_new_account_limits.py::test_the_new_buyer_limits_are_provisional_settings`:
  P-108-1 is no longer required to be PROVISIONAL with 0 days; it is now
  required to be the founder's decision in both languages, with 30 days.
  P-108-2 to P-108-5 must still be PROVISIONAL. The module's docstring says
  why.
- `tests/api/test_d108_guest_checkout.py::test_a_guest_orders_with_a_name_an_address_and_a_phone_and_gets_only_the_tracking_link`
  and `::test_a_guest_has_no_way_to_act_on_the_order`: on a guest's order
  the shop has not answered, `can_cancel` must now be true (F-28); every
  other check is unchanged, and "no other action" (no "the goods are right",
  no problem report, no signed-in route) still holds.

No other existing test changed.

**The browser journeys.** Their demo buyer (0911000950) is made by the
demo data a moment before they run, and orders in seven of them; with 30
days it would be refused. The demo data (`scripts/seed_demo.py`, DEMO data
only) now makes the demo buyer a customer of 90 days. An account a journey
makes itself (the Telegram sign-in's) gets the 30 days like any new buyer;
it orders one phone, under ETB 50,000. No journey step changed for F-27.

### 3. F-28: a guest cancels from the link

- **What a guest sees.** On the tracking page of a guest's order, each
  shop's part still waiting for the shop's answer (`placed`) shows **"Cancel
  this part"**, with "You can cancel this shop's part until the shop
  answers. Its goods go back on sale at once." The button asks once more:
  "Cancel your order from {shop}? The shop is told at once, and this cannot
  be undone." **"Yes, cancel it"** or "Keep my order". The page then shows
  the part cancelled, with no button. Everything in Amharic too.
- **The API:** `POST /api/v1/track/{order_id}/seller-orders/{seller_order_id}/cancel`,
  with the tracking link's own `expires` and `signature`
  (`service.cancel_by_guest`). It:
  - opens the link as the page does: a forged or expired link gets 404
    `tracking_link_invalid`, another order's part 404 `order_not_found`;
  - refuses a signed-in buyer's order (409 `order_cannot_be_cancelled`):
    their link still never acts (D-048); they cancel from their own page as
    before;
  - locks the shop's part as the shop's answer locks it, and refuses unless
    it is still `placed` (409 `order_cannot_be_cancelled`): once the shop
    has accepted or declined, or the order expired unanswered, there is no
    button and the API refuses;
  - moves the part to `cancelled` as the buyer's own cancellation, by no
    account (reason `cancelled_by_buyer`), **releases its stock in the same
    transaction**, cancels its waiting shipment, and tells the shop's people
    with `order.cancelled_by_buyer`: the same words as for a signed-in
    buyer, so the shop's view stays the same (C-07);
  - answers with the link's page, `no-store`.
- Like every request that changes something, it needs the MarkX app's header
  and the site's own origin (H.2).
- The lock order is that of every cancellation: the seller order, then the
  stock.

### 4. The cancellation cool-down counts for guests (PROVISIONAL P-109-1)

D-108 left the cool-down off for guests "since a guest cannot cancel". Now a
guest can, so **the cool-down (D-099: three cancelled orders within 24
hours, P-099-5 and P-099-6) counts for guests per phone number and per
network address**, as every other buying limit does (D-108, P-108-6). Per
number: `cancellation_cooldown`, the accounts' own words. Per address:
`guest_network_cooldown`, "Several guest orders from your connection were
cancelled recently, so guest orders from it are paused for a while. Try
again later, or sign in with Telegram." (a guest refused for an address
they share may have cancelled nothing). An account's cancellations never
count against a guest with its number, nor a guest's against the account
(D-108, section 3). The values are the existing ones: PROVISIONAL **P-109-1**,
to be confirmed before going live, since many customers may share one
mobile address (F-29).

### 5. What this changes in earlier decisions, said plainly

- **D-108, section 2 item 4 and section 6** ("nothing more", "no
  cancelling"): a guest now has one action, cancelling a shop's part before
  the shop answers.
- **D-108, P-108-1:** 30 days, the founder's decision; no longer
  PROVISIONAL.
- **D-108, P-108-6** ("no cool-down, a guest cannot cancel"): the cool-down
  counts per number and per address (P-109-1).
- **D-048** holds for every signed-in buyer: their link never acts.

### 6. PROVISIONAL values (THE FOUNDER MUST CONFIRM OR CHANGE THEM BEFORE MARKX GOES LIVE)

| | Setting or rule | Value | Why this value |
| --- | --- | --- | --- |
| P-109-1 | (a rule) the cancellation cool-down for guests | Per phone number and per network address, with the existing values: three cancelled orders within 24 hours (P-099-5, P-099-6) | The founder's "the existing buying limits apply to guests, counted per phone number and per network address" (C-07); without it a guest could place and cancel without end, and the shop is told each time. **Raise it, or P-099-5, if honest guests behind one mobile address are refused (F-29)** |

The rule is marked `PROVISIONAL P-109-1` where it lives
(`markx/orders/service.py`, `place_guest_order`).

### 7. Not built, and what remains risky

- **A tracking link passed on** (forwarded in a chat) lets whoever holds it
  cancel the order before the shop answers. The link is the guest's only
  key (C-07); the second question guards against a slip of the finger, not
  against a person holding the link.
- A guest gives no reason when cancelling (a signed-in buyer may); the shop
  sees a buyer's cancellation either way.
- A guest still cannot confirm receipt, report a problem or review; F-28's
  options (c) and (d) were not chosen.
- Guests behind one shared mobile address (F-29) may now also meet the
  address's cool-down.
- The new Amharic words await the native editor, as all Amharic does.
- The local journey run left out the Telegram and Turnstile steps (they
  restart the API or the web app with other settings); CI runs them.

### 8. Tests

- **New:** `tests/api/test_d109_guest_cancel.py` (7),
  `tests/api/test_d109_new_account_days.py` (4) and
  `tests/db/test_d109_guest_cancel_contention.py` (10: two races, five
  rounds each): 21 API and database tests, run with the shipped 30 days;
  **21 of 21 fail on the old code** (`e06bd83`, with only the new test files
  and the new `tests/conftest.py`): the route answers 404, and
  `cancel_by_guest`, the 30 days and the P-109-1 mark do not exist there.
- **The whole suite on this branch: 2,242 passed, 0 failed, 0 skipped**
  (2,219 and the 23 new tests of that moment; the age cases were then
  joined into one test with the same checks, and the P-109-1 mark test was
  added; those files: 11 passed). Details: "Tests executed" in
  `docs/DEVELOPMENT_STATUS.md`, D-109.
- **Web:** `src/lib/guest-cancel.test.ts` (10). On the old code it cannot
  load (its module is new); with only its new module copied in, 8 of the 10
  still fail, because the words do not exist there; the other two check the
  module's own rule and a message that already existed. All web unit tests:
  229 in 23 files (219 in 22 before); lint, types and the production build
  pass; page weight unchanged (the product page 209.3 KB of its 210 KB).
- **The browser journeys on this machine,** in CI's order on a fresh demo
  database (the API, the demo data, the production build, Chromium): the
  seller dashboard, buyer, staff, admin, shop screens, setup and account,
  network cut, resend cooldown, the D-107 features, and the guest journey
  with its new step 8 all passed; axe found nothing; no console errors. Not
  run here: the Telegram and Turnstile steps, which restart the API or the
  web app with other settings; CI runs them.
- **Existing tests:** three changed, as section 2 says; none weakened or
  removed; the 74 run with 0 days, exactly as written.

### 9. Changed

API: `markx/orders/` (`service.py`, `selectors.py`, `router.py`),
`markx/core/` (`settings_store.py`, `settings_am.py`),
`scripts/seed_demo.py` (the demo buyer's age), both OpenAPI copies;
`tests/conftest.py` (the fixture and its marker), three new test files and
the two D-108 test files above. Web: `src/components/GuestCancel.tsx`
(new), `src/lib/guest-cancel.ts` and its test (new), the tracking page,
both message files, the generated schema, `e2e/guest-checkout.mjs`. CI: a
comment in `.github/workflows/journeys.yml`. Documents: this entry, F-27
and F-28 marked decided, D-108's PROVISIONAL table,
`docs/ARCHITECTURE.md`, `docs/DEVELOPMENT_STATUS.md`, `docs/HANDOFF.md`.

## D-110 C-27: the notice before ordering (a PROVISIONAL draft); the outside review of pull requests #14 to #17

26 November 2026. Branch `claude/markx-prelaunch-review-c27-x5sizp`, from
`main` at `b6f0429` (the merge of pull request #17) with the complete
history. **Follows** the blueprint D.10 and C-27 ("before the order is
placed, a review step shows ... the dispute route"). **No migration.
Nothing deployed; no server, account, bot, SMS, bucket or paid resource.**

### 0. The task

Two parts, from the founder, before MarkX's first real users:

1. **An outside review, read-only,** of what pull requests #14, #15, #16
   and #17 changed (they were merged without an independent review). Its
   findings are in `docs/reports/2026-11-26-prs-14-17-prelaunch-review.md`:
   **one DEFECT** (R17-1, below) and notes. Nothing was changed for it.
2. **C-27:** a short notice the buyer sees before placing an order, in
   English and Amharic: who sells, paying at the door, checking the goods
   before paying, how to raise a problem. The founder has not written it,
   so the words are a plain draft, PROVISIONAL (P-110-1), kept in one place.

### 1. Where the words live: `apps/api/markx/orders/notice.py`

- **One file, both languages,** side by side in `TEXT`. The founder changes
  the words there and nowhere else; `VERSION` changes with them.
- **The server fills two placeholders:** `{sellers}`, the legal names of the
  shops in the order, from the review step's own figures; `{hours}`, the
  setting `orders.problem_window_hours` (72), so the notice never promises a
  different time than the order page allows. One pass of replacement: a
  legal name holding braces is shown as written, and a test proves it (an
  earlier draft of this code, replacing one placeholder after the other,
  would have changed such a name).
- **Why the API and not the web app's message files:** one file for both
  languages instead of two; the figures in it (the shops, the hours) are the
  server's; the Telegram bot or any later channel can show the same words.
- **The review step carries it:** `QuoteOut.notice` (`OrderNoticeOut`:
  `version`, `provisional`, `title`, `points`), on both
  `POST /checkout/quote` and `POST /checkout/guest/quote`, which take `lang`
  now (Amharic by default, as every route). No extra request, so the notice
  cannot fail to load while the rest of the review step works.
- **The last point depends on who buys.** A signed-in buyer reports a
  problem from the order page within the window; **a guest cannot** (the
  tracking page offers no report, D-108), so the guest's notice says so and
  tells the guest to check everything at the door. Saying the opposite
  would promise a way that does not exist.

### 2. What a buyer sees

On step 4 ("Review and place the order") of both checkouts, between "What
happens next" and the "Place order" button: a box titled **"Before you
place your order"** / **"ትዕዛዝዎን ከማስገባትዎ በፊት"** with four points. "Place
order" stays disabled unless the notice has a title and a point
(`noticeReady`, `src/lib/order-notice.ts`). The word "PROVISIONAL" is not
shown to buyers; the API's answer says `provisional: true` and the code and
these documents mark it.

### 3. The draft (P-110-1, PROVISIONAL, for the founder to replace)

English:

1. You are buying from {sellers}. Each shop sells its own goods and is
   responsible for them. MarkX connects you with the shop: it does not sell
   the goods and never holds your money.
2. You pay the shop when you receive your order, in the way you chose. Do
   not pay anyone before the goods are in front of you.
3. Check the goods before you pay: that they are what you ordered, that
   they work and that nothing is damaged. Give your handover code only
   after you have checked them. If something is wrong, do not pay and do
   not give the code.
4. Signed in: If there is a problem after you receive the goods, report it
   from your order page within {hours} hours. MarkX staff look at it with
   the shop.
   Guest: As a guest you cannot report a problem on MarkX after the goods
   are handed over, so check everything at the door. Until the shop
   answers, you can cancel from your order page; once it confirms, its
   phone number is shown there.

Amharic (for the native editor's check): exactly as in `notice.py`.

### 4. Tests

- `tests/api/test_d110_order_notice.py` (9): both checkouts, both
  languages, the shops' legal names (two shops joined with "and" / "እና"),
  the problem window following its setting, the guest's own last point,
  Amharic by default, the same keys and placeholders in both languages, a
  legal name with braces. **On `b6f0429` all 9 fail** (the review step has
  no notice; the module does not exist): "Tests executed", 26 November 2026.
- `apps/web/src/lib/order-notice.test.ts` (2): the points shown, and "Place
  order" offered only with a notice. It cannot load on `b6f0429` (the
  module is new).
- The browser journeys: the buyer journey and the guest journey now check
  the notice's four points before "Place order".
- **No existing test or check was changed or weakened.** `quote_out` takes
  the database, the language and whether the buyer is a guest; its only two
  callers are the two quote routes.

### 5. R17-1, the review's DEFECT, not fixed here (the task said read-only)

The production nginx (`infra/production/nginx/templates/markx.conf.template`,
the location "The five routes that take a file") lets only five upload
routes send more than 1 MB (`client_max_body_size 1m` in `nginx.conf`). The
two upload routes added by pull requests #14 and #15, a shop's logo
(`POST /api/v1/seller/{id}/store/logo`) and a gate photo
(`POST /api/v1/me/addresses/{id}/gate-photo`), are not in it, so behind
nginx a file over about 1 MB is refused with 413 before the API sees it,
while the API accepts 8 MB. The phone usually shrinks a photo first (S-06),
but sends the original when it cannot. No test runs uploads through nginx.
**Suggested fix:** add `me/addresses/[^/]+/gate-photo` and
`seller/[^/]+/store/logo` to that location's pattern and say "seven". The
founder decides when; it is a one-line change.

### 5a. The pull request

**#18**, every check passed on `dafbdd9` (CI #195, Browser journeys #71);
merged as **`9ce3c8d`**, a normal merge pinned to `dafbdd9`, on the
founder's approval given in the task; main passed CI #196 and Browser
journeys #72. This paragraph was added on the branch after the merge.

### 6. PROVISIONAL values

| Id | Value | Why |
| --- | --- | --- |
| P-110-1 | The notice's words (section 3), in English and Amharic | The founder has not written C-27; a plain draft keeps checkout honest until then |
| P-110-2 | The notice is shown, not recorded: the order does not store which `VERSION` the buyer saw | Recording it needs a migration and the founder's view on whether it is needed legally (F-30) |

## D-111 Ready to launch on the Google Cloud server: Google Cloud Storage without keys, R17-1, the bot check off, 35-234-81-91.sslip.io, one launch script

2 December 2026. Branch `claude/inspiring-hopper-lypzhp`, from `main` at
`9ce3c8d` (the merge of pull request #18) with the complete history; the
final documentation lines of `4ed72c4` (and `b13edd4`, which it builds on)
merged in first. **No migration. Nothing deployed: no server was reached,
no account, bucket, certificate or paid resource was made; everything was
tested with stand-ins.**

### 0. The task, and the server it is for

The founder's Google Cloud server exists: project
`project-4a51597a-225e-4707-8f3`, zone `europe-west3-a`, `markx-server`
(e2-small: 2 GB of memory and 4 GB of swap, Ubuntu 24.04, Docker 29 with
Compose, the Google Cloud command-line tools), fixed address 35.234.81.91,
ports 80 and 443 open. Its own service account can read and write
`gs://markx-files-284929371615` and can only add to and read
`gs://markx-backups-284929371615`, which keeps every file for 44 days. These
are the founder's facts; nothing in this session could reach the server.
Five items: Google Cloud Storage for files and backups (1), R17-1 (2), the
bot check off (3), the launch without a domain (4), one launch script (5).

### 1. Google Cloud Storage, as the server's own account, with no key

- **`markx/core/gcs.py`**: Google's documented JSON API over urllib3
  (installed for boto3 already, now declared), not Google's own library:
  the access token comes ONLY from the Compute Engine metadata server
  (`http://169.254.169.254`, answered only with `Metadata-Flavor: Google`,
  which is checked), kept until five minutes before it runs out and renewed
  once on a 401. No fallback to Google's credential search (key files,
  gcloud's), as for S3 (AGENTS.md 2). Uploads carry their MD5 (Google
  checks it); downloads are checked against `x-goog-hash`; files on disk go
  up in resumable pieces (a lost piece is sent again from where Google got
  to). Errors carry the HTTP status and Google's reason word only, never a
  token, an upload session's address, a bucket or an object name.
- **Files** (`MARKX_FILE_STORAGE_PROVIDER=gcs`, `GCSObjectStore`): the same
  rules as the S3 store (checked keys, pictures only, the size limit, the
  MD5). A key is refused for `gcs`; on staging and production only Google's
  own storage and metadata addresses are accepted. Readiness and the watch
  (the private bucket must refuse anonymous readers) ask the Google stores
  as they ask S3 ones. Provider links (`signed_url`) are not made: they
  need a key, and no MarkX feature gives one to a browser.
- **Still two buckets (blueprint F.6), so the server needs a third.** The
  settings refuse one bucket for documents and public pictures, and the
  founder ruled out weakening any other check. The server has one files
  bucket. **Decision (engineering, for the founder to confirm, P-111-2):**
  documents in `markx-files-284929371615`; pictures in a NEW public bucket,
  `markx-pictures-284929371615` by default, served by Google itself from
  `https://markx-pictures-284929371615.storage.googleapis.com`: a cookieless
  host of its own, which the picture-address check accepts, with no CDN,
  no media route and no second certificate name. The launch script stops
  before changing anything if it does not answer, printing the three
  commands that make it (docs/DEPLOYMENT.md). Whether the project allows a
  public bucket is UNKNOWN until tried (an organisation policy can forbid
  it; then F-15 needs another way).
- **Backups** (`MARKX_BACKUP_DESTINATION=gcs`, `MARKX_BACKUP_SOURCE_PROVIDER=gcs`,
  `GCSDestination`, `GCSBucketSource`): no key either; Google counts as
  off-server. **The founder's rule: the bucket's retention policy of at
  least `MARKX_BACKUP_OBJECT_LOCK_MIN_DAYS` (30) stands in for S3's object
  lock, and a bucket without one is still refused.** The policy is read
  from the bucket's settings when the account may read them (LOCKED or
  UNLOCKED), otherwise from an object Google keeps (its
  `retentionExpirationTime` less its `timeCreated`; an empty bucket gets a
  few bytes under `checks/`, kept like a backup, which retention never
  touches). Also refused, as on S3: a public bucket, a policy shorter than
  the minimum. **New for Google, because one account does everything and
  the separate-key rule cannot apply:** before every set Google is asked
  (`iam/testPermissions`) that the account cannot delete from the bucket
  (D-096: the server never holds that right) and, while the policy may be
  unlocked, cannot change the bucket or its access rules (either could lift
  the policy first); and that it can add, read and list. The facts say the
  account can only add and read, which passes.
- **Nothing is ever written over.** Every upload asks Google never to
  replace an object (`ifGenerationMatch=0`). Google keeps each object for
  the policy's period from when it was written and cannot keep one longer,
  so S3's "lengthen a reused blob's lock" cannot exist: a file whose copy
  would be kept less than the minimum from now goes up again (with 44 and
  30 days, at most every 14 days). Under Google the blob's name carries the
  period it was made in (`crypto.blob_id(..., salt)`), equal files still
  share one copy within a period, and a name taken by an upload the server
  never proved, or by a copy no longer kept long enough (a policy shortened
  since), is passed over. The S3 path is unchanged.
- **Restoring from Google** uses the same token: a recovery machine on
  Google Cloud with read access to the bucket works; one outside Google
  does not yet (NOT BUILT; F-32).

### 2. R17-1: a shop's logo and a buyer's gate photo through nginx

The site template's upload location (the only one above 1 MB: 21 MB, the
largest file MarkX stores, 20 MB, plus the form's bytes) now lists all
seven upload routes, with `seller/{id}/store/logo` and
`me/addresses/{id}/gate-photo`: "the same size limit MarkX allows" as every
other upload. `tests/deployment/test_proxy_upload_routes.py` reads every
upload route from the API's own description and fails if one is missing
there (on the old template it names exactly these two). The rehearsal sends
5 MB to both through nginx (the API's own JSON error answers, not nginx's
413) and 25 MB (refused at the proxy).

### 3. The bot check off, one setting (PROVISIONAL P-111-1)

- `MARKX_BOT_CHECK_PROVIDER=off`, set once in `compose.env`, which the
  production Compose file gives to the API, the worker, the migration step
  and the web app: the pages and the API can never disagree. **A value in
  `api.env` is no longer used** (the example moved); left out of
  `compose.env`, the API falls back to the fake, which a real server refuses
  to start with, naming the setting.
- Off: a real server starts without Turnstile's keys; every sign-in code and
  guest order passes (`OffBotCheck`; the rate limits and the guests' limits
  still apply); the web app shows no widget and needs no site key. **Said
  loudly, in English and Amharic:** at every start of the API, the worker,
  preflight and the web server; on the staff Operations page (a new
  `notices` list in `/admin/ops/status`, `bot_check_off`; both copies of the
  API description regenerated with the web app's change, D-061); and by
  `deploy.sh status` and `check`.
- **When it is not off, nothing changed:** the fake and Cloudflare's test
  keys are refused on staging and production, and a typing mistake is
  refused, never read as off.

### 4. No domain: 35-234-81-91.sslip.io, with a real certificate

- sslip.io's name servers answer `<a-b-c-d>.sslip.io` with the address in
  the name (checked in sslip.io's own source code; this session cannot
  resolve outside names). The launch script derives the name from the
  server's IP (Google's metadata server) and checks that it resolves there
  before asking Let's Encrypt.
- Nothing refused it, and tests now prove it: the API's production settings
  exactly as the launch writes them; the web app's start-up check;
  `deploy.sh`'s certificate checks for the name (and refusal of another
  sslip.io name); the Telegram webhook at the name; the picture address on
  Google's host.
- **The certificate step:** `MARKX_ACME_EMAIL=none` registers with Let's
  Encrypt without an email address (P-111-5; MarkX's own watch and
  `certificate check` warn before expiry; an empty or example value is still
  refused). `certificate issue` now passes `--keep-until-expiring`: a
  re-run never orders a certificate that is not due (Let's Encrypt allows
  five identical certificates a week).
- **Risks, said plainly:** sslip.io is not on the Public Suffix List
  (checked in the list's repository), so (a) Let's Encrypt counts every
  sslip.io name against one weekly limit (sslip.io's README thanks Let's
  Encrypt for raising its limits; whether a certificate is issued on the day
  is UNKNOWN: if not, the launch keeps the temporary certificate, says so,
  and a later run tries again), and (b) another sslip.io site can set
  cookies, scoped to `sslip.io`, that browsers send to MarkX's address.
  MarkX's cookies do not use the `__Host-` prefix that would make browsers
  refuse such cookies; session fixation through a planted cookie is
  possible in principle. Not changed here (it is not one of the five items
  and touches every sign-in path); F-33 asks the founder.

### 5. One launch script: `infra/production/launch.sh`

The command (docs/DEPLOYMENT.md, "Launching on the Google Cloud server"):
`sudo bash -c 'test -d /opt/markx/.git || git clone --quiet --branch main https://github.com/shumetmamo21-cyber/markx-marketplace.git /opt/markx; /opt/markx/infra/production/launch.sh'`
(the repository is public: no credential). It takes the code from main and
runs that copy of itself; checks the server, the root-only token file
(`/etc/markx/secrets/telegram-bot-token`: owner root, mode 600, folder 700,
a token's shape; never printed), the address, that the machine's access
scopes allow writing to Cloud Storage (Google's default for a new machine
is read-only), and that all three buckets answer its account; makes MarkX's
own secrets and every settings file once, never overwriting a value (only
the bot token follows its file); makes the backup keys, keeping the
RECOVERY key in `/root/markx-recovery/` (never in `/etc/markx`) and
reminding in every summary until it is moved off the server (F-19);
installs certbot when missing; deploys with a temporary certificate
(`deploy.sh deploy`), gets the real one and installs the renewal and watch
timers; asks Telegram for the bot's username before the start and
registers the webhook after it (`python -m markx.ops.telegram_setup`, in
the API's container, so the token stays there; Telegram sign-in on, SMS
off, as SI-1); runs the checks; prints a short summary in English and
Amharic. The log is `/var/log/markx/launch-<time>.log` (root only).
**Safe to run again; it never prints a secret.** Settings that exist only
for the rehearsal's stand-ins are refused on a real run.

**Memory for an e2-small (P-111-4):** PostgreSQL 512 MB, API 512 MB (two
processes), worker 352 MB, web 288 MB, proxy 64 MB, backup 256 MB: 1,984 MB
for the long-running services; the migration step 384 MB. With 4 GB of
swap a peak swaps instead of failing. Measured idle in the rehearsal (the
numbers are in DEVELOPMENT_STATUS); under real load: UNKNOWN.

**Every new message is in English and Amharic** (the founder's rule): the
launch's steps, stops and summary (every line of the summary is said again
in Amharic); the settings checks' new refusals (the English, then " / " and
the Amharic, as the bot check's warning); the Telegram setup's results;
`deploy.sh`'s banner and its changed ACME email refusal; the API's and the
web server's start-up warning; the staff page's notice. Tests check each.
Two kinds of line stay in English, as before: log lines for engineers (the
Google store logs the S3 store's own texts) and the rehearsal's PASS and
FAIL lines (test output).

### 6. What this changes in earlier decisions, said plainly

- D-085, D-091: a real server may now run without a bot check, by the one
  explicit setting; the fake is still refused.
- D-090, D-094, D-096: a third provider, `gcs`, for files and backups. On
  Google the "own key" rules cannot apply (no key exists); D-096's purpose
  (the server cannot destroy a backup) is checked with Google instead, and
  the retention policy stands in for the object lock, as the founder decided.
- D-103: `certificate issue` keeps a certificate that is not due, and takes
  `MARKX_ACME_EMAIL=none`.
- `MARKX_BOT_CHECK_PROVIDER` moved from `api.env` to `compose.env`.

### 7. PROVISIONAL values (THE FOUNDER MUST CONFIRM OR CHANGE THEM BEFORE MARKX GOES LIVE)

| Id | Value | Why |
| --- | --- | --- |
| P-111-1 | The bot check OFF at launch (`MARKX_BOT_CHECK_PROVIDER=off`) | The founder's decision, marked PROVISIONAL as asked; robots meet only the rate limits |
| P-111-2 | A third, public bucket for pictures, `markx-pictures-284929371615`, served by Google | Keeps documents and public pictures apart (F.6) without weakening the check; needs the founder's approval and a small storage cost |
| P-111-3 | On the server, `MARKX_BACKUP_RETENTION_DAYS=0` (keep every set) and `_MIN_SETS=30` | The server cannot delete anyway; the most cautious value until F-20 |
| P-111-4 | The memory limits above, for an e2-small | Measured idle only |
| P-111-5 | `MARKX_ACME_EMAIL=none` | No address was given; MarkX warns before expiry itself |

### 8. Not built, and what remains risky

- Nothing ran on the real server. Google's real API, the real metadata
  server, Let's Encrypt and Telegram were played by stand-ins
  (`apps/api/tests/standins/`), written from their documentation; the
  open-source Google emulator was tried first and cannot keep a retention
  policy or permissions, so it could not test the founder's rule.
- A restore from Google on a machine outside Google (F-32). No command for
  the first staff account on a real server (the SETUP.md snippet works in
  the API's container). The `__Host-` cookie prefix (F-33).
- The Bot API calls (`getMe`, `setWebhook`, `getWebhookInfo`) were written
  without reaching Telegram's documentation from here.

### 9. Tests

Full results: DEVELOPMENT_STATUS, "Tests executed", 2 December 2026.

- **98 new API tests in eight files, 9 new web tests:** Google's files (30)
  and backups (32: a whole set made and restored, every refusal) against a
  stand-in for Google's JSON API and metadata server
  (`tests/standins/gcs.py`); the bot check's switch (8, and 9 in the web
  app); `deploy.sh` (2); the Telegram setup (8) against a stand-in for the
  Bot API; the launch script piece by piece (12); the launch's address (4);
  the proxy's upload routes (2). **Every one fails, or cannot load, on the
  old code.** No existing test or check was changed or weakened.
- **The whole suite** on this branch: 2,347 passed, 0 failed, 0 skipped
  (on `main` before any change: 2,249 passed; the difference is the 98 new
  tests).
- **The production rehearsal:** 161 passed, 0 failed, among them R17-1's
  uploads (4) and the launch script run twice with stand-ins (19).
- **Pull request #19:** its first runs (CI #197, Browser journeys #73)
  passed every job but the secret scan, which rightly found a made-up
  webhook secret in `test_sslip_launch.py` not labelled as such in the value
  itself (D-097). The value was relabelled in the commit that brought it and
  this branch's own five commits were rewritten once, before any review;
  no scan rule was changed (DEVELOPMENT_STATUS has the old and new commit
  names). On the rewritten head, CI #198's secret scan passed, and the npm
  audit failed on an advisory published in between: GHSA-ghv9-86vm-4v8m,
  critical, `cross-spawn` before 7.1.0 (Windows only), reached only
  through eslint, a development tool. **Fixed by `cross-spawn` 7.1.2 in
  `apps/web/package-lock.json`** (inside eslint's own range; its published
  code read first); the audit gate passes. The gate's note that the
  `picomatch` exception is no longer found was left alone: no fixed
  version exists and the reason is UNKNOWN; the entry expires on 31
  December 2026. **The final runs (recorded by D-112's session, from
  GitHub):** on the pull request's last commit `c617bf6`, CI #199 and
  Browser journeys #75 passed; it was merged as `a6c8e07` (a normal merge,
  2 December 2026); `main` passed CI #200 and Browser journeys #76 on it.
  CI #198 (whose npm audit had failed) and Browser journeys #74, on
  `5b67dbf`, ended "cancelled": the push of `dd0952b` and `c617bf6`
  replaced them (both workflows cancel a pull request's older run).

## D-112 Three fixes from the first launch on markx-server: the certificate's deploy hook, the API's start-up on a small server, the code's file permissions

**Fills a gap in** blueprint F.13 and P1 (the deployment). **Accepted.**
2 December 2026, branch `claude/markx-launch-fixes-yzooxx`, from `main` at
`a6c8e07` (the merge of pull request #19, D-111) with the complete history.
**No migration. Nothing deployed: no server was reached; no account,
certificate or paid resource was made.**

### 1. What happened on markx-server on 2 December 2026

As reported to this session by the founder (this session did not see the
server; anything not listed here is UNKNOWN to it):

- **The certificate.** certbot refused `deploy.sh`'s deploy hook when it
  checked its arguments: "Unable to find deploy-hook command
  MARKX_COMPOSE_ENV=... in the PATH". The real certificate was obtained only
  through a temporary wrapper that adds `--disable-hook-validation`
  (`MARKX_CERTBOT_COMMAND=/usr/local/sbin/markx-certbot`).
- **The API's start-up.** With `--workers=2`, uvicorn 0.54's worker health
  check (5 seconds) killed every worker, because importing the app takes
  about 7 seconds on the server's one processor. The server now runs
  `MARKX_API_WORKERS=1`.
- **File permissions.** The code had been cloned with a strict umask, and
  the API's container could not read its own files.

### 2. The deploy hook starts with `env`

certbot (`certbot/_internal/hooks.py`, `validate_hook`) takes a hook's first
word and refuses the hook unless that word is a program on the PATH. The
hook began with an assignment, `MARKX_COMPOSE_ENV=/etc/markx/compose.env
/opt/markx/infra/production/deploy.sh certificate install-renewed`, which
a shell runs but certbot does not accept. It is now
`env MARKX_COMPOSE_ENV=... .../deploy.sh certificate install-renewed`:
`env` is a program on every PATH, and it sets the variable for deploy.sh
exactly as before. The one function, `deploy_hook`, gives the same hook to
`certificate issue` (`certbot certonly`) and `certificate renew`
(`certbot renew`). certbot checks a hook only when it is given on the
command line; a renewal that certbot starts by itself reads the hook saved
with the certificate and runs it through a shell, where both forms work.

**After this is merged, on the server:** the wrapper and
`MARKX_CERTBOT_COMMAND` are no longer needed. Where that setting was put on
the server is UNKNOWN to this session; `launch.sh` refuses it on a real run,
so the next launch run stops until it is unset.

### 3. One API process below 4 GB; 60 seconds for the health check

- The production Compose file runs **one** API process unless
  `compose.env` says otherwise (`--workers=${MARKX_API_WORKERS:-1}`, was 2).
  One uvicorn process has no parent process and no health check at all.
- `launch.sh` writes `MARKX_API_WORKERS` from the server's memory
  (`api_workers`, from `MemTotal` in `/proc/meminfo`): **1 below 4 GiB, 2
  from 4 GiB**. A machine sold as 4 GB usually reports a little less, and so
  gets one; that is the safe side. A value already in `compose.env` is kept
  (it is "made once, never overwritten", as every setting); markx-server's
  `1` stays.
- With more than one process, each now has **60 seconds** to answer
  uvicorn's health check (`--timeout-worker-healthcheck=${MARKX_API_WORKER_HEALTHCHECK_SECONDS:-60}`,
  PROVISIONAL P-112-1). uvicorn 0.54 (`supervisors/multiprocess.py`) pings
  each process every half second; one that does not answer in time is
  killed and started again, and a restart (SIGHUP) waits the same time for
  the new process. The cost of 60: a process that hangs is replaced after
  a minute instead of 5 seconds. The Compose healthcheck (`/healthz/ready`
  every 15 seconds) is unchanged.

**Why the processes were killed** (from uvicorn's code): the thread in each
process that answers the ping needs the interpreter lock, which an import
holds for long stretches when the processor is busy. The exact share of
each cause on markx-server (one processor, two processes importing at
once) is UNKNOWN; the slow-start test reproduces the effect with an app
whose import holds the lock for 12 seconds.

### 4. The code is readable whatever the umask

- **The API image** (`apps/api/Dockerfile`): after the code is copied in,
  `chmod -R u=rwX,go=rX /app` in the build stage. `COPY` keeps each file's
  mode from the checkout, so with umask 077 the files were 600 and owned by
  root, and the app runs as uid 999.
- **The web image** (`apps/web/Dockerfile`): the same problem (checked: the
  old image built from such a checkout stops with `EACCES` on
  `/app/deploy/start.mjs`). After the build, `chmod -R u=rwX,go=rX` on
  what the runtime takes (`.next/standalone`, `.next/static`, `deploy`), in
  the build stage so the image gains no layer; the two start scripts now
  come from the build stage. Next's own output was group-writable (664);
  now it is not.
- **`launch.sh`** (`code_readable_by_all`, in `take_the_code`): every run
  gives the checkout `u+rwX,go+rX,go-w`. The images are not the only
  readers: PostgreSQL's first-start script, nginx's configuration and the
  backup's `bootstrap.sh` are bind-mounted from the checkout and read by
  the containers' own users. The script already cloned with umask 022, but
  the documented one-line command clones *before* the script runs, with
  whatever umask root has.

### 5. A development dependency: certbot

`certbot` (5.10.0 in `uv.lock`) joins the API's development tools so that a
test runs certbot's own argument checks and its own hook runner, never a
stand-in. It is not in the image (`--no-dev`); `pip-audit` found no known
vulnerability. Which certbot version markx-server runs is UNKNOWN; the
check that refused the hook (`validate_hook`) is the same in the installed
version.

### 6. PROVISIONAL value (THE FOUNDER MUST CONFIRM OR CHANGE IT BEFORE MARKX GOES LIVE)

| Id | Value | Why |
| --- | --- | --- |
| P-112-1 | 60 seconds for uvicorn's worker health check (`MARKX_API_WORKER_HEALTHCHECK_SECONDS`) | Several times the measured 7-second import on one processor; a hung process is replaced after a minute |

### 7. Tests

Full results: DEVELOPMENT_STATUS, "Tests executed", 2 December 2026 (D-112).
`tests/deployment/test_d112_launch_fixes.py`, 13 tests (one needs root),
**each failing on the old code**: the real certbot accepts deploy.sh's hook
for `certificate issue` and `certificate renew` and refused the old one with
the server's own message; certbot's own runner runs the hook and the
certificate is installed, with `MARKX_COMPOSE_ENV` carried by the hook
alone; the Compose file's own API command, with two processes, survives a
12-second import (on the old file every process "died", again and again);
the memory rule; a checkout cloned with umask 077 is made readable. CI's
Containers job now builds both images from a checkout readable by its
owner only and checks that their users read every file and write none; the
rehearsal's launch now starts from a checkout cloned with umask 077.

## D-113 White and green, a photo for every product, no empty sub-city (the founder's request, part 1 of 4)

**Replaces** blueprint I.3's colour table and its colour rule, and answers
blueprint question 42 ("Does the founder approve the visual identity in
section I.3?") for colour: the founder's colours are white and green. The
rest of I.3 (the wordmark, type, card shape, the tibeb line, voice) is
unchanged. The blueprint file itself is left as it was, as AGENTS.md
requires; this entry is the record. Also **supersedes**, for colour only,
the design-token line of an earlier entry ("Ink, Paper, Adey, Highland
(verified and protected only) ..."). **Fills a gap in** C.4 (the catalogue)
and D.13 (delivery areas). **Accepted.** 3 December 2026, branch
`claude/pensive-feynman-mpckin`, from `main` at `eeef545` (the merge of pull
request #20, D-112) with the complete history. **One migration, 0025,
forward-only: it adds a check and changes or deletes no data. Nothing
deployed: no server was reached; no account or paid resource was made.**

### 1. What the founder asked (3 December 2026)

1. "The founder's colours are white and green. Make the whole website white
   and green instead of the current yellow and dark accents. Every positive
   action button must be green ... and every success message too. Keep red
   only for danger and errors. The accessibility check must still pass on
   every page, in English and Amharic."
2. "A buyer must always see a photo." A product is approved and shown only
   with at least one photo; staff add, reorder and remove photos from the
   admin product page on a phone; a seller's suggestion includes at least
   one photo; photos in search, the product page, the cart, checkout,
   orders, and Telegram messages where a picture fits; products already
   approved without a photo stay approved but are hidden, and staff see a
   list of them.
3. "A sub-city with no neighbourhoods must not appear as an empty heading
   in any area list."

### 2. White and green

The palette, defined once in `apps/web/src/app/globals.css` (the Tailwind
theme) and once in `apps/web/src/lib/theme.ts` for code that draws (share
cards, the price-history chart, the browser bar's colour); a test keeps the
two equal. The exact shades are PROVISIONAL (P-113-1).

| Name | Code | Use | Contrast (WCAG 2) |
| --- | --- | --- | --- |
| Ink | `#10251C` | Words: a green-black | 16.1 to 1 on white, 14.3 on Mint |
| Paper and Card | `#FFFFFF` | The page, cards and fields | |
| Highland | `#11694E` | **Every positive action**, links, chosen chips, every success message | White on Highland 6.7 to 1; Highland on white 6.7, on Mint 5.9 |
| Pine | `#0B4F3A` | Darker green: hover, the focus ring, the footer, the shop's and staff's bars | White on Pine 9.6 to 1; Pine on Mint 8.5 |
| Mint | `#E7F4EE` | Light green: notes, badges, highlighted panels | |
| Clay | `#B93A26` | **Danger and errors only** | White on Clay 5.7 to 1; Clay on white 5.7, on Mint 5.0 |
| Slate | `#4F5F57` | Quieter words | 6.8 to 1 on white, 6.0 on Mint |
| Line | `#D3E3DA` | Borders and dividers | |

- **Adey yellow (`#F5B700`) is gone**, and so are the dark (Ink) buttons,
  chips and bars. The tibeb line is now drawn in the two greens and white.
- **Every positive action is a solid green button with white words**:
  Place order, Order again, Add to cart, Accept, Approve, Confirm, Save,
  Continue, Send, Sign in and every other "go" button, on the shop, the
  seller pages and the staff desk. Secondary buttons are white with a green
  border. Every success message is green.
- **Red (Clay) is kept for danger and errors only**: error messages, and
  the buttons that take something away or say something went wrong. Which
  actions count as danger is PROVISIONAL (P-113-2).
- **The blueprint's colour rule no longer holds.** "Highland green means
  protected or verified and nothing else" cannot stand when green is every
  positive action. A shop's verification is still said in words ("Level 2")
  next to its name, never by colour alone (I.2), so nothing is lost. "Green,
  yellow and red are never used together as a flag" can no longer happen:
  there is no yellow.

### 3. A buyer always sees a photo

**The rule** (one module, `markx/catalog/visibility.py`): a product is
**approved** only with at least one catalogue picture that is being
prepared or ready, and it is **shown to buyers** only when it is approved
**and** has at least one catalogue picture that is ready (rendered by the
worker, D-062). Approving counts a picture still being prepared, so staff
can upload and approve at once; the product appears a few seconds later,
when the worker has rendered it (PROVISIONAL P-113-3).

- **Refused twice.** The service refuses an approval without a photo
  (`409 product_photo_required`, "A product is approved only with at least
  one photo. Add a photo first."), and so does the database: migration
  **0025** adds the trigger `trg_products_approved_with_photo` (constraint
  name `products_approved_with_photo`, "a product is approved only with a
  photo"). It checks only the moment a product *becomes* approved, so a
  product approved earlier is never refused or changed. A new product has
  no photo, so staff now always create a product as a draft, add its
  photos, then approve it; asking to create one already approved is refused
  with the same code.
- **Hidden everywhere a buyer looks** while it has no ready photo, through
  the one rule: the product page, its offers, pictures, reviews and price
  history (404 `product_not_found`), search, categories and the search
  index, a store's price list, the cart (the line shows the problem
  `product_not_available`), adding to the cart (404 `offer_not_found`),
  checkout, "order again", reports against it (404
  `report_target_not_found`) and the staff dashboard's count of live
  listings.
- **Products approved before this rule** keep their status: nothing is
  changed or deleted. They are hidden until a photo is ready. Staff see
  them in a list: `GET /admin/catalog/products?missing_photo=true`, the
  "Approved, no photo" tab on the staff's product list, and a red notice on
  the product's own page ("Approved, but hidden from buyers: it has no
  ready photo. Add one to show it again."). Taking down the last photo of
  an approved product hides it the same way; adding one shows it again.
- **Staff product data** now carries `photo_count` (ready catalogue
  pictures) and `shown_to_buyers`, on the list and on each product.

### 4. Staff manage a product's photos on a phone

On the staff product page (`/admin/products/{id}`), first of all:

- **Add** a photo (shrunk on the phone first, S-06). Without a position it
  now goes after the others (it used to go first by default).
- **Move** each photo up or down. `PUT /admin/catalog/products/{id}/images/order`
  takes every catalogue picture not removed, each once, in the new order
  (else `422 image_order_invalid`), and is written to the audit log
  (`product_image.reorder`, before and after). The first photo is the one
  buyers see on cards, in the cart and in orders.
- **Take one down**, with a reason (the existing AD-03 action).
- **Approve** on the same page, with "Add at least one photo before
  approving." until there is one.

Only catalogue curators may reorder (the same people who add pictures); a
seller cannot. The staff "new product" form now saves a draft and leads to
this page ("It is saved as a draft. Add its photos on the next page, then
approve it."). The proposals queue shows each suggestion's photo count with
a link to its page.

### 5. A seller's suggestion brings at least one photo

`POST /seller/{seller_id}/product-proposals` now takes a form with two
parts: `product`, the same fields as before as JSON, and `photos`, one file
each. At least one photo (`422 photo_required`, "Add at least one photo of
the product to your suggestion."), at most as many as a product may have
(`images.max_catalogue_per_product`, 12 today; `409 too_many_images`). Each
photo is checked and cleaned like any other upload (D-062); a refusal
creates nothing. The photos become the product's catalogue pictures in the
order sent, which staff may reorder, replace or remove before approving.
The seller's phone shrinks every photo before sending (`withShrunkPhotos`).

The production proxy lets a file through only on the routes that take one:
`product-proposals` joins that list (nginx `client_max_body_size 21m`), the
rehearsal sends a file to it, and `tests/deployment/test_proxy_upload_routes.py`
now finds eight upload routes.

### 6. Photos wherever a buyer looks

The product's first ready photo is now shown in search results and
categories (as before), on the product page (as before, in staff's order),
**beside each line of a store's price list, in the cart, at checkout, on
the buyer's order page, the tracking page and the shop's order page**. The
API gives it as `thumb_url` (the small rendition, within 320 px and 30 KB)
on `PriceListItemOut`, `CartItemOut` and `OrderItemOut`. An old order's
product with no photo today simply shows none. In lite mode (C-12, D-107)
the small pictures beside list lines are left out, as lite mode leaves out
card pictures, and the product page still shows one small picture
(PROVISIONAL P-113-4).

### 7. Telegram: the product's photo where it fits

A Telegram message about one order (every template beginning `order.`
whose details name a seller order) carries the first ordered product's
main photo. The Bot API sender sends it as `sendPhoto` with the message's
words as the caption, only when the photo is an `https://` link Telegram
can fetch and the words fit a caption (1,024 characters); otherwise, and
once more if Telegram refuses the photo request (400, certainly not sent),
the same words go as plain text (`sendMessage`). The buttons are the same
either way. Rules: PROVISIONAL P-113-5. **Whether Telegram accepts
MarkX's WebP pictures by link is UNKNOWN** until it is tried with the
founder's bot; the fallback keeps the message either way. As before, this
has only been run against stand-ins: no bot exists and nothing was sent to
Telegram.

### 8. No empty sub-city

- The public list of areas (`GET /delivery/zones`) leaves out a sub-city
  with no active neighbourhood: no address can be in it.
- Every area list on the site goes through one function, `zonesWithAreas`
  (`apps/web/src/lib/zones.ts`): checkout, guest checkout, the account's
  addresses, search's "delivers to" filter and the product page's delivery
  estimate. It keeps only active sub-cities with at least one active
  neighbourhood, so a picker is right whatever list it is given.
- Staff still see every sub-city on the delivery page; one with no active
  neighbourhood says so in red: "No neighbourhoods yet: buyers do not see
  this sub-city until one is added."

### 9. Demo data

`scripts/seed_demo.py` draws a simple picture of each demo phone (a white
square with the phone in its colour), creates each product as a draft,
uploads its picture through the staff API and then approves it, and runs
the worker so the pictures are ready. Every demo product is therefore shown,
and the browser journeys and the backup drill see real pictures.

### 10. PROVISIONAL values (THE FOUNDER MUST CONFIRM OR CHANGE THEM BEFORE MARKX GOES LIVE)

| Id | Value | Why |
| --- | --- | --- |
| P-113-1 | The exact shades in the table in section 2 (green `#11694E`, darker green `#0B4F3A`, light green `#E7F4EE`, green-black words `#10251C`, red `#B93A26`) | The founder said "white and green" and named no shade. The green is the blueprint's own Highland; every pairing used for words passes WCAG AA (4.5 to 1) |
| P-113-2 | Red (danger) buttons: reject a shop's application, archive a product, revoke an invitation, take a listing down, take a picture down, suspend a shop, switch a staff member off, decline an order, report a failed delivery, report a problem with an order, cancel an order (as a guest), disconnect Telegram. Every other action is green | "Keep red only for danger and errors": these take something away or say something went wrong |
| P-113-3 | A photo still being prepared counts for approval; buyers see the product when the photo is ready | Staff can upload and approve in one visit; a buyer still never sees a product without a photo |
| P-113-4 | Lite mode leaves out the small pictures beside list lines (cart, checkout, orders, a store's price list); the product page still shows one small picture | Lite mode is the buyer's own choice to save data (C-12, D-107) |
| P-113-5 | Telegram: a photo only for messages about one order, only by an `https://` link, only when the words fit a 1,024-character caption; text alone otherwise or if Telegram refuses | Telegram's own limits; the message must never be lost for a picture |
| P-113-6 | A new photo goes after the others; positions 0 to 100; a suggestion brings at most as many photos as a product may have (12 today) within the proxy's 21 MB per request (each photo is shrunk on the phone first) | Staff choose the first photo by moving it; the proxy limit already existed |

### 11. Tests

Full results: DEVELOPMENT_STATUS, "Tests executed", 3 December 2026 (D-113).

- **New, each failing on the old code (`eeef545`) and passing on the new:**
  `tests/api/test_d113_photos_and_areas.py`, 9 tests: approval needs a
  photo and buyers see the product only once it is ready; the database
  refuses an approval without a photo and keeps older approvals; an
  approved product without a ready photo is hidden from the product page,
  its offers, pictures, price history and reviews, search, categories, a
  store, the cart, adding to the cart and reports, is listed for staff, and
  comes back with a photo; staff reorder photos (the first is the card's,
  wrong lists refused, logged, sellers refused); a suggestion needs a photo
  (none, JSON alone or too many refused, nothing created); the cart, orders
  and a store's price list carry the first photo; a Telegram order message
  carries the product's photo; the Bot API sends a photo and falls back to
  text; a sub-city with no neighbourhood is never in the public list. Web
  unit tests: `src/lib/theme.test.ts` (4: the palette, contrast, no yellow
  or dark accent anywhere, every solid button green or red),
  `src/lib/zones.test.ts` (1) and `src/lib/photo-order.test.ts` (2).
- **A new browser journey**, `e2e/every-page-a11y.mjs` (in
  `.github/workflows/journeys.yml`): every page of the site in English and
  Amharic, as a visitor, a buyer, a shop and staff (128 page views), each
  checked with axe (WCAG 2.1 A and AA, contrast included) and for the
  colours: no yellow anywhere, and every visible button green, white or red.
- **Two journeys follow the new rule**: `setup-and-account.mjs` (staff
  create a product as a draft, see "Add at least one photo before
  approving.", upload a photo, approve, and the product page shows it; the
  shop's suggestion is sent with a photo) and `admin-queues.mjs` (the
  suggestion it reviews is sent with a photo).
- **Tests changed because the rule changed, none weakened:**
  `tests/factories.py` (`make_product` gives a product a ready photo before
  approving it; new helpers to add a photo, send a suggestion with a photo
  and render pictures); `test_catalog.py` (approval without a photo is now
  refused, then succeeds with one; products created "approved" in passing
  are created as drafts; the audit test finds the right product's approval);
  `test_pictures.py` (the photo a product was approved with is set aside
  where a test counts its own pictures; the limit test allows one more for
  it; the card test now also checks that the card shows that photo, that
  each take-down moves the card to the next, and that with no photo left
  the product leaves search); `test_offers.py` and `test_staff_conflict.py`
  (suggestions are sent with a photo; the offer is shown only once the
  photo is ready); `test_search.py` (the card's `thumb_url` is the product's
  photo, no longer `None`); `tests/deployment/test_proxy_upload_routes.py`
  (eight upload routes, `product-proposals` among them);
  `tests/storage/test_backup_recovery.py` (the test's product now has the
  photo it was approved with, so one more picture source and its two
  renditions are backed up: 15 files, was 12, every one still checked) and
  `tests/storage/test_storage_on_minio.py` (the same photo makes two
  catalogue pictures; the test picks the one it uploaded by its id).

## D-114 Shops sell anything legal: a shop's own listing, made to order, a broad category tree and the list of things never sold (the founder's request, part 2 of 4)

**Fills a gap in** C.4 (the catalogue: "seller-owned products exist in the
design for unique goods and are switched on later"; they are switched on
now), S-04 (offers) and G.7 (the seller's answer to an order). **Follows**
D-032 (staff take-downs), D-043 (the fulfilment hold), D-067 (reports),
D-087 (a direct payment only after handover, unchanged) and D-113 (a buyer
always sees a photo). The blueprint file itself is left as it was, as
AGENTS.md requires; this entry is the record. **Accepted.** 3 December 2026,
branch `claude/pensive-feynman-mpckin-part2`, from `main` at `a2ccab5` (the
merge of pull request #21, D-113) with the complete history. **One
migration, 0026, forward-only: it adds columns, checks and one index, and
adds starting categories and banned words only where missing; it changes or
deletes no data. Nothing deployed: no server was reached; no account or
paid resource was made.**

### 1. What the founder asked (3 December 2026)

"Keep the shared catalogue for standard products, where one page compares
every shop's price. Add a second way: a seller creates their own listing
for anything legal, including used, handmade and made-to-order (custom)
items."

1. From a phone, in a few steps: title, category, condition, description,
   price, stock or "made to order" with the days needed, at least one
   photo, and delivery options. English is enough; Amharic is optional.
   Buyers see the seller's own photos; the listing is found in search and
   categories, and is ordered, cancelled, reviewed and reported exactly like
   an offer today, with the same rules, limits and permissions, including
   the not-your-own-shop rule.
2. Made to order: the buyer adds a short note saying what they want, and
   the seller confirms the order and the ready date, through the existing
   order flow.
3. A broad marketplace category tree that staff can edit, keeping the
   existing phone categories and products.
4. A clear list of things that may never be sold, shown to sellers before
   they list; a check that refuses obviously banned listings; a "report
   this listing" button; the staff take-down kept. New listings go live at
   once and are moderated afterwards (PROVISIONAL).

### 2. What a shop's own listing is

A **listing** is a product owned by one shop (`products.owner_seller_id`,
in the schema since the first migration and used now), with **one
version** and **one offer**, the shop's own. Because it is an ordinary
offer, every existing path applies to it unchanged: search and categories,
the product page, the cart, checkout (signed-in and guest), the limits on
order value and open orders, the new-account limits (AD-13), cancelling,
the response window, the fulfilment hold, handover codes, direct payments
after handover (D-087), problems and disputes, reviews (D-067), reports,
"order again", the shop's customers, Telegram order messages with the
product's photo (D-113) and the not-your-own-shop rule (`403 own_store` at
checkout, `own_store_review` for reviews). No order, review or report path
needed to change for it. What differs:

- **In the shop's own words.** The title and description are the shop's;
  English is enough, and until the shop adds Amharic the English words are
  shown in both languages. The category's attribute rules are for the
  shared catalogue, where many shops compare one product, so a listing has
  no specifications and one version (`422 listing_has_one_version` for
  anything else). The shop may mark it **handmade** (a badge on its page);
  only a listing can be (`handmade_listing_only`).
- **The shop's own photos**, at least one (D-113): sent with the listing,
  checked and cleaned like every upload (D-062), up to the product limit
  (12 today). The shop adds photos and takes them down, never the last one
  (`409 last_photo`, "Add another photo before you take this one down.").
  The first ready photo is the one on cards, in the cart and in orders.
- **The shop's alone.** No other shop can see it in the seller area, change
  it, or put an offer on it (the other shop is told `404
  listing_not_found` or `variant_not_found`, as if it did not exist); staff
  cannot merge it with a catalogue product (`409 product_is_a_listing`).
  A used item follows the existing rule for used goods (F-04: Level 2).
- **Live at once, moderated afterwards** (PROVISIONAL P-114-4). There is no
  approval queue: the listing is approved the moment it is created, and a
  buyer sees it as soon as its photo is ready (seconds, when the worker
  runs). Staff see every listing, newest first, with its open reports
  (section 6).
- **Its page says whose it is**: "Sold only by {shop}" (a link to the
  shop), "This shop's own listing, in its own words and photos." and the
  report link reads "Report this listing".

### 3. Listing from a phone

`/{lang}/seller/{seller}/listings/new` (a "List an item" link on "My
listings", in the seller menu after "Offers", and "Something not in the
catalogue? List your own item" on the offers page), for the roles that
manage offers. Four numbered steps on one page, each a few fields:

1. **Photos**: one or more (JPEG, PNG or WebP), shrunk on the phone first
   (S-06).
2. **What is it?**: the title (English), the category, the condition (new,
   open box, refurbished, used), handmade, the description (English); the
   Amharic title and description folded away as optional.
3. **Price and stock**: the price in birr; "From stock: I have it now" with
   how many, or **"Made to order"** with the days needed to make one (1 to
   90, PROVISIONAL P-114-5).
4. **Delivery**: collection at the shop (ticked), the shop's own rider, a
   partner courier (at least one, `delivery_option_required`), and the
   warranty in months.

Then **"Never sold on MarkX"**, the list in short with a link to the whole
page, and a checkbox the shop must tick: "I have read the list of things
never sold on MarkX, and this item is not one of them." Then "Publish
listing"; the shop lands on the listing's page with "Your listing is
live."

The API: `POST /seller/{seller}/listings` takes a form with `listing` (the
fields as JSON, `ListingIn`, with `accepts_banned_list: true` required) and
`photos` (one file each). Everything that can be checked is checked before
anything is created: trading status, a used item's verification level
(F-04, `403 used_goods_need_level_two`), the days, a way to deliver, a
stock count **or** made to order (`422 stock_or_made_to_order`), a title,
the photos, the category, the banned words; a refusal creates nothing and
keeps no photo. Limits: 60 new listings per shop per hour and 120 photos
added to listings per shop per hour (PROVISIONAL P-114-6). The shop's own
routes: `GET /seller/{seller}/listings`, `GET` and `PATCH
/seller/{seller}/listings/{product}` (the words, handmade, made to order;
only the fields sent change), `POST .../photos`, `POST
.../photos/{image}/remove`, `POST .../end` (the offer is removed and the
listing archived: it leaves search and its page; orders already placed go
on). Price, stock, delivery and pausing are changed on the offers list, as
for any offer. Each change is in the audit log (`listing.create`,
`listing.update`, `listing.photo_remove`, `listing.end`). The production
proxy lets files through on the two new upload routes (ten upload routes
now), and the rehearsal sends a file to the listing route.

### 4. Made to order

- **The offer**: `offers.made_to_order_days` (1 to 90), on a shop's own
  listing only (`made_to_order_listing_only` elsewhere). It has no stock
  count: buyers see it as available (search, the product page, the cart),
  the shop is never told it is running low, and **no stock is held** for
  it when it is ordered.
- **The buyer's note**: "What do you want made? Size, colour, text…",
  required for a made-to-order line, up to 300 characters (PROVISIONAL
  P-114-7), on the product page when adding to the cart and changeable in
  the cart. A line without one shows "Tell the shop what you want made."
  and checkout refuses (`422 buyer_note_required`, with the offer ids); a
  note on an item from stock is refused (`buyer_note_not_accepted`). The
  note and the days are copied onto the order line
  (`order_items.buyer_note`, `order_items.made_to_order_days`) exactly as
  written, and shown to the buyer, the shop and staff on every order page.
  "Order again" brings the note back. Guests order made-to-order items the
  same way.
- **The shop confirms with the ready day**, through the existing "Accept
  the order": for a part with a made-to-order item the button opens a date
  field ("The day it will be ready"), from today to 90 days ahead in Addis
  Ababa time (`ready_by_required`, `ready_by_invalid` with the earliest and
  latest days); a ready day for a part without one is refused
  (`ready_by_not_accepted`). The day is kept on the part
  (`seller_orders.ready_by`, only once confirmed) and shown to the buyer
  ("Ready by {date}") on the order page and the guest's tracking page. The
  confirmation message the buyer receives is unchanged: the day is on the
  order page.
- **Overdue like any order**: a confirmed part with a made-to-order item is
  overdue at the end of its ready day plus the usual fulfilment days (14
  today, `orders.fulfilment_hold_days`; PROVISIONAL P-114-5), and the
  existing job then cancels it as `fulfilment_hold_expired`, unless it is
  paid (D-086). Stock held for the part's other items is kept that long
  too, and returns when it is cancelled.

### 5. The category tree

Migration 0026 adds a broad starting tree, **only where a category with
that link name is missing** (PROVISIONAL P-114-1): Electronics (Phones,
Computers and laptops, TV and audio, Accessories), Fashion (Clothing,
Shoes, Bags and jewellery, Traditional clothing), Home and kitchen
(Furniture, Kitchen, Home decor), Beauty and personal care (Skin and hair
care, Perfume), Vehicles and parts (Car parts, Motorbikes and bicycles),
Handmade and crafts, Books and stationery, Sports and outdoors, Baby and
kids, and Other: 25 categories with English and Amharic names. The
existing Electronics and Phones, their attributes and every product stay
exactly as they were. Staff rename, reorder, hide and add categories with
the existing category tools. The demo data now uses the categories the
migration made.

The home page's category shortcuts are now the broad categories only (10
of them), each opening its own page with the categories inside it; the
whole tree would be a wall of 25 links on a phone. They are not fetched
ahead by the browser (`prefetch={false}`): measured here, the category
pages fetched ahead on every visit cost the home page about 20 KB and took
it over its 210 KB page-weight ceiling (D-084), for pages one tap away.

### 6. Things never sold, the check, reports and the take-down

- **The list** (PROVISIONAL P-114-2), on its own page
  (`/{lang}/banned-items`, linked from every page's footer as "Things
  never sold") and in short on the listing form: weapons, ammunition and
  explosives; illegal drugs; counterfeit goods and fake documents; stolen
  goods; pirated software and media; adult content; protected wildlife;
  anything else the law forbids selling. In English and Amharic.
- **The check**: the existing restricted-goods check (whole words, the
  same normalisation as search, so letter case and Ethiopic spellings do
  not slip past) now starts with 49 words and phrases in English and
  Amharic (PROVISIONAL P-114-3), added by migration 0026 only where
  missing, chosen so ordinary goods are not caught ("ivory" alone is a
  colour, "cracked" a used phone's screen). A listing that names one is
  refused when it is made and when its words change (`422
  restricted_goods`, "This item is on the restricted-goods list and
  cannot be listed."). Staff add and remove words as before.
- **Report this listing**: the existing report on the product or its
  offer, labelled for a listing.
- **Moderation afterwards**: the staff listings page
  (`/{lang}/admin/listings`) now ends with "Shops' own listings":
  each with its photo, shop, condition, price, date, whether buyers see
  it, its open reports and the existing take-down with a reason (`GET
  /admin/offers/listings`, for the staff who moderate listings). A
  listing taken down cannot be changed by its shop.

### 7. PROVISIONAL values (THE FOUNDER MUST CONFIRM OR CHANGE THEM BEFORE MARKX GOES LIVE)

| Id | Value | Why |
| --- | --- | --- |
| P-114-1 | The starting category tree in section 5 (25 categories) | The founder named electronics, fashion, home, beauty and vehicles and parts "for example"; the rest is what an Ethiopian general marketplace commonly needs. Staff change it at any time |
| P-114-2 | The list of things never sold, in section 6 (eight groups, with examples) | The founder's own examples, plus "anything else the law forbids". It is a summary for shops, not legal advice: **whether it matches Ethiopian law in full is UNKNOWN** until a lawyer reads it |
| P-114-3 | The 49 starting banned words (weapons 16, drugs 11, counterfeit 4, stolen 2, pirated software 4, adult content 4, protected wildlife 8), whole words only | Catches the obvious without refusing ordinary goods; staff add and remove words |
| P-114-4 | A listing goes live at once and is moderated afterwards; no approval queue | The founder's own words, marked PROVISIONAL by the founder |
| P-114-5 | Made to order: 1 to 90 days to make one; the ready day from today to 90 days ahead; overdue at the end of the ready day plus the fulfilment days (14 today) | Long enough for custom clothing and furniture; the same grace as any confirmed order |
| P-114-6 | 60 new listings per shop per hour; 120 photos added to listings per shop per hour | Generous for a real shop, a brake on a flood |
| P-114-7 | The buyer's note: required for a made-to-order item, up to 300 characters | Enough for a size, a colour and a short text |

### 8. Tests

Full results: DEVELOPMENT_STATUS, "Tests executed", 3 December 2026 (D-114).

- **New, each failing on the old code (`a2ccab5`) and passing on the new:**
  `tests/api/test_d114_listings.py`, 9 tests: a shop lists a used item from
  its phone, live at once, shown once its photos are ready, with its own
  photos and "sold by", found in search and its category, ordered like any
  offer with its stock held, and refused to its own shop; its buyer cancels
  before the shop answers and the stock is free again, and a completed
  order is reviewed, the review shown on the listing's page; the limit on
  units waiting for the shop's answer (D-099) holds for an item made to
  order too, although it holds no stock; a used item needs a shop at
  verification level 2, as for any offer (F-04); a listing needs a
  photo, the confirmed list, a way to deliver and a stock count or made to
  order (nothing created or kept on a refusal), and Amharic is optional; an
  obviously banned listing is refused when made and when changed, and
  ordinary goods are not; the shop changes its words and "made to order",
  keeps at least one photo, and ends it (gone from search and its page,
  logged); another shop can neither see, change, end nor sell on it, made
  to order is for listings only, and staff cannot merge it; staff see each
  listing with its open reports and take one down; the starting categories
  and banned words are added beside what exists, once, and staff edit both
  as before; the stored banned words match the check's normalisation.
  `tests/api/test_d114_made_to_order.py`, 6 tests: a buyer orders a
  made-to-order item with a note (required, at most 300 characters, refused
  on a stock item, kept when the quantity changes), no stock is held, the
  shop reads the note and confirms with a ready day in range, and the buyer
  sees it; a ready day only for made to order; a part with a stock item and
  a made-to-order item is overdue at the end of the ready day plus the
  fulfilment days and its stock returns; a part made to order alone is
  overdue the same way; "order again" brings the note back; a guest orders
  with a note and the shop sees it.
- **Web unit tests**: `src/lib/listing.test.ts` (7: the form as the API
  takes it, nothing sent until the list is confirmed, the ready-day range
  in Addis Ababa time, a listing's state, the note), a test of the new
  `around` helper in `src/lib/format.test.ts`, and the seller menu test
  (`menu.test.ts`) now expects "My listings" for the roles that manage
  offers.
- **A new browser journey**, `e2e/own-listing.mjs` (in
  `.github/workflows/journeys.yml`), on a 360 px phone: a demo shop lists
  a made-to-order item with a photo, live at once; a guest finds it in
  search, adds it with a note and orders it; the shop reads the note and
  accepts with the ready day; the guest's link shows the day. Every new
  page is checked by axe in English and Amharic and fits the phone.
  `e2e/every-page-a11y.mjs` now also checks the list of things never sold
  and the shop's listings pages.
- **Tests changed, none weakened:** `tests/factories.py` (new helpers to
  make a listing); `tests/bazaar.py` (`assert_stock_is_consistent` replays
  an offer with no stock movement at all, as a made-to-order offer has, to
  nothing on hand and nothing held; every other offer is checked exactly as
  before); `tests/deployment/test_proxy_upload_routes.py` (ten upload
  routes, the two listing routes among them).

## D-115 Digital items: a file MarkX keeps, a licence key or the shop's own link, released when the shop records the buyer's payment (the founder's request, part 3 of 4)

**Fills a gap in** C.4 (a shop's own listing, D-114, may now be digital),
G.7 (the order flow) and F.6 (file storage: "Images only", now with one
exception, the private files of digital items). **Changes D-087 for digital
orders only**, as the founder asked and marked PROVISIONAL: a digital
order's payment is recorded before anything is handed over, and recording it
releases the item. The database's rule that a payment is recorded only from
the handover on is unchanged: the release is the part's handover, in the
same transaction. **Follows** D-032 (staff take-downs), D-043 (the
fulfilment hold), D-067 (reports), D-108 (guest checkout), D-110 (the notice
before ordering), D-113 (a buyer always sees a photo) and D-114 (a shop's own
listing). The blueprint file itself is left as it was, as AGENTS.md
requires; this entry is the record. **Accepted.** 3 December 2026, branch
`claude/pensive-feynman-mpckin-part3`, from `main` at `f7445b8` (the merge of
pull request #22, D-114) with the complete history. **One migration, 0027,
forward-only: it adds a table, columns, checks and five categories (only
where missing); it changes or deletes no data. Nothing deployed: no server
was reached; no account or paid resource was made.**

### 1. What the founder asked (3 December 2026)

1. "A seller can list a digital product delivered as one of: a file MarkX
   keeps (photos, documents, music, e-books and similar, with safe file
   types and size limits), a licence key or code, or a download link the
   seller provides. Software is sold as a key or the seller's own link;
   MarkX does not store program files (PROVISIONAL)."
2. "There is no online payment yet, so: the buyer orders, the seller
   confirms, the buyer pays the seller directly (for example by Telebirr),
   the seller records the payment, and MarkX immediately releases the file,
   key or link to the buyer on their order page and in Telegram. For
   digital orders only, recording payment before release replaces the 'from
   handover on' rule of D-087 (PROVISIONAL). Download links expire and work
   only for that buyer."
3. "Digital orders need no delivery address or area. Before ordering, the
   buyer sees exactly how payment and delivery work for digital items.
   Reviews, reports, disputes, limits and the not-your-own-shop rule work as
   for other orders, and the Part 2 banned list applies."

And a browser journey: a seller lists a digital photo, a buyer orders it,
the seller records payment, and the buyer downloads it.

### 2. What a digital item is

A shop's own listing (D-114) whose offer has a **way of delivery**
(`offers.digital_delivery`): `file`, `key` or `link`. Only a shop's own
listing can be digital (`422 digital_listing_only`). It is always new
(`digital_is_new`), never made to order (`digital_not_made_to_order`), has
no stock count and no delivery option (`digital_not_carried`); the database
holds the same (`ck_offers_digital_is_new_and_not_carried`; the old "at
least one delivery option" check now allows a digital item). It is found in
search and its category like any listing and is always available: nothing
is on a shelf. It still needs a cover photo for buyers (D-113).

- **A file MarkX keeps.** Kept in the private store under `digital/` keys,
  never in the public store or behind the CDN. Its type is decided from its
  own first bytes, never its name: JPEG, PNG, WebP, PDF, EPUB or MP3, up to
  20 MB, the largest object MarkX stores (PROVISIONAL P-115-2). Programs and
  archives are refused (`422 digital_file_type`, "Sell software as a
  licence key or through your own download link."). The buyer's download is
  named after the shop's own name for the file, without folders or control
  characters, with the extension of what the bytes are ("photo.jpg.exe"
  becomes a picture's name). Its size and SHA-256 are kept. A file listing
  is paused until its file is in, and goes on sale then.
- **A licence key or code**, typed by the shop for each buyer when it
  records that buyer's payment: one plain line of up to 500 characters,
  kept encrypted on the order line.
- **The shop's own download link**: one `https://` address with a real host
  name, no user name or password and nothing hidden in it, up to 500
  characters (`digital_link_invalid`), kept encrypted. Only the shop sees
  it until a buyer's payment releases it, and the buyer opens it through
  MarkX (a redirect from the buyer's own download link), so it is never
  shown before payment.

The file or link is kept in a new table, `digital_assets`, one current per
listing: a new one serves the orders released from then on, and buyers keep
the one their order was released with. The read-only database role used for
reports cannot read `digital_assets`, as it cannot read the shops' payout
accounts. Five starting categories are added only where missing: Digital
products, with E-books and documents, Photos and art, Music and audio, and
Software keys and codes (PROVISIONAL P-115-1).

### 3. Listing a digital item from a phone

The listing form of D-114 starts with "What are you selling?": "Something
delivered or collected" or **"A digital item"**. A digital item has the same
first steps (photos, what it is, the price) without condition, stock or
delivery, then **"4. What the buyer gets"**: the three ways, each with a
hint, the file to sell or the shop's link, the note that software is sold
as a key or a link, and "How a digital order works" in four steps. The list
of things never sold, its confirmation and the banned-words check apply as
for any listing (D-114). The file is checked in the browser (empty, over
20 MB) and sent right after the listing is made; if the API refuses it, the
listing's page says why and takes it again. The listing's page shows what
is on sale (the file's name and size, or the link) and replaces it;
"Buyers who already have it keep theirs".

The API: `POST /seller/{seller}/listings/{product}/digital-file` (a form
with `file`) and `PUT /seller/{seller}/listings/{product}/digital-link`
(`{"link": ...}`), for the roles that manage offers, on the shop's own
listing only; 30 files added or replaced per shop per hour (PROVISIONAL
P-115-6). Each is in the audit log (`listing.digital_file`,
`listing.file_added`, `listing.digital_link`); a link itself is never
logged. The production proxy lets files through on the new route (eleven
upload routes now), and the rehearsal sends a file to it. Backups, the
backup check and the copy to object storage now include the files of
digital items.

### 4. Ordering, paying and the release

1. **Before ordering**, the buyer sees how it works: on the product page,
   "You get it on MarkX: no delivery and no address." and "How buying a
   digital item works" (order and the shop confirms; pay the shop directly,
   telebirr, bank transfer or ETHQR; the item is on the order page as soon
   as the shop records the payment) instead of the delivery comparison; in
   the cart, "One copy" and "Digital items are ordered on their own and need
   no address."; at checkout, "1. Nothing to deliver", no cash, and the
   notice before ordering in its digital version (its own text and version,
   a PROVISIONAL draft, P-115-7), which says exactly how payment and release
   work.
2. **Who and what**: a signed-in buyer only. A guest is refused
   (`409 digital_needs_account`), and the guest checkout page says "Digital
   items need a MarkX account" with a sign-in link (P-115-9). One copy per
   line (`digital_one_copy`), and digital items are never in one cart with
   delivered ones (`cart_mixes_digital`), so an order is digital or not
   (`orders.is_digital`) (P-115-3). No address, no area, no zone and no
   delivery fee: the quote and the checkout take `address_id: null`
   (`address_required` for any other order). Paid by telebirr, bank
   transfer or ETHQR only (`digital_payment_method`; P-115-5).
3. **The shop accepts** in the existing order flow (the response window,
   declining, expiry). The buyer is then told to pay: the message
   `order.digital_confirmed` and, on the order page, "Pay the shop: Pay
   {store} {amount} by {method}." Before the shop accepts, the page says
   "Do not pay before it does."
4. **The shop records the payment** ("Record the payment and release the
   item"), only once the money is in its account: telebirr, bank transfer
   or ETHQR, and a key for each key line (`digital_key_required`); only on
   an accepted order (`payment_not_recordable`) and only once
   (`already_paid`). In one transaction the part moves `confirmed -> ready
   -> delivered`, each line keeps what it released (the file or link it
   had, or its key, encrypted) and the payment is written; the problem
   window starts as for any delivery. Packing, dispatch and the handover
   code are refused for a digital order (`digital_released_by_payment`).
   The buyer gets `order.digital_released`: in Telegram it carries each
   licence key itself, one a line (keys over 600 characters in all stay on
   the order page only), read from the order when it is sent, never stored
   with the message and never in an SMS (P-115-8).
5. **The buyer's order page** shows the key (with a copy button), or a
   "Download" ("Open the shop's download link" for a link) button. It asks
   for a download link (`POST /me/orders/{order}/items/{item}/download-link`)
   that works for 10 minutes, only for this signed-in buyer: it is signed
   for the buyer's account. A visitor who is not signed in is refused
   (401); anyone else signed in, a link that expired and a forged one get
   `403 download_link_invalid`. Up to 60 links per buyer per
   hour, and no limit on how long after the purchase (PROVISIONAL P-115-4).
   A file comes back as an attachment (`Cache-Control: private, no-store`,
   `nosniff`), a link as a redirect, both with no referrer; each download is
   in the audit log, without the link or key.
6. **What stops it**: a staff take-down of the listing stops it (lifting the
   take-down lets it be used again); a refunded part stops it; a declined,
   expired or cancelled part never had it (P-115-10).
7. **Nobody pays**: an accepted digital order with no payment recorded is
   cancelled after the fulfilment days (14 today) by the existing job, as
   `fulfilment_hold_expired` (P-115-5).

**The same as any order**: the limits on order value and open orders, the
limits for new accounts (AD-13), the not-your-own-shop rule (`403
own_store`), problem reports and disputes (within the problem window after
the release), reviews, reports and the staff take-down. No path for them
changed.

### 5. Also in this change

- **A race at checkout, found by the Telegram sign-in journey.** Checkout
  now reads the cart before an address is chosen, to know whether it is
  digital. For any other cart, the delivery, payment and review steps wait
  until the cart was read for the chosen address's zone, and a cart read
  again clears an earlier review (`checkoutReady`); before this, a quick
  "Review" after saving a first address could price the order with no
  zone's delivery choices and "Place order" was then refused.
- **Page weight (D-084).** A report form on a product page now gets only
  the error words a report can come back with, one table shared by every
  form on the page, instead of every error text of the site; the
  add-to-cart button imports only the note helpers (`src/lib/note.ts`), not
  the listing forms. Measured here, the Amharic product page is 202.5 KB
  before images (`main`: 208.8 KB on the same machine; the 210 KB ceiling is
  unchanged). `apiErrorText` takes only the table's own words: a code such
  as "constructor" reads as the generic line.

### 6. PROVISIONAL values (THE FOUNDER MUST CONFIRM OR CHANGE THEM BEFORE MARKX GOES LIVE)

| Id | Value | Why |
| --- | --- | --- |
| P-115-1 | Five starting categories: Digital products, with E-books and documents, Photos and art, Music and audio, Software keys and codes | The founder's own examples; staff change them at any time |
| P-115-2 | The files MarkX keeps: JPEG, PNG, WebP, PDF, EPUB and MP3, known from their own bytes, up to 20 MB each; never programs or archives | Photos, documents, e-books and music, as the founder listed; 20 MB is the largest object MarkX stores and the proxy's upload limit. Programs and archives can hide things MarkX cannot check; software is a key or the shop's own link, the founder's own rule |
| P-115-3 | One copy per order line; digital items are never in one cart with delivered ones | A file, a key or a link is one thing; an order with nothing to deliver needs no address, fee or door |
| P-115-4 | A download link works 10 minutes, only for its signed-in buyer; 60 links per buyer per hour; no limit on how long after the purchase | A forwarded link is useless to anyone else; a buyer can come back for the item at any time |
| P-115-5 | Paid by telebirr, bank transfer or ETHQR, never cash; an accepted digital order with no payment recorded is cancelled after the fulfilment days (14 today) | There is no door to pay at; the same grace as any accepted order |
| P-115-6 | 30 digital files added or replaced per shop per hour | Generous for a real shop, a brake on a flood |
| P-115-7 | The notice before ordering a digital item is a draft | As the C-27 notice (D-110): **whether it is enough under Ethiopian consumer law is UNKNOWN** until a lawyer reads it |
| P-115-8 | Telegram carries a released licence key itself; a file or a link is opened only on the order page | The founder asked for the item "in Telegram"; a file or link sent there would work for anyone the message is forwarded to |
| P-115-9 | A digital item needs a MarkX account: a guest cannot order one | Only the signed-in buyer can download it (the founder's "work only for that buyer") |
| P-115-10 | A staff take-down of the listing stops downloads and keys (lifting it allows them again); a refund stops them | A listing taken down for breaking the rules is not handed out any more |
| P-115-11 | For digital orders only, the payment is recorded before release, and recording it releases the item | The founder's own words, marked PROVISIONAL by the founder; D-087 stands for every other order |

**Whether selling digital goods (copyright, licences, e-books) needs more
than the list of things never sold under Ethiopian law is UNKNOWN** until a
lawyer reads it; pirated software and media were already on that list
(P-114-2).

### 7. Tests

Full results: DEVELOPMENT_STATUS, "Tests executed", 3 December 2026 (D-115).

- **New, each failing on the old code (`f7445b8`) and passing on the new:**
  `tests/api/test_d115_digital.py`, 11 tests: a shop sells a digital photo,
  on sale to nobody until its file is in, then found in search, ordered one
  copy at a time with no address (the review step says how it works; cash
  is refused), accepted, with nothing to download until the shop records
  the payment (never by "ready"), downloaded after it, received and
  reviewed like any order and still downloadable once completed; a
  download link works only for its buyer and only until it expires; a
  licence key is typed with the payment, kept encrypted and written nowhere
  else, and reaches only its buyer, on the page and in Telegram; a shop's
  own link is kept hidden and opened through MarkX by its buyer; only
  photos, documents, e-books and music are kept, never programs; a digital
  listing is new, never made to order and never a banned thing; digital
  items are ordered alone, by a signed-in buyer, never by their own shop;
  problems, take-downs and refunds decide whether the item may still be
  used; an accepted digital order nobody pays for is cancelled after the
  fulfilment days; the shop records a digital payment only once it
  accepted, and never as cash; the read-only role cannot read what a
  digital listing sells. `tests/storage/test_d115_digital_files.py`, 22
  tests: each kind of file known by its own bytes, kept privately under
  `digital/`, no program or archive kept even as a digital item, and
  anywhere else pictures only. `tests/unit/test_d115_texts.py`, 13 tests:
  the digital notice in both languages, the two new messages with the order
  code only, a key in the buyer's release message on a line of its own and
  nowhere else.
- **Web unit tests**: `src/lib/digital.test.ts` (12: the three ways, the
  file types offered, the size limits, sizes in words, links, keys, the
  release request, never cash, the checkout readiness and the buyer's
  stages), `src/components/seller-order-actions.test.ts` (new, 3: a shop's
  actions on a delivered and a digital order), `src/lib/report.test.ts`
  (new, 4: a report form's words, shared, a listing reported as a listing,
  only the table's own words), and new cases in `listing.test.ts` (a
  digital listing as the API takes it) and `notifications.test.ts` (the two
  new messages).
- **A new browser journey**, `e2e/digital-download.mjs` (in
  `.github/workflows/journeys.yml`, after own-listing), on a 360 px phone:
  a demo shop lists a digital photo with a cover photo, live at once; a
  guest finds it and is told it needs an account; a new buyer orders it
  with no address and no cash, sees "Do not pay before it does", then "Pay
  the shop"; the shop accepts and records the telebirr payment; the buyer
  downloads exactly the bytes the shop sold; the same link refuses a
  visitor, the shop and a forged signature. Every page it opens is checked
  by axe in English and Amharic and fits the phone, and its green buttons
  are the founder's green. `e2e/every-page-a11y.mjs` then checks the shop's
  digital order and listing pages too.
- **Tests changed, none weakened:**
  `tests/deployment/test_proxy_upload_routes.py` (eleven upload routes, the
  digital file's among them).

## D-116 MarkX's fee: 3% of every completed sale, capped per order, billed to each shop once a month (the founder's request, part 4 of 4)

**The founder's decision** (3 December 2026): **it replaces "direct orders
carry no commission in year one"** (blueprint D.19 and K.2) **and D-088's
zero fees.** **Fills a gap in** G.10 (invoicing what shops owe on direct
orders) and C.4 ("change fees", "approve money"). **Follows** D-042 (the
rate copied onto each line), D-045 (the fee charged at completion and posted
to the ledger), D-064 (the daily reconciliation), D-099 (the cap applied)
and D-115 (digital orders are orders like any other). The blueprint file
itself is left as it was, as AGENTS.md requires; this entry is the record.
**Accepted.** 3 December 2026, branch `claude/pensive-feynman-mpckin-part4`,
from `main` at `41c16ac` (the merge of pull request #23, D-115) with the
complete history. **One migration, 0028, forward-only: it adds two tables,
columns, checks and triggers, and one row (the founder's rule, only if no
marketplace-wide rule exists); it changes or deletes no data. MarkX moves
no customer's money: a bill is the shop's own fee to MarkX, paid outside
MarkX and recorded by staff. Nothing deployed: no server was reached; no
account or paid resource was made.**

### 1. What the founder asked (3 December 2026)

1. "Create the founder's fee rule: 3% of every completed sale, in every
   category, digital included, with a maximum fee per order (PROVISIONAL),
   using the existing fee rules and cap. Staff can change the rate and the
   cap later through a versioned rule that never changes past bills."
2. "Before a shop accepts an order, it sees the fee in birr. Cancelled,
   declined, refunded or returned orders cost nothing, and any fee already
   counted for them is reversed."
3. "At the end of each month, MarkX prepares one bill per shop: its
   completed sales, the fees and the total. Bills start as drafts; staff
   review and send them. The shop sees its bills, and pays by Telebirr or
   bank transfer to MarkX's details, shown from a setting that stays empty
   until the founder fills it. Staff mark a bill paid."
4. "An unpaid bill gets a reminder, then a pause on new orders after a set
   time (PROVISIONAL), lifted when it is paid."
5. "Check every item D-088 lists as needed before any fee, and say which
   ones this covers."

And tests for the fee shown before accepting, a reversal, a monthly bill
built from completed sales only, and paying a bill.

### 2. The rule

- **The founder's rule** is added by migration 0028: the marketplace-wide
  rule (`commission_rules.scope = default`) for direct orders, **300 basis
  points (3%) with a cap of ETB 1,500 per shop's part of an order**
  (PROVISIONAL P-116-1), in force from the moment the migration runs. Every
  category is covered by the one default rule, digital items included (a
  digital order is a direct order, D-115). The migration adds it only when
  no default direct rule exists, so a second run, or a database where staff
  already made one, gets nothing new.
- **The fee is on item value, never on the delivery fee** (K.2), worked out
  per shop's part with the cap (D-099), and **charged only when the part
  completes** (D-045). The rule, rate and cap are copied onto each line when
  the order is placed, so an order placed before 0028 keeps 0%, and an order
  placed under 3% keeps 3% whatever comes later.
- **Protected orders** (Release 2, not switched on) get no rule: 0%.
- **Staff change the fee with a new version** (`/admin/fees`, `GET` and
  `POST /api/v1/admin/fees/rules`, "change fees": the super administrator
  and finance). A version is a new marketplace-wide rule: a rate from 0% to
  20% and a cap of up to ETB 1,000,000, or none (PROVISIONAL P-116-2),
  starting now or at a later moment, never in the past (a minute's slack
  for the clock). The newest rule whose start has come applies to orders
  placed from then on. **A rule is never changed or deleted:** the database
  refuses it (a trigger, and the application's role has no right to), so a
  past order, and a bill built from it, never changes. Each new version is in the audit log (`fee_rule.created`).

### 3. The shop sees the fee before it accepts; nothing for a sale that did not stand

- **The shop's order** (`GET /seller/{seller}/orders/{part}`) now says, with
  the estimate it already had (`estimated_fee_santim`), the rate and cap
  copied onto the order (`fee_rate_bps`, `fee_cap_santim`) and where the fee
  stands (`fee_status`: `estimate`, `charged`, `reversed` or `none`). **Above
  the Accept button** the page says, in English and Amharic, for example:
  "Before you accept: if this sale completes, MarkX's fee is ETB 555 (3% of
  the items). You receive …", where what the shop receives is the part's
  total less the fee, worked out as the page already did (the delivery fee
  stays in the total); then that the fee is never more than ETB 1,500 for
  one order, and that MarkX bills it once a month. The orders list shows the
  fee on orders waiting for an answer.
- **A declined, unanswered, cancelled, refunded or returned part costs
  nothing:** it never completes, so no fee is ever charged (`fee_status`
  `none`; D-045 already charged only completed parts).
- **A fee already charged is taken back** when a completed sale is later
  refunded or taken back by the shop (G.10 rule 4, K.2 "A refunded order
  refunds the fee"): `POST /api/v1/admin/seller-orders/{part}/fee-reversal`,
  "approve money" (the super administrator and finance), on the staff orders
  desk as "Take back MarkX's fee". It needs a reason (the shop refunded the
  buyer; the buyer returned the item) and a note of 3 to 500 characters
  (PROVISIONAL P-116-7); it works once per sale; it posts the reversal to
  the ledger (debit commission income, credit the shop's receivable) and to
  the audit log (`fee.reversed`); the fee comes off the shop's next bill.
  Today a completed part cannot be refunded inside MarkX (J.5: "If a seller
  returns money to a buyer, staff record it on the case"), so this is the
  path for a refund or return the shop makes afterwards.

### 4. One bill per shop and month

- **Prepared by the worker** (`billing.prepare_monthly`, hourly): once a
  calendar month in Addis Ababa time has ended, each shop with something to
  bill gets one draft bill for that month (PROVISIONAL P-116-3). Its lines:
  each completed sale's fee not billed before (the sale, the day it
  completed, its item value, the fee), each fee taken back not billed
  before, and a credit carried from an earlier sent bill whose total was
  below zero. The bill holds the completed sales' item value, the fees, the
  fees taken back, the credit and the total (fees less fees taken back less
  credit). **Only completed sales count**; a sale with a zero fee, and a
  shop with nothing to bill, get no line and no bill. A sale that completes
  after its month's bill was made goes on the next month's bill: nothing is
  lost and no bill changes.
- **Staff** (`/admin/bills`, "approve money") see every bill by status,
  each line by line, and **send** a draft: from then on the shop sees it,
  it is due 14 days later (`billing.due_days`, PROVISIONAL P-116-4), and the
  shop's owner and finance are told in the app, and on Telegram when they
  linked it (`bill.sent`).
  A draft's figures cannot be edited: a mistake is put right by a fee taken
  back, which the next bill credits.
- **The shop** (`/seller/{seller}/bills`, "see statements": the owner and
  finance, C.3) sees its sent and paid bills, never a draft, each line by
  line, with how to pay MarkX: **telebirr or bank transfer to MarkX's
  details, from the setting `billing.markx_payment_details`, empty until the
  founder fills it in under Settings** (at most 300 characters). While it is
  empty the page says that MarkX staff will tell the shop how to pay. The
  page also states the overdue rule from the settings.
- **Staff mark a bill paid** once MarkX has the money: telebirr or bank
  transfer, with an optional reference of up to 120 characters
  (PROVISIONAL P-116-6). It is recorded by staff, never from a browser
  redirect or a screenshot alone; it posts the payment to the ledger (debit
  `markx_fee_receipts`, credit the shop's receivable), to the audit log
  (`bill.paid`), and tells the shop (`bill.paid`). A bill is paid once; a
  bill with nothing to pay is never marked paid.
- **The database keeps bills honest:** one bill per shop and month; a bill's
  shop, month and amounts never change, a bill is never deleted, and it
  moves only from draft to sent to paid (triggers, and no delete right for
  the application); bill lines are never changed or deleted; a fee is
  billed once and a credit carried once (unique indexes).
- **The daily reconciliation** (D-064, `reconcile.fees`) now also checks
  that every fee taken back and every paid bill is in the ledger for
  exactly its amount.

### 5. An unpaid bill: a reminder, then a pause on new orders

- On its due day an unpaid bill gets **one reminder** (`bill.overdue`, the
  worker's `billing.remind_and_pause`, hourly). **Seven days after the due
  day** (`billing.pause_after_days`), still unpaid, **the shop's new orders
  pause** (PROVISIONAL P-116-4 and P-116-5): its offers and listings leave
  the product pages, its store page and search; a buyer cannot add them to
  a cart; a cart that already holds one shows "seller not available" and
  checkout refuses it. **Orders already placed continue**, and the shop
  keeps every other screen. The shop is told (`bill.paused`), its bills page
  says since when, and the pause is in the audit log
  (`seller.orders_paused`).
- **Recording the payment lifts the pause at once** (`seller.orders_resumed`),
  unless another unpaid bill has also paused the shop.

### 6. Also in this change

- **Four new messages**, each in English and Amharic, in the app and, when
  linked, on Telegram (`bill.sent`, `bill.overdue`, `bill.paused`,
  `bill.paid`). They
  carry no amount and no month: the shop opens MarkX to read the bill.
- **Two new menu items** for staff with the capabilities (Bills, MarkX fee)
  and one for a shop's owner and finance (Bills). `e2e/admin-queues.mjs`
  checks the super administrator's menu word for word, so it now lists the
  two new items; `e2e/every-page-a11y.mjs` checks the new pages too.
- **Settings:** `billing.markx_payment_details` (text, empty),
  `billing.due_days` (14, from 1 to 60) and `billing.pause_after_days` (7,
  from 1 to 90), each described in both languages. A text setting may now
  have a maximum length (`SettingSpec.maximum`).
- **Every PROVISIONAL value is marked where it lives** ("PROVISIONAL
  P-116-n" in the migration, `markx/billing`, the settings, the two places
  that hold a paused shop's new orders back, and the web's limits on a new
  version).

### 7. D-088's list of what must exist before any fee, item by item

| D-088 item | Covered? |
| --- | --- |
| 1. Apply the per-order cap | **Already done in D-099**, and used here: the founder's rule has a cap (ETB 1,500, P-116-1) |
| 2. A staff tool for versioned rules, audit-logged, never overwriting a rule in force | **Covered:** `/admin/fees`; rules can never be changed or deleted (database trigger) |
| 3. The seller sees the fee in birr before confirming, checked again with non-zero rates | **Covered:** the order page says the fee and what the shop receives above Accept; a test checks 3% (ETB 555) and the cap (ETB 1,500) |
| 4. Fee reversal on a refund | **Covered:** a part that never completes is never charged; a completed sale refunded or taken back later has its fee taken back by staff, in the ledger and on the next bill |
| 5. Invoicing and collecting what shops owe on direct orders | **Covered:** monthly bills, sent by staff, paid to MarkX's details, recorded in the ledger, with a reminder and a pause |
| 6. Seller statements from the ledger (S-14, G.10 rule 5), and payouts and settlement (J.7) | **Partly.** A bill is the shop's statement of its fees, line by line. A full statement of everything in the ledger, and payouts and settlement, come with Protected checkout (Release 2): **not covered**, and not needed while MarkX moves no money |
| 7. The founder's rates and caps | **The rate is the founder's (3%).** The cap's figure is **PROVISIONAL** (ETB 1,500, P-116-1) until the founder gives one |

### 8. PROVISIONAL values (THE FOUNDER MUST CONFIRM OR CHANGE THEM BEFORE MARKX GOES LIVE)

| Id | Value | Why |
| --- | --- | --- |
| P-116-1 | The cap: **ETB 1,500** per shop's part of an order (3% stops growing above ETB 50,000 of items) | K.2 gives no figure ([A]); 1,500 birr keeps the fee on a high-end phone or laptop at the level of a mid-range one. Staff change it with a new version |
| P-116-2 | A new version: a rate from 0% to 20%, a cap up to ETB 1,000,000 or none; starts now or later, never in the past; the tool edits only the marketplace-wide rule | 20% stops a slip of the finger (30 for 3); a past start would change orders already placed. Rules per category, plan or shop stay possible in the table but are not in the tool |
| P-116-3 | Bills by calendar month in Addis Ababa time, prepared within the hour after the month ends; no bill for a shop with nothing to bill; a zero fee is not a line; a credit moves to the next bill that has something on it | One bill a month, as the founder asked; Addis Ababa is where every shop is |
| P-116-4 | Due **14 days** after staff send it; **one reminder on the due day**; **the pause 7 days after the due day**; both days in Settings | Time to pay by telebirr or a bank, and a clear warning before a pause |
| P-116-5 | The pause hides the shop's offers and listings from buyers and refuses new carts and checkouts; orders already placed continue; it lifts as soon as the payment is recorded | "A pause on new orders", and nothing worse for the buyers already waiting |
| P-116-6 | Paid by telebirr or bank transfer, recorded by staff with an optional reference (up to 120 characters); MarkX's payment details at most 300 characters, empty until the founder fills them in | The founder's two ways to pay; a reference helps staff match a transfer |
| P-116-7 | A fee is taken back only by staff with "approve money", for a completed sale refunded or returned, with a reason and a note of 3 to 500 characters | A money decision, as any other in C.4, with its reason on record |
| P-116-8 | **No founding-seller exemption:** K.2's "founding sellers pay only the payment provider's cost for six months" is not applied (**replaced by D-117:** the founder's decision on F-34, 8 December 2026: a shop approved during the founding period pays no fee on sales completed in its first 3 months after approval, then 3%) | The founder's "3% of every completed sale" names no exemption; F-34 asks |

**Whether MarkX must issue a VAT or other tax invoice for its fee, and
whether a bill needs a TIN or a receipt number, is UNKNOWN** until an
accountant or lawyer reads it; a MarkX bill is a statement of fees today,
not a tax invoice.

### 9. Tests

Full results: DEVELOPMENT_STATUS, "Tests executed", 3 December 2026 (D-116).

- **New, each failing on the old code (`main` at `41c16ac`, D-115's code)
  and passing on the new:** `tests/api/test_d116_fees_and_bills.py`, 10
  tests (on the old code the file cannot load: there is no `markx.billing`):
  the founder's rule is 3% with the ETB 1,500 cap, copied onto a phone's
  line and onto a digital item's in another category, and added only once;
  **the shop sees the fee in birr before it accepts** (ETB 555 on an ETB
  18,500 phone, the cap of ETB 1,500 on three ETB 21,000 phones) and exactly
  that is charged when the sale completes; staff make a new version (4%,
  never backdated, never by support), orders placed before keep 3%, and the
  database refuses to change or delete a rule; **a declined and a cancelled
  part cost nothing, and a completed sale's fee is taken back** once, by
  finance and never by support, leaving the shop owing nothing in the
  ledger; **a monthly bill is built from completed sales only** (two
  completed sales billed; a delivered sale still in its problem window, a
  declined and a cancelled one not), once per shop and month, a draft
  hidden from the shop, the late sale on the next month's bill and the
  first bill unchanged; **paying a bill**: not before it is sent, sent with
  its overdue rule, MarkX's details from the setting (never more than 300
  characters), paid once by telebirr, the ledger agreeing; a reminder on
  the due day, the pause seven days later (offers hidden, carts and
  checkout refused), lifted when paid; a bill never changes once made, and
  a draft is never marked paid; a fee taken back after its bill was sent is
  credited on the next bill; the daily reconciliation covers fees taken back
  and paid bills, and finds them when the ledger disagrees.
- **Tests changed, none weakened:** `tests/worker/test_worker.py` (the two
  new jobs in its exact list of jobs; fails on the old code), the web's
  `menu.test.ts` for shops and staff (the new screens in their exact lists),
  `notifications.test.ts` (the four new messages, and a bill message leads
  to the bill) and `e2e/admin-queues.mjs` (the two new items in the exact
  menu). On the old code the six changed web tests fail.
- **Web unit tests:** `src/lib/bills.test.ts` (new, 6: a rate as a
  percentage, a bill's month in both languages, the rate and the cap staff
  type, where a bill stands, the fee line before and after acceptance; on
  the old code the file cannot load).

## D-117 Founding shops get 3 months free, then 3% (F-34, decided by the founder on 8 December 2026)

**The founder's decision on F-34** (8 December 2026). **It replaces
P-116-8** ("no founding-seller exemption") **and departs from the
blueprint's founding offer for MarkX's fee** (B.8's "zero commission on
direct orders", and J.7's and K.2's "founding sellers pay only the payment
provider's cost for six months"): founding shops pay no fee for 3 months,
then 3%, as the founder decided. **Follows** D-042 (the rate copied onto
each line at placement), D-045 (the fee charged at completion), D-099 (the
cap), D-109 (older tests run with the setting as they were written) and
D-116 (the versioned, append-only fee rules and the monthly bills). The
blueprint file itself is left as it was, as AGENTS.md requires; this entry
is the record. **Accepted.** 9 December 2026, branch
`claude/optimistic-bell-cauatl`, from `main` at `248b1c5` (the merge of
pull request #24, D-116) with the complete history. **One migration,
`0029`, forward-only: a new kind of fee rule (`founding`) with its checks
and a one-per-shop index, one new column (`fee_charges.free_rule_id`) with
its check, and, for the shops already approved, their free months. No
order, fee, bill or ledger entry is changed and nothing is deleted; the
only existing rows changed are the shops marked as founding shops. MarkX
moves no customer's money. Nothing deployed: no server was reached; no
account or paid resource was made.**

### What the founder asked (8 December 2026)

"Every shop approved during MarkX's founding period pays no fee on sales
completed in its first 3 months after approval, then the normal 3%. The
founding period ends on a date staff can change in Settings: 31 March 2027
(PROVISIONAL). The free months (3) are a setting too.

- It uses the existing versioned fee rules and never changes past orders or
  past bills.
- Before accepting an order, a shop in its free period sees a fee of 0 birr,
  and the date its free period ends.
- Monthly bills show the free period clearly and never charge a free sale.
- Shops already approved, including Samson Mobile, count as founding shops
  from their approval date."

### 1. The rule, as built

- **Two settings** (Settings; changed by the super administrator, like
  every setting outside the risk limits, and audit-logged):
  `billing.founding_period_ends`, a date, **2027-03-31** (P-117-1), typed as
  YYYY-MM-DD between 2026-01-01 and 2099-12-31, a new kind of setting that
  the Settings screen shows with a date picker; and
  `billing.founding_free_months`, **3**, from 0 to 12 (P-117-4), where 0
  gives no free months. Both are described in English and Amharic.
- **A founding shop** is one approved on or before the founding period's
  last day, Addis Ababa time, while the free months are above 0. At its
  approval it becomes a founding shop (`sellers.is_founding`, a column that
  existed since migration 0001 and was unused until now) and gets **one fee
  rule of the new scope `founding`**: 0%, no cap, in force from the moment
  of approval to the end of its free months. A shop is approved only once,
  so its free months never start again.
- **Counting the months (P-117-2):** to the end of the day, Addis Ababa
  time, with the same day number three calendar months after the approval
  day; a day the month lacks becomes that month's last day. Approved on 9
  December 2026: free through 9 March 2027. Approved on 30 November 2026:
  free through 28 February 2027.
- **Completion decides**, as the founder's words say ("sales completed in
  its first 3 months"). An order is placed exactly as before: the
  marketplace-wide rule (3%) and its cap are copied onto its lines (D-042,
  D-099). When the sale completes while its shop's founding rule is in
  force, its fee is 0: nothing goes to the ledger, the part's commission is
  0, and the fee charge names the founding rule (`fee_charges.free_rule_id`).
  A sale completed after the free months pays the fee copied at placement,
  including a sale placed inside them.
- **It is a version of the existing fee rules.** The founding rule is a row
  of `commission_rules`, which is append-only (D-116: a trigger, and the
  application's role has no right to change or delete): it is never
  changed or deleted. The database allows one per shop (a unique index)
  and requires 0%, no cap and an end (a check). It is never picked when an
  order is placed (`orders.service.commission_rate` looks only at the
  seller, plan, category and marketplace-wide scopes). Because each shop's
  rule is fixed at its approval, **a later change of either setting
  applies to shops approved afterwards, and no shop's free months ever move
  (P-117-3).**
- **No past order or bill changes:** placement is unchanged; a fee already
  charged, a bill already made and the ledger are never touched; the
  database refuses a free sale with a fee (`ck_fee_charges_free_costs_nothing`).
- Founding rules are for direct orders, the only kind MarkX has; Protected
  checkout (Release 2) will need its own reading.

### 2. Shops already approved, Samson Mobile among them

When migration `0029` runs, every shop already approved (approved, with a
verification time) whose approval day, Addis Ababa time, is on or before
31 March 2027 is marked a founding shop. If its free months, counted from
its approval day (P-117-2), have not ended, it gets its founding rule, **in
force from the moment the migration runs** until they end. The rule starts
then, not at the approval, because a rule is never backdated (P-116-2): a
fee charged before was right under the rules then in force, and it stays.
A shop whose free months had already ended is marked, and gets no rule. The
migration uses the settings' first values (31 March 2027 and 3 months):
the settings do not exist before it.

**Samson Mobile is not in this repository: its approval day, and whether
it is approved on the server, are UNKNOWN.** The migration treats it like
any other approved shop: approved on 9 December 2026, for example, it
would be free through 9 March 2027.

**Whether migration `0028` (D-116, the 3% fee) already runs on the server
is UNKNOWN.** If it does, sales a founding shop completed between `0028`
and `0029` were charged 3% and stay on its next bill (the founder's rule:
past orders and bills never change). Staff's tool takes a fee back only
for a refund or a return; there is no tool to take back such fees. If
`0028` and `0029` reach the server together, this cannot happen.

### 3. What a shop sees

- **Before accepting**, above Accept on the order page: "Before you accept:
  MarkX's fee is ETB 0. Your free founding months last until 9 Mar 2027;
  if this sale completes after that day, the fee is ETB 555 (3% of the
  items)." The orders list shows 0 too. The API keeps
  `estimated_fee_santim` (now 0) and `fee_rate_bps` (still 300) and adds
  `fee_free_until` and `fee_after_free_santim`.
- **A sale completed free:** "No MarkX fee: this sale completed in your
  free founding months."
- **The Bills page:** "Your shop is a founding shop: MarkX charges no fee
  on sales completed until 9 Mar 2027. After that, the normal fee
  applies." Once they have ended: "Your free founding months lasted until
  9 Mar 2027; sales completed after that pay the normal fee."
- **On a bill:** each free sale is a line of ETB 0, "Free sale on order
  {code} (founding months)"; above the lines, "Free sales on this bill: 1
  (free founding months until 9 Mar 2027)"; a bill of free sales only
  says "Nothing to pay: the sales on this bill completed in your free
  founding months."

### 4. Monthly bills

- A free sale is a line of its own on the bill of the month it completed
  (`free`: true), at ETB 0, so the bill shows the free months; it never
  adds to the total. A bill mixing both lists the free sales at 0 and
  charges only the sales completed after the free months.
- **A month of free sales alone gets a bill of ETB 0 that lists them
  (P-117-5).** This changes P-116-3 ("no bill for a shop with nothing to
  bill; a zero fee is not a line") for founding shops' free sales only: a
  0% fee for any other reason is still not a line. Staff send such a bill
  like any other; it cannot be marked paid ("This bill has nothing to
  pay."), gets no reminder and never pauses the shop (D-116's rules, which
  act only on a total above 0).
- The API adds `free_sales` and `free_until` to a bill, `free` to a line,
  and `founding_free_until` to a shop's list of bills.

### 5. What staff see

- **"MarkX fee"** (`/admin/fees`) gains a section, "Founding shops' free
  months": each founding shop, the day its free months end, and "Free now"
  or "Ended". The versions list keeps the marketplace-wide rule only.
  `GET /admin/fees/rules` names the shop of a founding rule (`seller_id`,
  `shop_name`).
- **Settings** shows the two new settings; the date with a date picker.
- **The approval's audit entry** records when the shop's free months end
  (`founding_free_until`).
- **The daily reconciliation** (D-116) agrees with a free sale: its fee
  equals its part's commission (0), with nothing in the ledger.

### 6. Messages

Thirteen new messages on the website, each in English and Amharic (seven
for shops, six for staff), and the two settings' descriptions in both
languages. No new notification: the bill's existing messages carry no
amount. A native speaker's review of the Amharic is UNKNOWN.

### 7. PROVISIONAL values (THE FOUNDER MUST CONFIRM OR CHANGE THEM BEFORE MARKX GOES LIVE)

| Id | Value | Why |
| --- | --- | --- |
| P-117-1 | The founding period's last day: **31 March 2027**, Addis Ababa time, that day included (`billing.founding_period_ends`) | The founder's date, given as PROVISIONAL |
| P-117-2 | The 3 months are calendar months from the approval day, Addis Ababa time, through the end of the same day number three months later; a day the month lacks becomes its last day (approved on 30 November: free through 28 February) | "Its first 3 months after approval", read as calendar months of whole days where the shops are |
| P-117-3 | A change of either setting applies to shops approved afterwards; a shop's free months, fixed at its approval, never move, end early or start again | A rule is never changed (D-116), and a shop knows its free months from its approval day |
| P-117-4 | `billing.founding_free_months` from 0 to 12 | 12 stops a slip of the finger; 0 switches the free months off for shops approved afterwards |
| P-117-5 | A month of free sales alone gets a bill of ETB 0 listing them, sent by staff like any other, never paid, reminded or paused | "Monthly bills show the free period clearly" |

The founder's own values are not PROVISIONAL: **3 free months**
(`billing.founding_free_months`), **then 3%** (D-116's rule), on **sales
completed** in them, for **every shop approved during the founding
period**, the shops already approved counted **from their approval date**.

### 8. Tests and the older tests

**Measured:** the whole suite with the shipped 3 free months for every
test: **20 of the 2,463 tests fail** (2,443 pass), all of them written
before D-117: the 10 of D-116 (fees and bills), 3 of the commission cap
(D-099), 3 of completion (the fee charged and posted, and two that break
the fee's ledger posting to stop one completion), and one each in
checkout, problems, exports and the operations watch (which also breaks
the ledger posting). Each approves a shop moments before its sale
completes and expects the sale's fee, a bill of it or its ledger entry;
with the free months the sale is free, as it should be.

As in D-109, **the tests written before D-117 run with the free months at
0**, a value the setting allows: `tests/conftest.py` gains one autouse
fixture that stores `billing.founding_free_months = 0` at the start of
every test, unless the test carries the marker `founders_free_months`,
which runs it with the shipped 3. Each older test runs unchanged and checks
exactly what it checked. The code ships 3; the fixture sets only the test
database. **No existing test or check was changed or weakened:** apart from
that fixture and its marker in `tests/conftest.py`, no file under `tests`,
`e2e`, `.github` or `infra` changed; the web's `src/lib/bills.test.ts`
gains 5 tests (its import line names the new helpers) and its 6 older tests
are unchanged.

- **New, each failing on the old code (`main` at `248b1c5`) and passing on
  the new:** `tests/api/test_d117_founding_free_months.py`, 8 tests, with
  the marker: the founder's 3 months and the founding period's day are
  settings, described in both languages, and the months are counted in
  Addis Ababa days (9 December 2026 → through 9 March 2027; 30 November →
  through 28 February); **a sale completed in the free months costs
  nothing** (the shop saw ETB 0, the day they end and ETB 555 after them;
  the order still carries 3%; the charge is 0 and names the founding rule;
  nothing in the ledger; the reconciliation agrees); **a sale completed a
  minute after them pays 3%** (ETB 555) although it was placed inside them;
  **a shop approved after the founding period pays from day one** (and the
  day refuses an impossible date, and only the super administrator changes
  it); **a bill mixing both is correct** (a free sale at 0 and a sale after
  the free months at ETB 630; total ETB 630; sent, seen by the shop, paid,
  the ledger agreeing); a month of free sales alone gets a bill of ETB 0
  that cannot be paid, reminds nobody and pauses nothing; **shops already
  approved count from their approval day** (four shops approved before the
  change: two still inside their free months get them, counted from their
  approval; one whose months had ended is marked a founding shop without
  free months left; one approved the day after the period is not a
  founding shop; a fee and a bill made before stay unchanged; the next sale
  is free); a shop's free months never move when the settings change, and
  the database refuses to change, delete, duplicate or charge them.
  On the old code the file cannot load (`markx.billing.founding` does not
  exist); with a stand-in for that module (its date sum, and a lookup that
  finds no founding rule) **all 8 fail**: 3 at once (the settings do not
  exist), and 5 in their set-up, because the old code has no founding
  period to set (`setting_not_found`). With that set-up let through for
  the proof only, all 8 fail on the old code's own behaviour: the two
  settings do not exist, approval makes no founding shop and no founding
  rule, a month of founding sales is billed ETB 555 instead of ETB 0, and
  there is no migration `0029`.
- **Web unit tests:** `src/lib/bills.test.ts`, 5 new (the fee line before
  and after acceptance for a founding shop, the last free day in Addis
  Ababa, whether the free months still run, a bill of free sales told from
  one with a credit); on the old code these 5 fail and the 6 older ones
  pass.
- **CI's dependency audit:** this pull request's first run, CI #214,
  failed its Python audit on 30 advisories published since `main`'s last
  run, all against `filelock` 4.2.10. `filelock` reaches MarkX only through
  `pip-audit`'s own cache, a development tool; the API image installs no
  development tool. `apps/api/uv.lock` now holds 4.3.3 (the advisories are
  fixed from 4.3.0); `pyproject.toml` and the audit are unchanged, and
  nothing was allowed or skipped.
- Full results: DEVELOPMENT_STATUS, "Tests executed", 9 December 2026
  (D-117).

**Changed files.** API: `markx/billing/founding.py` (new), the billing
service and routes, `markx/orders/` (the service, the views and their
schema), `markx/payments/models.py`, `markx/sellers/service.py`,
`markx/core/` (`settings_store.py`, `settings_am.py`), migration `0029`
(new), both OpenAPI copies, `uv.lock` (only `filelock`, 4.2.10 to 4.3.3,
for CI's audit); `tests/conftest.py` (the fixture and its marker) and one
new test file. Web: the shop's order page and Bills page,
`BillView`, the staff's "MarkX fee" page, the Settings form (a date),
`src/lib/bills.ts` and its test, both message files, the generated schema.
Documents: this entry, F-34 marked decided, D-116's P-116-8 row,
`docs/DEVELOPMENT_STATUS.md`, `docs/HANDOFF.md`. Migration `0028` is not
edited: its comment says what `0028` itself does.

## D-118 The dark green header and its side menu; "Become a seller" everywhere; anyone signed in may apply to sell (the founder's request of 9 December 2026, part 1 of 2)

**The founder's request of 9 December 2026, part 1** (part 2, email and
password sign-in, is a separate branch and pull request, not merged without
an independent review). **The founder's decision in it: anyone signed in
may apply to sell; staff still review every application exactly as today.
It replaces the blueprint's "onboarding is invite-only at launch" (B, D.3
and S-01).** The blueprint file itself is left as it was, as AGENTS.md
requires; this entry is the record. **Follows** D-017, D-018 and D-019
(the application, staff approval and the single-use invitation), D-109 and
D-117 (older tests run with a setting as they were written), D-100 (axe in
the journeys) and D-113 (white and green). **Accepted.** 9 December 2026, branch
`claude/loving-euler-8vhbkr`, from `main` at `5c3b277` (the merge of pull
request #25, D-117) with the complete history. **One migration, `0030`,
forward-only and data only: if the server has stored "invitations on", it
is switched off, with an audit entry. No table or column is added or
changed and nothing is deleted. MarkX moves no customer's money. Nothing
deployed: no server was reached; no account or paid resource was made.**

### What the founder asked (9 December 2026)

1. "Header: a dark green bar with a three-line menu button on the left, and
   MarkX's own logo in white. Do not copy any other company's logo, arrow
   or swoosh."
2. "Tapping the three lines opens a side menu, like the big shopping apps:
   Shop by category (every category, opening to its products), Your
   account, Your orders, Cart, Become a seller (or "Your shop" for someone
   who already sells), Language (English / አማርኛ), Help, and Sign in or
   Sign out. It works on phones, closes with a tap outside it or the back
   gesture, and passes the accessibility check."
3. "'Become a seller': in the side menu, on the account page, and on the
   sign-in page ('Sell on MarkX'). It opens the existing seller
   application. If applying to sell needs an invitation today, let anyone
   signed in apply instead (founder decision); staff still review every
   application exactly as today."

### 1. The header

- **The shop's header** (every page under `(shop)`: home, search,
  categories, products, shops, cart, checkout, orders, account, sign-in,
  Help) is a **dark green bar** (`bg-pine`, the founder's dark green of
  D-113) with white text. On the left, **the menu button: three lines**
  (an SVG of three strokes) **and the word "Menu"** ("ምናሌ"), so it is named
  by what it shows. Beside it, **MarkX's own mark in white**: the wordmark
  of blueprint I.3, "Mark" and the tick crossed by a short stroke, drawn by
  MarkX's own code (`Wordmark`, a new `white` variant: the tick takes the
  text's colour). No other company's logo, arrow or swoosh is copied.
- The language switch, the search box (its button white with dark green
  text on the bar) and, on wide screens, Cart, Your orders and Your
  account (or Sign in) stay where they were. The tibeb line stays under
  the bar. The bottom bar on phones is unchanged.
- On the dark bar the focus ring is white, so a keyboard user sees it;
  inside the white menu it stays dark green.
- The seller dashboard and the staff desk keep their own dark green bars
  and menus, unchanged.

### 2. The side menu

- **A native modal dialog** (`<dialog>`, opened with `showModal()`): the
  page behind it is dimmed, inert and does not scroll; focus moves into the
  menu and stays there; the menu button says whether it is open
  (`aria-expanded`) and which dialog it opens (`aria-controls`).
- **Its items, in the founder's order:** "Shop by category": **every active
  category of the public tree** (the API's `/catalog/categories`, in the
  page's language), children under their parent and indented, each opening
  its own page with its products (`/c/{slug}`); then Your account, Your
  orders, Cart, **Become a seller** (for someone without a shop) or **Your
  shop** (for someone with one), **Language** (English, አማርኛ; the current
  one ticked; the same page in the other language, remembered like the
  header's switch), **Help**, and **Sign in** or **Sign out** (signing out
  from the menu, as from the account page). Signed in, the menu also says
  "Signed in as +2519…".
- **"Your shop"** is offered to anyone who is a member of a shop, an
  application in progress included, as the account page's "My shop" button
  already was; it opens `/seller`, which takes them to their dashboard.
- **It closes** with the close button, **a tap outside it** (on the dimmed
  page), **the back gesture** (opening it adds a history entry at the same
  address, so "back" closes the menu instead of leaving the page; closing
  it any other way takes that entry back), and Escape. A link in it closes
  it and opens the page in place of the menu's entry, so "back" from a
  category returns to the page the menu was opened on.
- **Without JavaScript** the menu does not open (a dialog needs it); the
  bottom bar and the pages' own links still work. Search keeps working
  without script, as blueprint F.1 requires.
- **Its weight:** about 2 KB more script (the menu) and 2 KB more page per
  page; every page is still within D-055's budget (CI measured `main` at
  175 to 179 KB of 210 before this change; the menu's own measurement is
  in "Tests executed").

### 3. "Become a seller"

- **In the side menu** (above), **on the account page** (a "Sell on
  MarkX" box, with a green "Become a seller" button, for anyone without a
  shop), **on the sign-in page** (a "Sell on MarkX" box: a visitor reads
  "Want to sell? Sign in, then apply. MarkX staff review every
  application before a shop opens.", and its button takes them through
  sign-in to the application; someone signed in without a shop goes
  straight to it), and on the new Help page. Each opens **the existing
  seller application** (`/seller`), unchanged.
- **Applying needed an invitation** (the setting `sellers.invite_only`,
  on since D-019). **Now anyone signed in may apply:** the setting is off
  by default, and its description says so in both languages. **Staff
  review every application exactly as before:** a draft is invisible to
  staff; a submitted application waits in the queue; staff check each
  document and approve (with a level) or reject; nothing is sold before
  approval. One application at a time per person and the limit of 5
  new applications an hour per account are unchanged.
- **A super administrator can switch invitations on again** under Settings
  (audit-logged, like every setting); then only invited numbers may apply,
  as before, and the "by invitation" text shows again. Operations staff
  cannot change it (it is not a risk limit).
- **A rejected applicant may apply again** while invitations are off, and
  staff review that application like any other (P-118-2). F-05's rule (a
  rejected applicant needs a fresh invitation) applies whenever
  invitations are switched on.
- **The server:** migration `0030` reads the stored setting. If the server
  stored `true` (for example, someone saved it under Settings), it is set
  to `false` and an audit entry records it (`setting.change`, by the
  system, before `true`, after `false`). A stored `false`, or no stored
  value (the code's default then applies), is left alone. **Which of these
  the server holds is UNKNOWN**: no server was reached.

### 4. Help

The menu's "Help" opens a new page, `/help`, in both languages: short
answers on ordering, paying and receiving, a problem with an order (with
the problem window from its setting), selling on MarkX (with "Become a
seller") and signing in, and **how to reach MarkX**. The contact is a new
setting, `support.contact`, **empty until the founder fills it in**
(P-118-1, up to 300 characters, super administrator only); while it is
empty the page says "MarkX's support contact is not published yet." The
page reads both from a new public endpoint, `GET /api/v1/help`
(`support_contact`, `problem_window_hours`). The page is in the
every-page accessibility sweep.

### 5. Messages

All new text is in English and Amharic: the menu's 16 labels, the Help
page's 15 texts, the account page's "Sell on MarkX" box (3), the sign-in
page's (2, with the existing "Sell on MarkX"), and the two settings'
descriptions. A native speaker's review of the Amharic is UNKNOWN.

### 6. PROVISIONAL values (THE FOUNDER MUST CONFIRM OR CHANGE THEM BEFORE MARKX GOES LIVE)

| Id | Value | Why |
| --- | --- | --- |
| P-118-1 | MarkX's support contact for the Help page (`support.contact`): **empty**, so the page says it is not published yet, until the founder types MarkX's Telegram username or phone number under Settings | No contact of MarkX's is in this repository; an invented one would mislead |
| P-118-2 | **A rejected applicant may apply again at once** while invitations are off; staff review the new application like any other. One application at a time and 5 an hour per account still apply, and staff can switch invitations on again | "Anyone signed in may apply"; the cheapest safe rule, with the limits that already exist |

The founder's own decision is not PROVISIONAL: **anyone signed in may
apply to sell, and staff review every application.**

### 7. Tests and the older tests

As in D-109 and D-117, **the tests written before D-118 run with
invitations on, as they were written**: `tests/conftest.py` gains one
autouse fixture that stores `sellers.invite_only = true` at the start of
every test, unless the test carries the marker `founders_open_applications`,
which runs it as MarkX ships (off). Each older test runs unchanged and
checks exactly what it checked. **No existing test or check was changed or
weakened:** apart from that fixture and its marker, no existing file under
`tests` changed; in `e2e`, `every-page-a11y.mjs` gains `/help` in its
visitor's list, and `journeys.yml` gains one step for the new journey.

- **New, each failing on the old code (`main` at `5c3b277`) and passing on
  the new:** `tests/api/test_d118_open_applications.py`, 10 tests, with the
  marker: anyone signed in may apply without an invitation (eligibility and
  a created application); a visitor and a staff session still cannot apply;
  **staff review every application exactly as before** (an incomplete one
  cannot be sent; a sent one waits for staff; the shop's page appears only
  after approval); a rejected applicant may apply again and is reviewed
  again; a super administrator can switch invitations on again (operations
  staff cannot; then an uninvited number is refused with
  `invitation_required` and an invited one may apply; the change is
  audit-logged); the setting's description in both languages; the
  migration turns a stored `true` off with its audit entry and leaves a
  stored `false` and an unset switch alone; the Help endpoint shows the
  contact once the founder fills it in (empty first; operations staff
  cannot change it; 301 characters refused); the contact's description is
  PROVISIONAL in both languages.
- **Web unit tests:** `src/lib/side-menu.test.ts`, 10 tests: every active
  category listed in order with its depth and link, a category switched off
  left out with its children; the items for a visitor, a buyer and someone
  who sells, and where each leads; every label in both languages; the
  language links; the header's dark green bar, the menu button left of the
  white mark, three lines, a dialog.
- **A browser journey on a 360-pixel phone with a touch screen,**
  `e2e/side-menu.mjs`, in `journeys.yml`: the header's colours, the button
  left of the white mark; the menu lists every category the API lists and
  every item; axe finds nothing with the menu open, in English and in
  Amharic; a tap outside, the back gesture, Escape and the close button
  close it, staying on the page; "Phones" opens its products and "back"
  returns; Help; Amharic from the menu, remembered; "Sell on MarkX" on the
  sign-in page; a new phone, signed in, opens the application from the
  menu, the account page and the sign-in page, **with no invitation**;
  Sign out from the menu; a demo shop sees "Your shop", which opens its
  dashboard.
- **Why the fixture:** run without it (a scratch copy of the change), the
  whole suite had 5 older tests fail, each written for invitations on: four
  in `test_seller_onboarding.py` (an invitation needed at launch, for one
  phone number, used once, revoked or expired) and one in
  `test_admin_tools.py` (the stored switch stays on after operations staff
  are refused). With the fixture they run as written and pass.
- Full results: DEVELOPMENT_STATUS, "Tests executed", 9 December 2026
  (D-118).

**Changed files.** API: `markx/help/` (new: the endpoint and its schema),
`markx/main.py`, `markx/core/` (`settings_store.py`, `settings_am.py`),
`markx/sellers/` (comments only in `service.py` and `router.py`),
migration `0030` (new), both OpenAPI copies; `tests/conftest.py` (the
fixture and its marker) and one new test file. Web: `SiteHeader`,
`SideMenu` (new), `Wordmark`, `LanguageSwitch`, `SearchForm`, the shop's
layout (the categories and the person for the menu), the Help page (new),
the account and sign-in pages, a comment in the seller entry page,
`globals.css`, `src/lib/side-menu.ts` and its test (new), both message
files, the generated schema; `e2e/side-menu.mjs` (new),
`e2e/every-page-a11y.mjs` (`/help`), `.github/workflows/journeys.yml` (the
new step). Documents: this entry, F-05's note, `docs/DEVELOPMENT_STATUS.md`,
`docs/HANDOFF.md`.

## D-119 Email and password for everyone, Telegram second; staff sign-in unchanged (the founder's request of 9 December 2026, part 2 of 2)

**The founder's request of 9 December 2026, part 2** (part 1 is D-118,
merged). **The founder's decision in it: email and password become the
main way to sign in and to make an account, for buyers and sellers alike,
until a real domain allows email messages and Google sign-in. It replaces
"Telegram only" (decision SI-1, D-101); Telegram stays as the second way.
Staff keep their current, stronger sign-in, unchanged.** It departs from
blueprint D.2 ("Identify people by phone number ... with no email"; "Sign-in
by SMS code or by Telegram"); the blueprint file itself is left as it was,
as AGENTS.md requires, and this entry is the record. **Follows** D-101
(Telegram sign-in), D-093 (connecting Telegram), D-089 (the sign-in
limits), D-085 and D-111 (Turnstile), D-098 (the not-your-own-shop rule),
D-099 (the per-buyer limits), D-108 (guest checkout and its limits per
network address), D-115 (digital items) and D-118 (anyone signed in may
apply to sell). **Proposed, NOT merged:** sign-in is security work, so an
independent review comes first, as the founder asked. 9 December 2026,
branch `claude/loving-euler-8vhbkr-part2`, from `main` at `f28a9c8` (the
merge of pull request #26, D-118) with the complete history. **One
migration, `0031`, forward-only: new columns, one new table, and
`users.phone` may now be empty. No existing row is changed and nothing is
deleted. MarkX moves no customer's money. Nothing deployed: no server was
reached; no account or paid resource was made; MarkX sends no email.**
Raises F-35 (OPEN; a recommendation given). **Fixed after the outside
review, 10 December 2026 (section 11):** a stranger could lock a person out
(D1), and staff recovery could hand an account to a recycled number (D2);
migration `0032`; P-119-4 and P-119-8 changed, P-119-13 to P-119-22 added.

### What the founder asked (9 December 2026)

1. "One sign-in page and one registration page for everyone, simple and
   clean: 'Continue with email' (green, the main button), 'Continue with
   Telegram', and a link to create an account. A seller is the same
   account, after an approved application."
2. "Registration: name, email and password. Email addresses are unique and
   compared without regard to capital letters. Passwords are stored the
   way the project stores staff passwords, with a sensible minimum length
   (PROVISIONAL)."
3. "There is no domain yet, so MarkX cannot send email. Mark every email
   'not yet confirmed', so it can be confirmed once email works. 'Forgot
   password' works now through a connected Telegram account, or through
   staff, with a staff tool that is logged and follows the
   not-your-own-shop rule. Say clearly on screen how to recover an
   account."
4. "Someone who already signs in with Telegram can add an email and
   password from their account page, and someone with an email account can
   connect Telegram. One person never ends up with two accounts by
   accident."
5. "Safety: the same answer for an unknown email and a wrong password;
   limits on attempts per account, per address and per network, like the
   existing sign-in limits; and the existing session and request-forgery
   protections. A real server must allow email sign-in while every other
   safety check stays as it is."
6. "Staff keep their current, stronger sign-in, unchanged."

### 1. One sign-in page and one registration page

- **`/sign-in`**, for a visitor, top to bottom: the email address and the
  password, **"Continue with email"** (white on the founder's green, the
  main button) and "Forgot password?"; then, where the server has Telegram,
  "or", **"Continue with Telegram"** (outlined: the second way, the same
  Telegram sign-in as D-101) and one line for people whose account was made
  with an email address (section 4); then **"New to MarkX? Create an
  account"**. Below them, as before: the SMS form (only while the server
  has SMS on; it is off on a real server, D-101), "Order as a guest"
  (D-108) and "Sell on MarkX" (D-118). The line at the top names Telegram
  only where the server offers it.
- **`/register`**: "Your name", "Email address" and "Password" (with the
  shortest length allowed, which the page asks the API), the Turnstile
  check when the server has a site key (its own action, `register`),
  **"Create account"**; then "or" and "Continue with Telegram", and
  "Already have an account? Sign in". Where the server has Telegram, a note
  before the form tells people who already use MarkX with Telegram that
  they have an account (section 4). The person is signed in at once and
  lands on the account page. A note says the address stays "not yet
  confirmed" and how to recover the account (Telegram where the server has
  it, MarkX support otherwise).
- **A seller is the same account:** "Become a seller" (D-118) opens the
  application from it; once staff approve, the same account has "Your
  shop". Nothing about shops changed.
- **Signed in with email and no phone number**, the header, the side menu
  and the account page name the person by the email address ("Signed in
  as …"); with a phone number, by the number, as before.

### 2. Registering, and the passwords

- **A name** (1 to 100 characters, spaces tidied), **an email address**
  (the usual name@example.com form in plain letters and digits; at most 254
  characters, 64 before the `@`) and **a password** (from the minimum, 10,
  PROVISIONAL P-119-1, a setting of 8 to 64, up to 256 characters). A
  password with fewer than three different characters, one of a short list
  of the commonest passwords, or the address itself (or its part before the
  `@`) is refused as too easy.
- **One account per address, whatever its capital letters:** the address
  is stored in lower case, and the database refuses an address not in
  lower case and a second account with the same one
  (`ck_users_email_lower_case_format`, `uq_users_email`).
- **Stored as staff passwords are:** Argon2id
  (`markx.core.security.hash_password`), never the password itself; staff
  passwords keep their own minimum of 12. An address always comes with a
  password and a password with an address
  (`ck_users_email_comes_with_a_password`). Every account still has a
  phone number or an address (`ck_users_phone_or_email`); an account made
  with email has no phone number until Telegram confirms one.
- **Registering while signed in is refused** (`already_signed_in`), so
  nobody makes a second account from inside the first.
- **Limits:** the Turnstile check when the server has one (the same switch
  as every other bot check, D-111), and 20 new accounts per network address
  an hour (P-119-7). Registering says when an address "already has an
  account" (P-119-9): the person must learn it, and the limits slow anyone
  trying many addresses.
- **Audit and notices:** `account.created` (method `email`, the address
  masked: `a…@example.com`); every email sign-in, `auth.password_sign_in`;
  a sign-in while another session of the account is open tells the person
  (`auth.new_sign_in`), as for Telegram and SMS.

### 3. "Not yet confirmed", and "Forgot password"

- **Every address is "not yet confirmed"** (`users.email_confirmed_at`
  empty, and nothing sets it yet): the account page shows the address with
  a "Not yet confirmed" badge and says why ("MarkX cannot send email yet.
  Your address will be confirmed once it can."). The column is there so
  addresses can be confirmed once email works.
- **`/forgot-password` says, in two numbered ways, how to recover** ("MarkX
  cannot send email yet, so no reset link comes by email"):
  1. **With Telegram:** "If your account is connected to Telegram,
     continue with Telegram below. You are signed in at once; then, on
     your account page under 'How you sign in', choose a new password. The
     old one is not needed." For 30 minutes after a sign-in with the
     account's own Telegram account (P-119-11), that session may choose a
     new password without the old one; an older session needs the old
     password, or a new Telegram sign-in. Where the server has no Telegram,
     this way says so and points to the second one.
  2. **With MarkX support:** "No Telegram on your account? Contact MarkX
     support. A member of staff checks that the account is yours, then
     gives you a one-time recovery code that works for a short time. Enter
     it below with your email address and a new password." MarkX's support
     contact (P-118-1, D-118) is shown when the founder has filled it in;
     until then the page says it is not published yet.
- **The staff tool, `/admin/accounts` ("Account recovery")**, as first
  built (**changed by section 11:** no phone number, the account's own
  order history checked, no code for an account with Telegram, 16 digits,
  a 48-hour wait, a second approval, wrong tries no longer end a code), for
  the roles that handle cases (super administrator, operations, support):
  find an account by its email address (shown: the name, the phone number
  masked, whether Telegram is connected, when it was made, its shops,
  whether it is staff, whether a code is open; the look-up itself is
  logged, `account.recovery_lookup`), then **"Make a recovery code"**:
  eight digits, shown once, valid for 30 minutes (P-119-8), five tries, one
  open code per account (a new code ends the old one). **Logged**
  (`account.recovery_code_issued`, never the code), and the person is told
  in the app (`auth.recovery_code_issued`). **The not-your-own-shop rule
  (D-098):** a member of staff may not make a code for a member of their
  own shop, nor for their own account. **Never for a staff account**
  (P-119-10): staff recover through the staff process. Never for a blocked
  account. Staff never see or choose the password.
- **A new password ends the other sessions.** Changed on the account page
  (with the current password, or within the 30 minutes after a Telegram
  sign-in): every other session ends, any open recovery code ends, it is
  logged (`account.password_changed`, with how it was proved: the current
  password or Telegram) and told (`auth.password_changed`). Set with a
  recovery code: every session of the account ends, this browser is signed
  in, it is logged (`account.password_recovered`, method `staff_code`) and
  told (`auth.password_changed`). A wrong or used-up code gets one answer
  whatever is wrong.
- The account page names Telegram as the way to recover only where the
  server can connect Telegram; elsewhere it names MarkX support. Under the
  password form, "Forgot it?" names a Telegram sign-in only where it opens
  this same account (its Telegram connected, on a server with Telegram),
  and MarkX support otherwise.

### 4. One account, two ways in

- **A Telegram account adds an email address and a password** on the
  account page ("How you sign in"): the same account, now with both ways
  in (`POST /me/email`; logged, `account.email_added`; told,
  `auth.email_added`).
- **An email account connects Telegram** with the existing connection
  (D-093). Signing in with that Telegram account then opens the same
  account; Telegram confirms its phone number, which the account takes
  (`account.phone_added`).
- **Refused, so the account page never makes a second account:** an
  address another account has (`email_in_use`), a Telegram account another
  account has (D-093), an address on an account that has one
  (`email_already_added`), and making an account while signed in. Adding
  an address or changing a password: ten tries an account an hour.
- **Where MarkX cannot tell, the pages say so first.** Nothing ties an
  email account to a Telegram account MarkX has never seen with it. So a
  person who, signed out, takes the other way makes a second account: an
  email account whose owner continues with Telegram before connecting it,
  or a Telegram user who uses "Create an account". Every account made
  before D-119 is a Telegram account, so the second case is the likely
  one. Where the server has Telegram, the registration page tells people
  who already use MarkX with Telegram, before its form, that they have an
  account and how to add an email address to it; the sign-in page says,
  under "Continue with Telegram", that an email account opens with Telegram
  only once Telegram is connected on its account page. **What this does not
  stop:** a person who ignores both. Such a second account keeps the
  Telegram account and its number, or the email address, so it cannot then
  be added to the first, and no staff tool moves it. F-35 asks the founder
  whether a Telegram sign-in should ask before it makes a new account, with
  a staff tool for this case.

### 5. Safety

- **The same answer for an unknown address and a wrong password:** 401,
  `email_password_invalid`, the same body, the same work (one Argon2id
  check, against a stand-in hash when the address has no account) and the
  same counting.
- **Limits, like the other sign-ins' (D-089, D-101), all PROVISIONAL:**
  per account per network address, 5 wrong passwords and then a 15-minute
  pause (P-119-2, P-119-3); per account from everywhere, 20 wrong
  passwords an hour (P-119-4); per network address, 60 attempts an hour,
  right or wrong, sign-ins, new accounts and recovery codes together
  (P-119-5); per network, 300 an hour (P-119-6), a network being the first
  three parts of an IPv4 address or the /64 of an IPv6 one, as for the SMS
  share per network (P-101-7). An unknown address is counted exactly like
  a known one. A wrong current password on the account page counts as a
  wrong password. (**Changed by section 11:** the count from everywhere
  slows down instead of pausing, a known browser is never stopped by
  others, and a wrong current password pauses only its session.)
- **The existing session and request-forgery protections:** the same
  customer session as every other sign-in (an HttpOnly cookie, a fresh
  token at every sign-in, the old one ended), and every request that
  changes data passes the same request-forgery check. Each new session
  records how it was signed in (`sessions.sign_in_method`).
- **A real server allows email sign-in, and every other check stays:**
  there is no switch for email; with the production settings the other
  checks (the bot check, Secure cookies, the trusted proxies, SMS off and
  so on) are exactly as before (tested).
- **Buying with no confirmed phone number (P-119-12).** Before D-119 every
  account had a confirmed phone number, so the buying limits were per
  account and "each account needs its own verified phone number" (D-099,
  from D.2) stopped one person from multiplying them. An email address is
  not confirmed, and one person could make many accounts. So **until
  Telegram confirms a number, an account is held to a guest's limits as
  well**: it always counts as a brand-new buyer (AD-13; P-108-2 and
  P-108-3), whatever its age; and the orders of all such accounts from one
  network address are counted together, with the values guest orders use
  (D-108): 3 open orders (P-108-4), the units waiting for the shop's
  answer (5 of one offer, P-099-3; 10 of one shop, P-099-4), and 30
  checkout attempts an hour (P-108-5). Guest orders keep their own count;
  an account with a confirmed number counts in neither. The order keeps a
  keyed hash of the network address (`orders.buyer_network_hash`), never
  the address. A refusal says nothing about whose orders they are
  (`unconfirmed_network_limit`, in both languages). Connecting Telegram
  ends all of this.

### 6. Staff sign-in, unchanged

Staff still sign in exactly as before (D-101): with Telegram, then their
password and their authenticator code; with their phone number, password
and code without Telegram only while SMS is on. A session
signed in with email and password, or with a recovery code, is never
accepted for the staff step (`staff_telegram_required`); the staff sign-in
page tells such a session to sign in with Telegram and offers "Sign out". A
staff account cannot be recovered with a code.

### 7. Messages

Everything new is in English and Amharic: 106 new texts on the website
(61 for the email screens, 20 for the staff tool, 22 API refusals, 3
notifications in the app) and the 8 settings' descriptions. Outside the
app, the three new notices go out as every sign-in notice does (D-092):
MarkX's general message, the words staying in the app. Three existing
texts no longer said what is true and now do: "Signed in as {phone}"
(now an address or a number), Help's "Sign in with your Telegram account
... no password is needed", and the account page's "Telegram is only for
messages: you still sign in to MarkX with your phone code". A native
speaker's review of the Amharic is UNKNOWN.

### 8. What this leaves out, on purpose or for now

- **A digital item bought by an account with no phone number:** the shop
  sees the buyer's name and no number (D-115 shows a digital order's buyer
  by their own number), and the shop's list of customers, kept by phone
  number (S-11), leaves that buyer out. Nothing fails (tested). Whether a
  shop needs a number for such an order is UNKNOWN; connecting Telegram
  gives the account one.
- **Cancelling:** a guest's cancellations also pause their network address
  (D-108); an account with no confirmed number is paused per account only,
  as every account is. Its open orders and checkout attempts per network
  address are limited (section 5).
- **Seller invitations stay tied to phone numbers:** while invitations are
  on, an account with no phone number cannot use one. D-118 made them off
  by default; the value stored on the server is UNKNOWN.
- **Recovery through staff needs MarkX's support contact** on the page
  (P-118-1, empty): until the founder fills it in, "Forgot password" says
  the contact is not published yet.
- **A second account when someone takes the other way while signed out:**
  section 4 and F-35.

### 9. PROVISIONAL values (THE FOUNDER MUST CONFIRM OR CHANGE THEM BEFORE MARKX GOES LIVE)

| Id | Value | Why |
| --- | --- | --- |
| P-119-1 | The shortest password: **10 characters** (`auth.password_min_length`, 8 to 64) | Long enough against guessing, short enough to type on a phone |
| P-119-2 | **5 wrong passwords** for one address from one network address, then a pause | As the SMS code limits (D-089) |
| P-119-3 | The pause: **15 minutes** | Long enough to stop guessing, short enough for an honest person |
| P-119-4 | **20 wrong passwords an hour** for one address from everywhere (**changed by section 11:** they slow down, never pause) | Stops guessing spread over many networks |
| P-119-5 | **60 attempts an hour** from one network address (sign-ins, new accounts and recovery codes, right or wrong) | Many people share a mobile address |
| P-119-6 | **300 attempts an hour** from one network | The same, for a whole network |
| P-119-7 | **20 new accounts an hour** from one network address | Slows making accounts in bulk |
| P-119-8 | A recovery code is valid for **30 minutes** (**changed by section 11:** a day, once its 48-hour wait is over) | Time for staff to read it out, short if it leaks |
| P-119-9 | Registering says when an address **already has an account** | The person must learn it; the limits slow anyone trying many addresses |
| P-119-10 | **No recovery code for a staff account** | Staff recover through the staff process |
| P-119-11 | A Telegram sign-in stands in for the old password for **30 minutes** | Telegram has just proved who the person is |
| P-119-12 | An account with **no confirmed phone number** is held to a **guest's limits** too: brand-new whatever its age, and counted per network address with the guest values | Keeps D-099's protection when one person may make many accounts |

Other choices made the cautious way, also PROVISIONAL: a recovery code has
eight digits and five tries (**changed by section 11:** 16 digits, and wrong
tries never end it), and an account has one open code at a time; a
new password ends the account's other sessions; the recovery tool is for
the roles that handle cases; adding an address or changing a password is
limited to ten tries an account an hour; an account made with email takes
the phone number Telegram confirms; the notes where a second account could
start (section 4).

The founder's own decision is not PROVISIONAL: **email and password are
the main way in, for everyone; Telegram is the second; staff sign-in is
unchanged.**

**UNKNOWN:** a native speaker's review of the Amharic; how many people will
share one network address (P-119-5 to P-119-7, P-119-12); whether a shop
needs a phone number for a digital item bought by an account with none
(section 8); the stored invitation switch on the server (D-118).

### 10. Tests, and the existing tests changed

- **New, each failing on the old code (`main` at `f28a9c8`) and passing on
  the new:** `tests/api/test_d119_email_sign_in.py`, 36 tests: registering
  (an account signed in at once, the address in lower case and not
  confirmed, Argon2id, the audit entry; one account whatever the capital
  letters; the name, the address and the password checked; refused while
  signed in; the bot check and Turnstile's own action; the limit per
  network address); signing in (a new session each time); a wrong
  password; **an unknown address getting exactly a wrong password's
  answer**; **too many attempts** (per account per address, the pause
  counted the same for an unknown address, per account from everywhere,
  per address and per network); **recovery through Telegram** (an email
  account connects Telegram, signs in with it as the same account, takes
  the confirmed number, chooses a new password without the old one; the
  others are signed out; the 30 minutes); a new password needs the old one
  without Telegram; **recovery through staff** (the code, shown once,
  logged, told; one answer for a wrong or old code; five tries; the
  not-your-own-shop rule; never one's own or a staff account; only the
  roles that handle cases); **adding an email address to a Telegram
  account** (one account, both ways in); an address or a Telegram account
  of another person refused; **buying with no confirmed phone number**
  (counted per network address like guests, brand-new until Telegram
  confirms a number, the units and the checkout attempts per address; a
  digital item bought, the shop seeing no number); staff sign-in unchanged
  (an email session never stands in for the staff step); every server, a
  real one included, offers email with every other check unchanged; the
  database's rules; the settings PROVISIONAL in both languages. On the old
  code the file cannot be loaded (the recovery-code table does not exist);
  with that one import removed, all 36 fail (the new routes answer 404, the
  new fields and settings are missing, the database still requires a phone
  number).
- **Web unit tests:** `src/lib/email-sign-in.test.ts`, 19 tests: how a
  person is named, the refusals in words in both languages (the minimum,
  the pauses, the same words for an unknown address and a wrong password,
  every refusal code), the password hint, the recovery code, the pages'
  order (email, then Telegram, then "Create an account"), the green main
  button, the registration fields and the bot check's action, "not yet
  confirmed", the two ways to recover, Telegram named only where the server
  has it, each form sent only its own words, and the notes where a second
  account could start. On the old code the file cannot be loaded; with only
  its helper (`src/lib/email-sign-in.ts`) copied in, 16 of the 19 fail, and
  the 3 that pass test the helper itself.
- **A browser journey on a 360-pixel phone with a touch screen,**
  `e2e/email-account.mjs`, in `journeys.yml`: it **registers** (an address
  typed with capitals), sees "Not yet confirmed" and how to recover; signs
  out; a wrong password and an unknown address get the same words;
  "Forgot password?" names both ways; **signs in** (the address in
  capitals); **orders** the Tecno; **applies to become a seller** from the
  side menu and sends the application for review; staff approve it through
  the API, and the same account has "Your shop". axe on every page it
  opens; each fits 360 px. It cancels its order at the end, so the stock
  is back for the journeys after it. Its staff sign-in waits for an
  authenticator code nobody has used yet: CI's first run (Browser journeys
  #95) showed that otherwise its first attempt can be the fifth refusal in
  one 15-minute window and lock the demo staff account for that network
  address (P-101-4). On the old code it stops at its first
  check (the server offers no email sign-in) and, without that check, at
  the first screen (no "Continue with email").
- **Existing tests changed, each only to say more, never less:** the two
  exact answers of `/auth/methods` (`tests/api/test_telegram_sign_in.py`,
  `tests/api/test_sign_in_abuse.py`) gain `"email": true` and
  `"password_min_length": 10`, still compared exactly; the staff menu's
  exact lists (`menu.test.ts`, and the super administrator's and
  support's menus in `e2e/admin-queues.mjs`) gain "Account recovery"
  after "Problems"; `notifications.test.ts` lists four more templates
  (three new, and `auth.phone_changed`, which existed and was missing from
  the list); `e2e/telegram-sign-in.mjs` presses "Continue with Telegram"
  ("በቴሌግራም ቀጥል") on the shop's sign-in page, the button's new name,
  and also checks that "Continue with email" is offered, the note under
  the Telegram button and the registration page's note for Telegram users
  (the staff page keeps "Sign in with Telegram"); `e2e/every-page-a11y.mjs`
  gains `/register` and `/forgot-password` (visitor) and `/admin/accounts`
  (staff). No test or check was removed or weakened.
- Full results: DEVELOPMENT_STATUS, "Tests executed", 9 December 2026
  (D-119).

**Changed files.** API: `markx/accounts/` (`passwords.py`, new: signing
in, registering, recovery; `models.py`, `schemas.py`, `router.py`,
`service.py`, `telegram_sign_in.py`), `markx/admin/` (the recovery tool),
`markx/orders/` (P-119-12: `service.py`, `router.py`, `models.py`),
`markx/core/` (`botcheck.py`, `ratelimit.py`, `security.py`,
`settings_store.py`, `settings_am.py`), `markx/notifications/delivery.py`
(no phone number, no SMS), `markx/sellers/` (no phone number, no
invitation), `markx/trust/conflict.py` (one's own account), migration
`0031` (new), both OpenAPI copies; one new test file and the two exact
answers above. Web: the sign-in, registration (new), "Forgot password"
(new), account and staff sign-in pages, the staff recovery page (new), the
shop's layout, `SiteHeader`, `TelegramSignIn` (its label and an outlined
look), `TurnstileWidget` (the `register` action), `EmailForms`,
`EmailSettings` and `admin/AccountRecovery` (new), the staff menu, the team
page (a member with no phone number), `src/lib/email-sign-in.ts` and its
test (new), `session.ts`, both message files, the generated schema; the
tests named above; `e2e/email-account.mjs` (new), and the journeys named
above; `.github/workflows/journeys.yml` (the new step). Documents: this
entry, F-35, `docs/DEVELOPMENT_STATUS.md`, `docs/HANDOFF.md`.

### 11. The fixes of the outside review (10 December 2026)

**The outside review** of pull request #27
(`docs/reports/2026-12-09-pr27-independent-review.md`, on branch
`claude/stoic-faraday-sncwr1`, with six demonstration tests in its
appendix) passed everything but **two DEFECTS**. The founder chose the
rules below, and to merge without a second outside review once the fixes
are proved. Made on the pull request's own branch, from `ece22dc`. **One
more migration, `0032`, forward-only:** new columns on
`account_recovery_codes` and `otp_challenges`, a `scope` in the key of
`otp_locks` (old locks keep `number`, the whole number, and end within 15
minutes as before), one new table `known_browsers`; nothing deleted. Open
recovery codes are revoked (`rules_changed`), as none was made under these
rules; the table is new in `0031`, of this same pull request, so on a
server it is still empty then. Nothing deployed; no server, account or
paid resource; MarkX moves no customer's money and sends no email.

**D1, a stranger could lock a person out.** Twenty wrong passwords for an
email address from anywhere paused it for everyone for an hour, the
owner's own browser and a fresh staff recovery code included
(demonstrations 1 and 2). **The founder's rule (the lesson of M3):**
wrong attempts lock out only the address and network they came from, for
that account; a browser that has signed in to the account successfully
before is never locked out by other people's wrong attempts; many wrong
attempts from many addresses slow down new attempts on that account but
never lock out the owner's known browser; a valid, unused recovery code
always works, whatever the lock; the same for the older SMS-code sign-in,
so it is safe if SMS is ever switched back on. **What changed:**

- **Wrong passwords stop only their place, for that account:** 5 from one
  network address (P-119-2) or 10 from one network (P-119-13, new) pause
  that address or network for that email address for 15 minutes (P-119-3).
  Other accounts and other places are not affected.
- **A known browser.** Every successful sign-in (email and password,
  registering, a recovery code, Telegram on the website, an SMS code) sets
  the cookie `markx_browser`: a random token, HttpOnly, `SameSite=Lax`,
  Secure on a real server, sent only to `/api/v1/auth`, kept for a year
  (P-119-15). MarkX stores only a keyed hash of it (`known_browsers`),
  forgets it a year after its last sign-in (the nightly clean-up), and it
  signs nobody in by itself. A known browser is counted on its own: its own
  5 wrong passwords pause only itself, and its own 60 attempts an hour
  (P-119-5) are its only attempt limit; other people's wrong passwords and
  attempts, from anywhere, its own address included, never stop it and
  never slow it.
- **Many wrong passwords slow down; they never lock.** After 20 wrong
  passwords for one email address in an hour from everywhere (P-119-4,
  changed: it paused the account), each network may try that address once
  a minute (P-119-14) from a browser new to the account
  (`password_sign_in_slowed`, 429, in both languages); known browsers are
  never slowed.
- **A valid recovery code always works.** It is checked before any limit;
  only a wrong try is counted, for its place, and wrong tries no longer
  end a code (they did after five). As a paused place's guesses are still
  compared, the code's length is what stops guessing: **16 digits**
  (P-119-18, was 8). Even a thousand guesses a second for its whole day of
  life would find it about once in a hundred million.
- **Changing the password on the account page** is no longer refused while
  strangers guess; wrong current passwords pause only that session (5,
  then 15 minutes, `current_password_paused`) and no longer count as wrong
  passwords for the account (section 5 said they did).
- **SMS codes** (switched off since D-101): a code works only in the
  browser that asked for it (`otp_challenges.browser_hash`; another
  browser is told the code has expired); a stranger's request no longer
  ends the owner's code; wrong codes lock only their place for that number:
  the browser (5), the network address (5) and the network (10 in 15
  minutes, P-119-16), 15 minutes each; the whole number is never locked;
  after 20 wrong codes for one number in an hour (P-119-17) new browsers
  may try once a minute per network (`otp_slowed`); a known browser is
  never locked or slowed by others and has its own hourly allowance of
  codes (5, `auth.otp_per_phone_per_hour`), its own resend cooldown and its
  own share of the SMS budget, so strangers cannot use them up.

**D2, staff recovery could hand an account to a recycled number.** The
tool showed the masked phone number and told staff to ask for it, and it
made codes for accounts with Telegram connected; whoever got in could then
bind their own Telegram account for good (demonstrations 3 and 4). **The
founder's rule, rule 2a of D-101:** a recycled phone number must never
reach another person's account. **What changed:**

- **A phone number is never proof of who someone is:** the tool shows no
  number (`phone_masked` is gone from the look-up's answer, API and web in
  one change, D-061) and its guidance no longer mentions one.
- **An account with Telegram recovers through Telegram:** no code when the
  account has a Telegram account connected, or ever had one
  (`bound_telegram_id`, which rule 2a keeps for good, so "Disconnect
  Telegram" does not open the staff way): `recovery_through_telegram`
  (409). The look-up says so before staff ask anything.
- **Staff check the account's own history:** staff enter what the person
  says about one of the account's own orders: its code, one item in it, and
  the day it was placed. The tool tells staff what to ask for and shows no
  order, item or date. The day may be one day out, in Addis Ababa time,
  and the item is matched on whole words of three letters or more of an
  item's name, in English or Amharic (P-119-22). Whatever is wrong, one
  answer (`recovery_details_wrong`), logged (`account.recovery_check_failed`,
  naming no detail), and the tool shows staff how many wrong checks the
  account had in the last 7 days. **An account with no orders cannot be
  recovered by staff** (`recovery_no_history`).
- **A staff code works only after 48 hours** (P-119-19, the founder's
  value), then for a day (P-119-8, changed from 30 minutes so the code
  outlives the wait). Meanwhile every page of the shop and of a seller's
  dashboard shows a clear warning to the signed-in owner, the account page
  has "Cancel this code" (`POST /me/recovery/cancel`), and the notice
  `auth.recovery_code_issued` says how to cancel. **If the owner signs in,
  the request is cancelled:** by password, SMS code, Telegram on the
  website, in the bot or in the Mini App. Each cancellation is logged and
  told (`auth.recovery_cancelled`, new). A session that was already open
  stays open and shows the warning.
- **“Forgot password?” says so:** the way through support now names
  what staff ask (an order's code, one item in it and the day it was
  placed) and that the code works only after a waiting period they give;
  a code entered too early gets the wrong-code answer, which now says it
  may not work yet (both texts in English and Amharic).
- **After signing in with a staff code** the person must set a new password
  (the code alone signs nobody in, as before) and every other session
  ends; and **for 7 days (P-119-20, the founder's value) the account cannot
  connect a Telegram account** (any it could connect is a different one: an
  account that has or had Telegram never gets a staff code): starting a
  link is refused
  (`telegram_connect_waiting`, with the date, shown on the account page),
  a link started earlier fails, the Mini App's link is refused, and the
  rule that the first Telegram account sharing the number of an account
  that never had Telegram may take it (D-101, section 2) waits too
  (`recently_recovered`, in words on the website; the bot's usual refusal).
- **Every step is logged with the member of staff who took it:** the
  look-up, each wrong check, the code (with the code of the order checked),
  its approval and its rejection; the owner's cancellation with the owner.
- **A second member of staff approves** (P-119-21): when another active
  member of staff who handles cases could act for the account (not its
  owner, not on one of its shops' teams, not the one who made the code),
  the code works only once one of them approves it, on the same page
  ("Waiting for approval"). Nobody approves their own code
  (`recovery_approval_by_someone_else`); approving follows the
  not-your-own-shop rule (`conflict_of_interest`); a rejected code never
  works and the person is told. Where no other member of staff could act,
  no approval is needed.
- **The database keeps these rules:** a code is approved by someone else
  and with a time, or not at all, and only when it needs it; it expires
  after it becomes usable; a revoked code has one of six reasons; a known
  browser's hash is 32 bytes.

**Other ways staff help could reach the wrong person (searched):**

1. **The recovery tool:** closed as above, an account that disconnected
   Telegram included.
2. **Moving a number to another Telegram account (F-24):** no staff tool
   exists. Any future tool must follow these rules: never the number as
   proof (F-24 now says so).
3. **Adding a member of staff by phone number (`/admin/staff`):** the role
   goes to the account that has that number, but nobody gets staff access
   from it alone: the staff password and authenticator secret go to the
   intended person directly, and staff sign in with the account's own
   Telegram first. If the number was recycled, the intended person cannot
   sign in and asks again; nobody else gets in. With SMS switched back on,
   the phone, password and code sign-in finds staff by number: to review
   before SMS is switched on. Not changed.
4. **Handover codes staff re-issue** go to the buyer's account, never to a
   number. Not changed.
5. **Outside staff help, found on the way, not changed:** a shop's owner
   adds a team member by phone number, which can add the old owner of a
   recycled number to the team (F-36, OPEN). Seller invitations by number
   are off since D-118.

**What remains, honestly:**

- Whoever saw an order (the shop's team, its rider) knows its code, an item
  and the day, and could pass the check; so can a member of staff who reads
  orders on the orders desk. The wait, the warning, the owner's sign-in or
  cancel, the second approval and the log are the protection.
- Someone who knows the password can cancel a recovery by signing in (the
  founder's rule); they could sign in anyway.
- The attempt limits per network address and per network (P-119-5,
  P-119-6, and the SMS request limits) are still shared by everyone behind
  one address; a known browser is not stopped by them.
- A browser becomes known at its first successful sign-in after the
  deploy; until then, during an attack, it is slowed (never locked).
- A client that keeps no cookies cannot finish an SMS sign-in, and SMS
  codes asked for before the deploy stop working (they last minutes).
- The owner, too, waits 7 days to connect Telegram after recovering with a
  staff code.

**PROVISIONAL values of these fixes (THE FOUNDER MUST CONFIRM OR CHANGE
THEM BEFORE MARKX GOES LIVE):**

| Id | Value | Why |
| --- | --- | --- |
| P-119-4 (changed) | **20 wrong passwords an hour** for one address from everywhere **slow down** browsers new to the account; it no longer pauses the account | Stops spread-out guessing without locking anyone out |
| P-119-8 (changed) | A staff recovery code works for **1 day** once its wait is over (`auth.recovery_code_minutes`, 1440; was 30 minutes) | It must outlive the 48-hour wait |
| P-119-13 | **10 wrong passwords** for one address from one network, then that network waits 15 minutes (`auth.password_failures_per_network`) | A network has many addresses |
| P-119-14 | While an account is under attack, **one try a minute per network** for browsers new to it (`auth.sign_in_slow_seconds`, 60) | Slows guessing, leaves a way in |
| P-119-15 | A browser stays known for **365 days** after its last sign-in (`auth.known_browser_days`) | A person signs in now and then |
| P-119-16 | **10 wrong SMS codes** for one number from one network in 15 minutes lock that network for that number (`auth.otp_failures_per_network`) | As P-119-13 |
| P-119-17 | **20 wrong SMS codes** for one number in an hour slow new browsers down (`auth.otp_failures_per_number_per_hour`) | As P-119-4 |
| P-119-18 | A staff recovery code has **16 digits** | A valid code always works, so its length stops guessing |
| P-119-19 | A staff code works **48 hours** after it is made (`auth.recovery_wait_hours`) | The founder's value: time for the owner to see the warning |
| P-119-20 | **7 days** after a staff code, no Telegram account can be connected (`auth.recovery_telegram_block_days`) | The founder's value: time for the owner to notice |
| P-119-21 | A **second member of staff approves** each code when another could act for the account | The founder's rule, when MarkX has more than one |
| P-119-22 | The check's tolerance: the day **one day out** at most; the item **whole words of 3 letters or more** of an item's name, in either language | People misremember a day; a word must be a real one |

**Found by the pull request's Browser journeys (#97):** the staff settings
page was 7 pixels wider than a 360-pixel phone, because P-119-14's
description names `auth.password_failures_per_account_per_hour`, which is
longer than a phone's line. A setting's description on that page now wraps
a long word (`apps/web/src/app/[lang]/admin/(desk)/settings/page.tsx`); the
journey's check is unchanged.

**Tests.** `tests/api/test_d119_review_fixes.py`, 36 tests, new: first the
review's six demonstrations as real tests (demonstrations 1 to 4 fail on
`ece22dc` and pass now; 5 and 6 checked what was already right and still
pass), then a test for each rule above (D1 for passwords, recovery codes,
the password change and the cookie; D1 for SMS codes; D2: no number and
no answers shown, the check, no orders, the wait and the warning, the
owner's sign-in in three ways and the owner's cancel, the new password,
the 7 days, the log, the approvals, the settings and the database's
rules). Web: `email-sign-in.test.ts` (16 digits), `sign-in-problem.test.ts`
(`otp_slowed`), `notifications.test.ts` and `telegram-sign-in.test.ts`
(the new words). **Existing tests changed, because the founder's rules
changed what they asserted (none removed, every other check kept):**
in `tests/api/test_d119_email_sign_in.py`,
`test_wrong_passwords_for_one_account_from_everywhere_are_limited` (it
asserted the account-wide pause the review found; it now asserts the
slow-down, and that the owner's browser and other networks get in),
`test_staff_give_a_recovery_code_and_the_person_chooses_a_new_password`
(the code now needs the check, the wait and the approval; it still checks
that it is shown once, never stored, logged and told, and every session
ends), `test_a_wrong_or_old_code_gets_one_answer_and_five_wrong_tries_end_a_code`,
renamed `..._and_wrong_tries_never_end_a_code` (it asserted that five
wrong tries end a code, the lock the founder's rule forbids; the same
answer for an unknown address and a wrong code, and an expired code
refused, are still checked), and
`test_the_recovery_tool_follows_the_not_your_own_shop_rule` (the account
first places an order, so the check can pass; the rule's refusal and its
log are checked as before); in the web's `email-sign-in.test.ts`, the
line that cut a code at 8 digits now cuts at 16.

## D-120 Asked before a Telegram sign-in makes a new account (F-35, decided by the founder on 10 December 2026)

**The founder's decision (F-35):** when someone continues with Telegram, on
the website, through the bot or in the Mini App, and no MarkX account is
connected to that Telegram account, MarkX asks first: "Create a new
account" or "Sign in with email and connect Telegram". Nothing is created
until they choose. If they sign in with email, their Telegram is then
connected to that account, following every existing rule, including that
one Telegram account belongs to only one MarkX account, and that a recycled
phone number can never reach another person's account. Built on branch
`claude/hopeful-archimedes-hsk2o8`, from `main` at `0956778` (the merge of
pull request #27, D-119). **One migration, `0033`, forward-only: a new
state and one column on `telegram_sign_ins`, and its checks; no row changed
or deleted. Nothing deployed; no server, account or paid resource; MarkX
moves no customer's money.**

**1. When MarkX asks.** A Telegram sign-in settles the account when
Telegram has confirmed the person's Telegram account (T) and number (P),
under D-101's rules, which are unchanged. Only in the one case where those
rules would **make a new account** (no account has T, and no account has
P) does it now stop and ask. The sign-in then waits in the new state
`choosing` and keeps P, which Telegram confirmed, only until the choice (a
database check: a number only while `choosing`, in MarkX's format). No
account, session, Telegram binding or number is made or taken before the
choice. Every other case is as before: an account with T signs in at once
(never asked); a number on an account tied to another Telegram account is
refused (`phone_on_other_telegram`); and so on (D-101's table).

**2. Where the person chooses.**

- **On the website** (`TelegramSignIn.tsx`, on the sign-in, registration,
  forgot-password and staff sign-in pages): the box shows "No MarkX
  account uses this Telegram account yet", says nothing is made until they
  choose and that someone with an email account should sign in with it,
  and offers **"Create a new account"** and **"Sign in with email and
  connect Telegram"**. The second opens an email and password form in the
  box, with "Forgot password?" and a way back to the two choices. The box
  keeps asking the API, so a choice made in the bot shows here.
- **In the bot:** after the shared number, the bot asks the same question
  in Amharic and English with two Telegram buttons. "Create a new account"
  makes the account and tells the person to go back to the page, which
  signs in by itself. "Sign in with email and connect Telegram" tells them
  to sign in on the page: an email address and password are never typed
  into Telegram (PROVISIONAL P-120-1). A button pressed when nothing is
  waiting gets the bot's usual "No sign-in is waiting".
- **In the Mini App:** its sign-in (`POST /auth/telegram`) never made an
  account and still does not. Its refusal for a Telegram account no account
  has (`telegram_not_linked`, unchanged) now says the two choices and lists
  them (`details.choices`: `create_account`, `sign_in_with_email`). The
  email way exists already: sign in with email, then connect this Telegram
  account (`POST /me/telegram`, D-093's rules); tested. **The Mini App's
  own screen is not built yet** (a known gap since D-093), so how the
  Mini App shows the question is NOT BUILT; the API side is.

**3. "Create a new account"** (`POST /auth/telegram/sign-in/create`, or
the bot's button): the account is settled under D-101's rules **checked
again at that moment**, with T and the kept P, so whatever changed while
the person chose is respected (another account took P: refused, as D-101
says; T now has an account: that account). The browser is then signed in
exactly as after any Telegram sign-in.

**4. "Sign in with email and connect Telegram"**
(`POST /auth/telegram/sign-in/connect-email`): only in the browser that
started this Telegram sign-in, only while it waits (otherwise
`telegram_choice_not_waiting`, and nobody is signed in). The email sign-in
is the ordinary one (`passwords.sign_in`, every limit and rule of D-119
and its fixes). A wrong password connects nothing and the question keeps
waiting. Then, holding the locks in D-093's order (accounts, then the
Telegram account, then the number) and checking again:

- T already belongs to another account: refused (`telegram_in_use`). One
  Telegram account, one MarkX account.
- P belongs to another account: refused (`phone_in_use`). One number, one
  account; a recycled number never reaches another person's account.
- The email account belongs to another Telegram account, connected or
  remembered after "Disconnect Telegram" (D-101 rule 2a): refused
  (`account_has_other_telegram`).
- The email account was recovered with a staff code in the last 7 days
  (D-119, P-119-20): refused (`recently_recovered`).
- Otherwise T is connected through the same function as every other way of
  connecting Telegram (`telegram_link._attach`, logged as
  `telegram.linked`, method `telegram_sign_in_email`), and the account
  takes P, which Telegram confirmed (logged `account.phone_added`; or, if
  it had another number, `account.phone_changed` and the person is told,
  as D-101 does for an account's own Telegram account; PROVISIONAL
  P-120-2).

Refused or not, the person is signed in to their email account, since
they proved its password, and the page says in words why Telegram was not
connected (PROVISIONAL P-120-3). No account is made on this way.

**5. The switch.** `auth.telegram_ask_before_new_account`, on by default
(the founder's decision), described in English and Amharic. A super
administrator can switch it off, which makes the new account at once, as
before D-120. It exists so the tests and the browser journey written
before D-120, which sign new people in with Telegram in one go to test
other rules, keep running exactly as they were written, as D-109, D-117
and D-118 did: an autouse fixture in `tests/conftest.py` switches the
question off for them, and every test of the question runs as MarkX ships
(the `founders_telegram_choice` marker). In the browser journeys the
D-101 journey runs as written with the question off; two new steps switch
it off before that journey and on again straight after, and the new F-35
journey runs with it on.

**PROVISIONAL values (to confirm before launch):**

| # | Value | Why |
| --- | --- | --- |
| P-120-1 | The bot's "Sign in with email and connect Telegram" sends the person back to the page; the email address and password are typed only on MarkX's page | A password never goes through a chat |
| P-120-2 | On the email way, the account takes the number Telegram confirmed when nobody else has it, replacing a different number it had (told in the app) | The same rule as D-101's for an account's own Telegram account |
| P-120-3 | When Telegram is refused on the email way, the person stays signed in to their email account and is told why | They proved the password; the refusal is only about Telegram |
| P-120-4 | The question waits as long as the sign-in link lives (`auth.telegram_sign_in_minutes`, 10 minutes, P-101-1); the number is kept only while it waits and the row is deleted after 30 days like every sign-in | Nothing kept longer than needed |

**What this does not change, and what remains:**

- **D-101's rule that an account with P which has never had any Telegram
  account is taken by the first Telegram account with P** is unchanged. It
  makes no new account, so F-35 does not ask there. It is how a staff
  member, or a team member a shop added by number, first signs in. If such
  a number was recycled, its new holder takes that account: this is F-36's
  case and D-119's N8. How many such accounts exist on the server is
  UNKNOWN. Not changed here; it is the founder's to decide with F-36.
- The registration page's own "Create an account" (a Telegram user making
  a second account by email) is unchanged; the page warns about it (D-119
  section 4). F-35's second recommendation, a staff tool that frees an
  email address or a Telegram account from an unused account, was not part
  of the decision and is not built.
- A native speaker's review of the new Amharic texts: UNKNOWN, as for every
  Amharic text.

**Tests.** `tests/api/test_d120_ask_before_new_account.py`, 19 tests, each
run as MarkX ships: nothing made before the choice (website and bot;
expired; started again; the Mini App), the email way (connects T and P to
the email account, then Telegram opens it with no question; a wrong
password connects nothing; the bot's email button; only in the browser
that started; the Mini App's email way), the create way (on the page; with
the bot's button; a known Telegram account is never asked), the rules (a
recycled number never reaches its old account; an email account that
belongs to another Telegram account; a number or a Telegram account taken
while the person chose; the 7 days after a staff code), and the switch. On
`main` at `0956778` with only these tests and the fixture added, 18 of the
19 fail; the 19th, the Mini App's email way, passed before and is kept as
a guard. Web: `src/lib/telegram-choice.test.ts`, 4 tests, new. Journey:
`e2e/telegram-choice.mjs`, new. **No existing test or check was changed,
weakened or removed**; `tests/conftest.py` and `journeys.yml` only gained
the fixture, the marker and the steps described in section 5.

## D-121 A phone number never connects Telegram to an existing account; invitation links (F-36, decided by the founder on 11 December 2026)

**The founder's decision (F-36):** signing in with Telegram must never
connect to an existing account just because the phone number matches, even
for an account that never had Telegram. The only ways to connect Telegram
to an existing account are signing in to that account first (with email and
password) and then connecting Telegram, or an invitation link made for that
person. Everything else asks first, as decided in F-35. Built on branch
`claude/dreamy-volta-uplbjm`, from `main` at `b7fd976` (the merge of pull
request #28, D-120), as part 1 of the founder's four-part request of 11
December 2026. **One migration, `0034`, forward-only: one more refusal
reason on `telegram_sign_ins` and a new table `account_invitations`; no row
changed or deleted. Nothing deployed; no server, account or paid resource;
MarkX moves no customer's money.**

**1. The rule that changed.** Until now (D-101, rule 2), when Telegram
confirmed a Telegram account (T) and its number (P), no account had T, and
an account had P and had never had any Telegram account, T was connected to
that account and the person was signed in to it. That is how a member of
staff, a shop's team member added by number, or an account made with an SMS
code first reached their account with Telegram; and it is how the new
holder of a recycled number would have reached it too. **Now T is never
connected there.** The sign-in is treated as that of someone whose Telegram
account has no MarkX account:

- MarkX asks first, exactly as F-35 decided (D-120), with the same words as
  for a brand-new person: the question does not say that the number has an
  account. Nobody is signed in and nothing is made or connected.
- **"Create a new account"** is refused with a new reason,
  `phone_on_other_account`: one number belongs to one account (a database
  rule since the first session), so no second account is made with it. The
  page says, in English and Amharic, that a phone number alone never opens
  an account, and names the two ways below and MarkX support.
- **"Sign in with email and connect Telegram"** (D-120, unchanged) connects
  T when the person signs in with the email address and password of that
  very account; with any other account it is refused as before
  (`phone_in_use`).
- With F-35's question switched off (`auth.telegram_ask_before_new_account`),
  the refusal comes at once. Nothing connects by number in either case.

Everything else in D-101's table is unchanged: an account that has T signs
in at once; a number on an account that belongs to another Telegram
account, connected or disconnected, is refused (`phone_on_other_telegram`,
rule 2a) before any question.

**2. The two ways the founder allows.**

- **Sign in to the account first, then connect Telegram.** Both existing
  ways still work and are tested as MarkX ships: the account page's
  "Connect Telegram" (D-093) for someone signed in with email and password,
  and "Sign in with email and connect Telegram" when Telegram asks (D-120).
- **An invitation link made for that person** (new; section 3).

**3. The invitation link** (`markx/accounts/invitations.py`, table
`account_invitations`). MarkX makes accounts from a typed number in two
places: a shop's owner or manager adds a team member by number, and a
super administrator adds a member of staff by number. When nobody has an
account with that number, the account is new and nobody has ever signed in
to it. Whoever added the person now makes them a link:

- **Who makes it:** the shop's team manager (owner or manager) on the Team
  page, for a member of that shop
  (`POST /seller/{seller_id}/members/{member_id}/invitation`); a super
  administrator on the Staff accounts page, for a member of staff
  (`POST /admin/staff/{staff_id}/invitation`). Both pages show "Make an
  invitation link" only where the API says one can be made (`can_invite`).
- **What it is:** `https://t.me/<the bot>?start=iv-<a random 256-bit
  token>`. MarkX keeps only a keyed hash of the token; the link exists only
  in the answer shown once to its maker, who gives it to the person.
- **How it is used:** the person opens it in Telegram; the bot asks for
  their number with Telegram's own "Share my phone number" button; when
  every rule holds, that Telegram account is connected to the account
  (through `telegram_link._attach`, like every other way; logged as
  `telegram.linked`, method `invitation`), and the person signs in with
  Telegram as everyone does. A member of staff then takes the staff step
  (password and authenticator code) exactly as before.
- **The rules, checked when the link is made and again when it is used:**
  1. The account is active and **nobody has ever signed in to it**: no
     session ever, no Telegram account ever, no email address or password.
     An account with a history is never handed over by a link.
  2. **A link conveys only what its maker gave.** A shop's link is for a
     team seat in that shop, still active, in a shop that is not closed; a
     staff link is for an active staff account. Another shop may have added
     the same number. That never stops a link (a stranger's shop, or one
     that is closed, could otherwise keep the person out for good), and
     when the link is accepted every other shop's seat on the account is
     switched off, so nobody is handed access that someone else gave to the
     same number; that shop can add the person again. A shop's link never
     reaches a staff account, and no link reaches an account that owns a
     shop.
  3. **The link alone opens nothing:** the number Telegram confirms must be
     exactly the number the account was made with; only the sender's own
     number, shared and not forwarded, counts.
  4. The Telegram account has no MarkX account of its own, connected or
     remembered (one Telegram account, one MarkX account).
  5. A link is used up by its first use, accepted or refused; only the
     first Telegram account to open it can finish it (while it waits, that
     account may open it again and is asked for the number again: the bot's
     answer can be lost on the way, and the person cannot start again
     alone); a newer link from the same shop, or from staff, ends the older
     one and never another shop's (a database rule: one open link per
     account and maker); when one is accepted, every other open link for
     that account ends; it expires (72 hours, PROVISIONAL P-121-1).
  6. Off unless the bot is configured, like signing in with Telegram.
- **What is said:** the bot's four answers are in Amharic and English and
  name no account, shop, number or reason. The inviter is told only that a
  link cannot be made (`invitation_not_available`), never why: whether a
  number already uses MarkX, or has access someone else gave, is not the
  inviter's business.
- **Someone who already has an account with an email address** would get a
  second one from the link, and their Telegram account would then belong to
  that second account for good (rule 4). So the bot says it, in both
  languages, before the number is shared; the inviter is told with the
  link; and the Team page says, beside the box where the number is typed,
  how that person keeps one account: they connect Telegram on their account
  page and sign in with Telegram once, which puts their number on it, and
  the shop then adds that account at once (tested).
- **What is recorded:** `account.invitation_created` (who, for whom, which
  shop), `account.invitation_opened`, `account.invitation_used`,
  `account.invitation_refused` (with the reason) and `telegram.linked`,
  never with the token. Until a link is accepted nobody has proved to be the
  person it was made for, so opening and refusing are recorded as MarkX's
  own doing, with a keyed reference to the Telegram account that tried
  (never its id), not as something the invited account did. Each seat
  switched off by rule 2 is recorded as `seller_member.remove` with the
  reason. Rows of `account_invitations` are deleted 30 days after they were
  made (the daily `retention.prune` job); the audit log keeps the record.
- **A shop adds people once MarkX has approved it, not before**
  (`member_needs_approved_shop`, PROVISIONAL P-121-12). Until D-121 a shop
  could add people while its application waited. Anyone signed in may apply
  to sell (D-118), and a typed number nobody has an account for is put on a
  new, unused account, which since D-121 keeps the number's holder from
  making an account with Telegram; without this rule anyone could have done
  that to any number, by the hundred, from an application nobody has
  reviewed. The answer is the same for every number, so an applicant cannot
  use it to learn who uses MarkX either. The Team page of such a shop says
  so instead of showing the form. An addition that waits while the shop is
  being closed is refused too (`seller_closed`): closing an application does
  not get around the rule.

**4. MarkX's first staff account.** It is made by hand on the server
(`docs/DEPLOYMENT.md`, "After the launch"). On a server staff sign in with
Telegram first (D-101), so:

- **From now on:** the founder signs in with Telegram first, which makes
  their own account; the snippet then adds the staff role to that account,
  found by its number. Tested.
- **If the staff account was made by number before the founder ever signed
  in** (what the documents said until now): the number no longer reaches
  it, and nobody can sign in to make its link. The link is then made the
  way the account was, by hand on the server
  (`invitations.create(db, Actor.system(), ...)`; the snippet is in
  `docs/SETUP.md`), under every rule above, logged as made by the system.
  Tested. Whether this is the case on markx-server is UNKNOWN.

**5. The tests written before D-121.** Nine tests written before this
decision rely on the old rule: six to test other things (four the staff
step, one the recovery tool, one "Disconnect Telegram"), which reach their
account by its number as a first step, and three that tested the old rule
itself (two that it connected, one that it waited seven days after a staff
recovery code). No existing test may be changed, so they keep running
exactly as written, as D-109, D-117, D-118 and D-120 did: the old path is
kept in the code behind `_NUMBER_CONNECTS_AS_BEFORE_D121`, which is off; an
autouse fixture in `tests/conftest.py` turns it on only for those nine
tests, listed by name. **It is not a setting:** no setting, environment
variable or route turns it on, and a new test reads the code to prove it
(`test_no_setting_and_no_code_path_brings_the_old_rule_back`). Every other
test, old or new, runs with the founder's rule F-36 on; the tests written
before D-109, D-117, D-118 and D-120 keep the settings those decisions gave
them (F-35's question off among them), and the new ones run with the
question on. The three that tested the old rule, and the recovery-tool one,
each have a new counterpart that checks the same situation under the
founder's rule; the staff step is also tested after an invitation link and
after signing in first; rule 2a after "Disconnect Telegram" is tested with
the question on by
`test_a_recycled_number_never_reaches_its_old_account_through_the_question`
(D-120), and with it off by the other tests of
`test_telegram_recycled_number.py`.

**PROVISIONAL values (to confirm before launch):**

| # | Value | Why |
| --- | --- | --- |
| P-121-1 | An invitation link works for 72 hours (`auth.invitation_link_hours`; staff may set 1 hour to 14 days) | Long enough for someone who is not online every day; a forgotten link dies |
| P-121-2 | One person may make 20 invitation links an hour | The same as the team members a shop may add in an hour |
| P-121-3 | Who makes a link: the shop's owner or manager for a member of that shop; a super administrator for a member of staff; by hand on the server for the first staff account | Whoever typed the number knows whom they meant |
| P-121-4 | A link is only for an account nobody has ever signed in to; an account with a history is reached only by signing in to it | A link must never hand over an account someone has used |
| P-121-5 | A link conveys only what its maker gave: when it is accepted, every seat another shop gave to the same number is switched off (that shop can add the person again); a shop's link never reaches a staff account, and no link an account that owns a shop | Nobody is handed access that someone else gave to the same number, and no other shop can stop an invitation |
| P-121-6 | The link is not enough by itself: the Telegram account that opens it must share the number the account was made with | A forwarded or stolen link opens nothing; a recycled number opens nothing without the link |
| P-121-7 | A link is used up by its first use, accepted or refused; only the first Telegram account that opens it can finish it (and may open it again while it waits); a newer link from the same shop, or from staff, ends the older one, and never another shop's | No second try with another number or another Telegram account; no other shop's link keeps a person out |
| P-121-8 | While a number is on an account that has no Telegram account, "Create a new account" with that number is refused | One number, one account; what that left open (F-37) was decided and built in D-127 |
| P-121-9 | The person is asked first; the question does not say that the number is on an account. They learn it only after they choose: "Create a new account" (`phone_on_other_account`), or signing in with the email address of a different account (`phone_in_use`) | "Everything else asks first", as F-35 decided |
| P-121-10 | Invitation rows are deleted 30 days after they were made; the audit log keeps who invited whom | Nothing kept longer than needed; the same as a Telegram sign-in's row |
| P-121-11 | Signing in with an SMS code is unchanged: with SMS switched on, a code sent to a number signs in to the account that has that number, and Telegram can then be connected on the account page | F-36 is about Telegram; SMS is off on the server (D-101). To decide before SMS is ever switched on (D-127, section 9) |
| P-121-12 | A shop adds team members once MarkX has approved it, not before, and is told so with the same words whatever number it types | Anyone may apply to sell; a number typed for someone new is kept from its holder until the invitation link is used; and an applicant must not learn from the answer who uses MarkX |

**What this does not change, and what remains:**

- **Accounts already connected to Telegram by their number** before this
  change stay connected; nothing is undone.
- **Accounts made by number that have no Telegram account today.** How many
  exist on the server is UNKNOWN (the session has no access to it). After
  this is deployed each is reached only by: its owner signing in with its
  email address and password and connecting Telegram (if it has them); an
  invitation link (a team member or member of staff nobody has signed in
  as); or, for an account that someone signed in to with an SMS code and
  that has neither an email address nor Telegram, **no way at all while SMS
  is off**. Such accounts can exist only where SMS was ever on; whether any
  exist on the server is UNKNOWN. A query that counts them is in
  `docs/DEPLOYMENT.md`. A staff tool that moves a number is still not built
  (F-24).
- **F-36's original case is narrower than the decision and is not closed
  by it:** a shop's owner types a number that already has an account, and
  that account joins the team at once, whoever holds the number today. The
  decision is about Telegram sign-in, so adding by number is unchanged; the
  Team page shows the member's name and number, and the owner can remove
  them. Raised again as **F-37**, with a recommendation. **Decided on 22
  December 2026, option (a), and built in D-127: nobody is added by a number.**
- **A number typed for someone stays on that unused account** until its
  link is used. Removing the team member does not free it: the unused
  account keeps the number (every account must have a number or an email
  address, and nothing is deleted without the founder's approval). While it
  is there the number's real holder cannot make an account with Telegram
  ("Create a new account" is refused, P-121-8), and if they have an account
  of their own that Telegram opens, sharing that number is refused too
  (`phone_in_use`, one number, one account, as since D-101). They can still
  register and sign in with an email address, and connect Telegram on the
  account page. Who can cause it is now limited to shops MarkX has approved
  (P-121-12; 20 additions an hour, each in the audit log) and to super
  administrators; a typing mistake is enough. Also in F-37. **Since D-127 no
  number is typed for anybody, so no new account of this kind is made.**
- **What the unused account already received goes with it.** Notices MarkX
  sent to that account before anyone signed in to it are there for whoever
  accepts the link, as they were for whoever first signed in before D-121.
  When another shop had added the same number, these can be that shop's
  notices (a new order's code, its week's numbers); the pages behind them
  open only for the shop's own team. Nothing is deleted.
- **Joining a team with the account one already has,** by opening the link
  while signed in to it, is not built: a link always opens the account made
  for the number. Someone with an email account is warned (section 3), and
  the way to keep one account goes through connecting Telegram first. This
  is F-37's option (a). **Built in D-127.**
- The Mini App's own screens are still not built (a known gap since D-093);
  its sign-in never connected by number and still does not.
- A native speaker's review of the new Amharic texts: UNKNOWN, as for every
  Amharic text.

**Tests.** `tests/api/test_d121_number_never_connects_telegram.py`, 51
tests (53 runs: two of them check two cases), with F-35's question on, as
MarkX ships: a recycled number never reaches a team
member added by number, a staff account made by number, or an account with
orders made by SMS (with the question on or off, with the page's or the
bot's button, a blocked account, after a staff recovery code and after its
seven days, and without cancelling the owner's recovery request); the
refused person can still make an account with another number; the number
alone opens nothing but the password connects Telegram; signing in first
and connecting on the account page still works; the
invitation link (connects a team member; works once; needs the number it
was made for; only the person's own shared number; expires; a newer one
replaces the older, but never another shop's, and the database keeps one
open link per maker; none for an account that signs in already; stops once
the account was signed in to; a Telegram account with its own MarkX account
is refused; conveys only what its maker gave, and switches off every other
shop's seat; a seat in a closed shop, or a shop that adds a new member of
staff, never blocks it; a shop's link never reaches a staff account, and no
link an account that owns a shop; removing the member ends it; only this
shop's team manager; a super administrator's staff link, then the staff
step; a staff link stops with the staff account; the first staff account
both ways; limits and the bot; the audit log says who tried and never shows
the link; old rows deleted; a link and a sign-in one after the other; the
Telegram account that opened a link opens it again; a number shared after
its link was replaced or ran out is told so; the bot's four answers in both
languages, among them the warning of a second account, and that it is
true); someone with an email account keeps one account when they connect
Telegram first; a shop not yet approved adds nobody, with the same answer
for every number; six contention tests,
with several requests open at once, as AGENTS.md asks for anything that
takes two locks (an addition that waits while its shop is closed adds
nobody; four links asked for at once leave exactly one that
works; one link opened by four Telegram accounts at once belongs to one; a
number shared twice at once connects once; a new link made while the old
one is used ends one way or the other; a link used while the same Telegram
account presses "Create a new account" leaves one account); and that no
setting or code path brings the old rule back. **On `main` at `b7fd976`
with only this file and the fixture added, all 53 fail.** Web:
`src/lib/invitation-link.test.ts`, 8 tests, new. Browser journey, new:
`e2e/invitation-link.mjs` (a demo shop's owner adds a manager by number; a
stranger with that number is asked, then refused in English and Amharic,
and is never signed in; the owner makes the link and copies it, or is told
that copying did not work; a newer one ends the
older, another number is refused and uses the link up; the invited person
signs in with Telegram and has the shop; the owner removes them again; an
applicant whose shop is not approved yet is told when people can be
added), with axe on each new screen in both languages at 360 pixels.
**A separate review of the finished change** by four AI reviewers (for
three of them another reviewer tried to refute every finding) found gaps that
were fixed before the pull request: an application closed at the same
moment as an addition got around P-121-12; the refusal told an applicant
who uses MarkX; another shop's newer link ended this shop's; nobody was
warned of a second account; a number shared after its link ended was told
that no sign-in was waiting; and several texts and sentences here were not
exact. Nine of the tests added for them fail on the code as it was before
the fixes.
**No existing
test or check was changed, weakened or removed**; `tests/conftest.py` only
gained the list of nine tests and the fixture described in section 5, and
`.github/workflows/journeys.yml` only gained the step that runs the new
journey.

## D-122 Email before the domain exists: confirming an address, and "Forgot password?" by email (the founder's request of 11 December 2026, part 2)

**The founder's decision:** until the domain exists, MarkX sends email
through the founder's own Gmail mailbox, using Gmail's mail server with an
app password; later it uses the domain's own email. The address, server,
port and password come from the server's secret settings, never from the
repository, and sending stays switched off until they are set. It is used
for confirming an email address and for "forgot password" by email, with the
same safety rules as recovery through Telegram (D-119). Emails are limited
per address, per account and per network, the answer is the same whether or
not an email exists, and the daily total stays under 400 (PROVISIONAL).
Emails are in English and Amharic and show MarkX's support contact. While
email is switched off, everything works as before. Built on branch
`claude/dreamy-volta-uplbjm-part2`, from `main` at `6a8b792` (the merge of
pull request #29, D-121). **One migration, `0035`, forward-only: two new
tables, `email_messages` and `email_links`, one more way of signing in on
`sessions` (`email_link`); no row changed or deleted. No email has left MarkX
yet, no account was made, nothing was deployed, nothing was paid for.** The
mailbox's address and Gmail's server are not written in this repository: the
founder has them in this session's report.

**1. What people get, on a server that sends email.**

- **Confirming an address.** Making an account with an email address, or
  adding one on the account page, sends a link to it. The account page says
  "Confirmed" or "Not yet confirmed" and offers "Email me the link" again.
  The link opens a page with one button, "Confirm my address". An address
  that is not confirmed works as before D-122: sign-in and everything else
  are the same; only "Forgot password?" by email needs a confirmed one.
- **"Forgot password?" by email.** The page offers "1. By email" above the
  two ways of D-119 (Telegram, MarkX support), which are unchanged. The
  person types their address and gets "If a MarkX account has this address,
  and the address is confirmed, a link is on its way". The link opens a page
  that says which account it is for (`a…@example.com`) and where they choose a
  new password; they are then signed in there and signed out everywhere else.

**2. Off until four secret settings are set** (`markx/core/config.py`):
`MARKX_EMAIL_ADDRESS`, `MARKX_EMAIL_SMTP_SERVER`, `MARKX_EMAIL_SMTP_PORT`,
`MARKX_EMAIL_SMTP_PASSWORD`, in the server's `/etc/markx/api.env`. None has a
default, and a test reads the example file and the Compose files to see that
no value stands in them. With one missing nothing is sent and nothing is
offered (`GET /api/v1/auth/email` says `on: false`; asking all the same is
refused with `email_sending_off`), and the start-up log names what is
missing when only some are set. A real server refuses a port other than 465
or 587, a server name of this machine itself, and a placeholder instead of a
password. `docs/DEPLOYMENT.md`, "Email, before the domain exists", says
exactly what to fill in and how to see that a test email arrives:
`infra/production/deploy.sh email-test ADDRESS` (`markx/ops/email_test.py`),
which works before MarkX itself is started again with the settings. Moving to
the domain's own mail is a change of these four values, as long as its mail
server is signed in to with the mailbox's own address, as Gmail's is. A
sending service with a user name of its own would need one setting more, a
small change of the code.

With email off, three sentences read differently from before D-122: those
that say why no Telegram account can be connected for some days after a
reset. They named a code from MarkX support as the reason, and a link by
email can now be the reason as well, so they only say that the password was
reset.

**3. How an email goes out** (`markx/notifications/email.py`, on Python's
standard library; no new dependency). The connection is always encrypted and
the server's certificate always checked: TLS from the first byte on port
465, STARTTLS on any other. A server that offers neither, or shows another
name's certificate, hears only the greeting with the site's host name: never
the mailbox, the password, an address or an email. The password is offered
once. One limit (20 seconds) holds for the whole conversation, not for each
step of it; only looking up the server's name is left to the system. The
worker sends, never the API. Each email has a record, written and committed
before the mail server is called; if the connection breaks while the email
itself is being handed over, the record says `unknown` and it is never sent
a second time. What the mail server answers is never logged, because it may
repeat an address: only its numeric codes are. The password, the links and
the addresses are in no log. A database error leaves out the parameters of
its query (`hide_parameters`), though not what PostgreSQL itself says about a
value it refuses.

**4. The emails** (`markx/notifications/email_texts.py`): plain text and
HTML that say the same, both languages in each, the page's language first.
They hold nothing the person typed (not even their name, which someone else
may have chosen), no picture and nothing that follows who opens them. Each
says that MarkX never asks for a password by email and shows the support
contact from the setting `support.contact`, or the Help page's address while
that is empty.

**5. The link** (`markx/accounts/email_links.py`). It carries 256 random
bits after a `#`, a part of an address that browsers never send, so no
server on the way sees it; MarkX keeps a keyed hash of it. It works once,
until it expires, for its own purpose, and only while the account still has
the address it went to. Opening the page uses nothing up, because mail
programs open links by themselves to check them: only the button does. The
page takes the link out of the browser's address at once and keeps it only in
that tab. Several may be open at once (someone asks twice and opens the first
email); using one ends the others of its kind.

**6. Confirming needs a sign-in too (P-122-7).** The link works only for
someone signed in to the account that has the address; anyone else is asked
to sign in first and comes back. Otherwise a stranger could make an account
with another person's address and wait for that person to confirm it for
them. A link pressed again after it worked says again that the address is
confirmed, and changes nothing.

**7. "Forgot password?" by email follows recovery through Telegram
(D-119):**

- The link is proof for 30 minutes, as Telegram's confirmation is, and works
  once. The new password's rules are checked first, so a weak one never uses
  the link up.
- It goes only to an address its owner has confirmed (P-122-6), never for a
  staff account, whose ways back stay as they were (P-119-10), nor for a
  blocked one. Nobody is told so: the answer is the same. Someone signed in
  to their own account sees the link by email offered there only when it
  would work for them (`email_recovery` in `GET /me`).
- The page says for which account the link is, before a password is typed
  (`POST /auth/email/reset/check`): somebody could send a person the link of
  their own account, to have them use it. A link that does not work says so
  at once.
- Choosing the new password ends every session of the account, every other
  open reset link and any open staff code, is written in the audit log
  (`account.password_recovered`, method `email_link`) and is told to the
  person in MarkX. Any other new password, however it is chosen, and "Sign out
  on every device" end every open reset link too, and a request that is older
  than the last change of the password is dropped.
- For 7 days afterwards no Telegram account can be connected (P-122-9), as
  after a staff code (P-119-20): whoever got into the mailbox cannot bind
  their own Telegram to the account for good before the owner notices.
- **A valid link always works, whatever the limits.** Wrong links are counted
  against the place they come from (D-119's limits for sign-in) and always
  told that they do not work: no wait brings an old link back. Nothing here
  ever locks an account.
- Browsers that had signed in before stay known after a new password is
  chosen. D-119 lets a stranger's attempts never stop a browser the owner has
  used; forgetting them all would make every recovery a lock-out for the
  owner's other devices while someone is trying passwords. A known browser
  only has a count of its own: it needs the password like any other.

**8. The same answer whether or not an account has the address.** The
request only checks, counts and leaves one message for the worker; it takes
the same steps and answers 202 with the same words for every address. What
the worker then decides (no account, not confirmed, staff, blocked) is said
to nobody. The message names the account or nobody, never the typed address.
Refusals (a limit, no email going out now) depend on what was asked before,
never on whether this address has an account. One answer is given only in a
browser that has signed in to the account before, which knows that it
exists: that no link will come, because the account had its share of emails.
The next answer, after the worker did its part, is the same too, but for two
moments. They, and what else can be worked out, are under "What remains".

**9. The limits** (all PROVISIONAL, counted alike for every address):

- **Per network address and network:** 20 requests an hour from one network
  address and 100 a day from one network (P-122-3). People who are signed in,
  and browsers that have signed in to the account before, have 50 a day kept
  for them in each network. Strangers never touch those (D-119's rule), and
  they are counted after the person's own share, so nobody uses them up with
  one account. Once the 50 are used up, these people count among everyone else
  there, so nobody MarkX knows is ever worse off than a stranger. Even around
  midnight UTC, when the days change, one network gets at most 300 of the 399.
- **Per email address:** 5 requests an hour and 10 a day, of which one
  network can use at most 3 and 5, so one stranger cannot use them all up;
  a known browser has a count of its own, 3 an hour and 5 a day (P-122-4).
  Links that confirm an address are counted apart, in the same way, for each
  **inbox**: `name+1@`, `name+2@` and, at Gmail, `n.ame@` reach the same person,
  so many accounts cannot flood one inbox. Nor can they stop its owner: when
  others have used up the inbox's share, one account, the one whose address has
  no `+something` in it or else the oldest, still has its own 3 an hour and 5 a
  day. So one inbox gets at most 15 confirmations a day.
- **Per account:** at most 20 emails in 24 hours, whoever asked, and up to 5
  more for a browser that has signed in to it before (P-122-5); 3 an hour and
  5 a day of the confirmations the person asks for.
- **All together: at most 399 emails in any 24 hours** (P-122-1), counted
  over the last 24 hours and not per calendar day, as Google counts (its
  limit for a personal mailbox is 500). Confirmations stop at 300 (P-122-2),
  so that new accounts never use up the emails of people who are locked out.
  Test emails count. Two workers can never take the last place twice (a
  contention test).
- The check that a person is asking (`MARKX_BOT_CHECK_PROVIDER`) stands before
  "Forgot password?", as before registering; asking for a confirmation needs a
  sign-in instead. The launch on the server runs without that check
  (P-111-1): there only the limits above stop a robot.

**10. When an email does not go out,** it matters whom that is about: how far
the email had got decides it.

- **MarkX and its mail server** (no answer, no encryption, the password or
  the mailbox refused, the mailbox's own limit): nothing else would go out
  either. The worker waits before it tries again: 1, 2, 4, 8, 16, then 30
  minutes; at least 10 after a password that is not accepted, and 60 after
  the mailbox's own limit. A reset link that cannot go out is given up 15
  minutes after it was asked for, a confirmation after 6 hours (P-122-11).
- **One email** (anything that goes wrong once its address was named: refused,
  "not now", silence): nobody else's waits, because strangers choose the
  addresses. It is tried again after 5, 15, 45 and 120 minutes, within the
  same 15 minutes or 6 hours, and then given up; one that is refused for good
  is not tried again.
- **What people are told.** When the total is used up, and all through a wait
  of more than 5 minutes after trouble (P-122-11), whoever asks for a link
  reads "MarkX cannot send email right now. Try again later." instead of a
  promise nobody keeps; everyone reads the same, whatever address they typed.
  In a wait of 1, 2 or 4 minutes the link is promised, because the worker soon
  tries again. Whoever asks first when a longer wait is over is the next try:
  they are promised a link too, and get none if the trouble goes on. The page
  says to use another way if nothing comes. Making an account or adding an
  address goes on: its email goes out by itself if there is room within 6
  hours, and otherwise the account page offers the link again. Only a total
  set to 0 takes the offers off the pages.
- **A mail server that lets MarkX in and then takes no email at all** starts no
  wait, because each time the trouble may be that one address's own. Links are
  still promised then; staff hear of it after three emails that did not go
  out. The worker spends about a minute of each round on email at most, so its
  other work goes on.
- **Alerts** (`markx/ops/checks.py`): `email.failures`, at once when no waiting
  helps (P-122-13), until an email goes out again or email is switched off, and
  never by itself, however quiet it is; `email.budget` and
  `email.confirmations`, when most of the 399 or of the 300 are used, and when
  they are used up. As every alert, they always stand on the staff area's
  Operations page; they are also sent to the staff's Telegram group, and until
  that exists only to the log (F-18).

**11. What is kept.** `email_messages` holds a keyed hash of the address,
the purpose, the account, the outcome and two times: never the text, the
link or the address (30 days; those of emails that did not go out since the
last one that did stay until one does, because the alert counts them).
`email_links` holds keyed hashes of the link
and the address (35 days, longer than the longest wait before Telegram can
be connected again, which is counted from a link's use) (P-122-12). **The
mailbox itself keeps more:** see "What remains".

**12. Three older faults the review found, mended here,** with email on or
off:

- A form sent before the page's scripts had run (a slow phone) put what was
  typed, the password too, into the page's address, where the browser's
  history keeps it. MarkX's log of visits holds only the path of an address,
  never what follows the "?"; the web server's error log names the whole
  address, but only of a request that failed. Every form that asks for a
  password or a secret code (to sign in, to get back into an account, or the
  one the buyer says at the door) now sends it in the body (`method="post"`).
- If a new password was chosen in the moment in which the old one was being
  checked at sign-in, the old one still started a session, which stayed. The
  password is now compared once more with the account's row held.
- A code from MarkX staff used in the same moment as a change of the password,
  or as staff stopped it, could end in an error: each waited for the row the
  other held. The account's row now always comes first, held as D-027 says.
  A sign-in that ends the browser's older session keeps to this too, and when
  a session was last seen is written at once, by itself, instead of at the end
  of the request: "Sign out on every device" holds the account while it ends
  its sessions, and would otherwise have met them halfway.

**13. One notice about a package let through for a few weeks (allowed by the
founder on 22 December 2026).** After this pull request was finished, a
weakness of Pillow was published (CVE-2026-137940, 22 December 2026): integer
division and modulo in its `ImageMath` can crash a program. CI's security
check fails on every known weakness of a Python package, so it failed for
every change to MarkX, whatever the change was about. No repaired Pillow
exists yet; it is planned as 13.1.0. MarkX never uses `ImageMath` and opens
only JPEG, PNG and WebP, so the weakness cannot reach it.

The check stays as strict as it was for everything else. It is now asked by
`apps/api/scripts/python_audit_gate.py`, which runs the same `pip-audit` over
the same packages and fails on everything it finds, but for what stands in
`.github/security/pip-audit-allowlist.json` with a reason: one weakness, in
one exact version, until **15 January 2027**. The entry also counts for
nothing from the moment a repaired version exists: the check then fails until
Pillow is upgraded and the entry removed. A test fails if MarkX ever uses
`ImageMath` (`tests/unit/test_python_audit_gate.py`).

**PROVISIONAL values, to be confirmed by the founder:**

| # | Value | Why |
| --- | --- | --- |
| P-122-1 | At most **399 emails in any 24 hours**, all kinds together (`email.daily_total`, 0 to 399; 0 stops all) | The founder's "under 400"; Google stops a personal mailbox at 500 |
| P-122-2 | Of these at most **300 confirmations** (`email.daily_confirmations`) | New accounts never use up the emails of people who are locked out |
| P-122-3 | **20 requests an hour** from one network address, **100 a day** from one network (`auth.email_requests_per_ip_per_hour`, `auth.email_requests_per_network_per_day`); **50 a day** more are kept in each network for people who are signed in and for known browsers, who after that count among everyone else there | Many people share one address in Ethiopia's mobile networks; a robot is stopped and stops nobody else, and one network never takes everyone's emails |
| P-122-4 | **5 requests an hour and 10 a day** for one email address (`auth.email_per_address_per_hour`, `auth.email_per_address_per_day`); from one network, or one browser that has signed in before, 3 and 5. Confirmations: the same numbers for one inbox, and 3 and 5 for one account; the one account that holds the inbox keeps its own 3 and 5 when others have used up the inbox's, so one inbox gets at most 15 a day | Nobody's inbox is flooded, and strangers cannot use up the owner's share |
| P-122-5 | At most **20 emails in 24 hours** for one account (`auth.email_per_account_per_day`), and 5 more for browsers that have signed in to it before | A last limit, whatever was asked; strangers never use up the last 5 |
| P-122-6 | A reset link goes only to a **confirmed** address | An address nobody confirmed may be a stranger's, or mistyped |
| P-122-7 | Confirming needs the link **and** a sign-in to that account | Section 6 |
| P-122-8 | A reset link works for **30 minutes** (`auth.email_reset_minutes`, 10 to 120) | As Telegram's proof (P-119-11) |
| P-122-9 | For **7 days** after a reset by email no Telegram account can be connected (`auth.email_reset_telegram_block_days`, 0 to 30) | As after a staff code (P-119-20) |
| P-122-10 | A confirmation link works for **24 hours** (`auth.email_confirm_hours`, 2 to 72) | Long enough for the next day |
| P-122-11 | A reset link that cannot be sent is given up after **15 minutes**, a confirmation after **6 hours**. The waits after trouble with the mail server are 1 to 30 minutes, at least 10 after a refused password, 60 after the mailbox's own limit; people are told of waits of more than **5 minutes**; one email that is not taken waits 5, 15, 45 and 120 minutes | Nobody gets a link long after they stopped waiting; a wrong password is not tried again and again, nobody is sent away for a moment's trouble, and no address holds up another |
| P-122-12 | Records of emails are deleted after **30 days** (failures since the last email that went out only once one goes out again), links after **35** | Section 11 |
| P-122-13 | An alert is raised at once when the mailbox or its app password is not accepted, when the server offers no signing in with a password, or when the mailbox has reached its provider's limit, and after **3 emails** that did not go out for another reason; the alert ends with the next email that goes out, or when email is switched off | People are then not getting their links |

**What remains, and what is not known:**

- **UNKNOWN: whether the emails reach the inbox.** Nothing was sent to
  Google or to anyone: the tests, the journey and the rehearsal use a mail
  server of their own. An email from a personal mailbox with links to an
  sslip.io address may land in the spam folder; the pages and the test
  command tell people to look there. Whether Google asks the founder to
  confirm the first sign-in from the server is UNKNOWN too, and so is how
  its server answers for a single address it does not like. The domain's own
  mail (with SPF, DKIM and DMARC) is the lasting answer.
- **The mailbox keeps a copy of every email.** Google's help says that what a
  mail program sends through Gmail's SMTP server is copied into the
  mailbox's own "Sent" folder; it was not tried. Whoever can open the mailbox
  could then ask for a link for any customer whose address is confirmed,
  read it there and choose a new password, and the audit log would show it as
  the customer's own. MarkX cannot prevent that while it sends from a personal
  mailbox: `docs/DEPLOYMENT.md` says how to keep the mailbox (nobody else in
  it, 2-Step Verification on, no forwarding, used for nothing else, "Sent"
  emptied from time to time). Customers' addresses stand in "Sent" until then.
- Google itself says app passwords "aren't recommended", because one opens
  the whole mailbox. MarkX's is kept only in the server's settings file.
- **Making an account still says when an address already has one**
  (P-119-9, unchanged): the person is signed in at once, which cannot be done
  for an address that is taken. The founder's "same answer" is kept for
  every request that sends an email. With this go two older gaps: a person
  whose address somebody else registered first cannot use it, and may be
  sent confirmations they did not ask for (at most 5 a day for one account
  and 15 for one inbox, and MarkX never acts on them); and a mistyped address
  cannot be corrected on the account page. Raised as **F-38**, with a
  recommendation. **Since D-128 a mistyped address can be corrected.**
- MarkX cannot know whose inbox an address is. If a stranger made an account
  with another spelling of a person's Gmail address first (`n.ame@` for
  `name@`), that account counts as the one that holds the inbox, and while
  strangers use up the inbox's share the person is refused a confirmation.
- **What can still be worked out.** (1) Someone who asks for links for their
  own account and for another address in turn may see from the times of their
  own emails that the worker was busy with the other one. (2) When exactly one
  place in the total is left, or the mail server has begun to refuse MarkX,
  the next answer shows whether the request before it led to an email. (3) On
  a computer whose requests of the hour are used up, an address that has
  signed in there before is still served. Each can tell an ordinary account
  with a confirmed address from none; none opens anything, and registering
  tells more, at once. (4) Whoever is already signed in to a staff member's
  own account can tell from the missing offer that it is a staff account.
- An account whose address was never confirmed gets no reset link and is not
  told so; the page says "if the address is confirmed" and names the other
  two ways. Every address given before email was switched on is unconfirmed:
  its owner can confirm it on the account page.
- Someone on two or more networks can use up what one address may ask for in
  a day to choose a new password; the owner then needs a browser that has
  signed in before, Telegram or MarkX support. Requests for many confirmed
  addresses from several networks can use up the total for 24 hours; the
  network limits slow that down (and the check that a person is asking, on a
  server that has it on), and an alert says when most are used.
- Someone on the owner's own network, with many accounts of their own, can use
  up first the 50 a day kept there for people MarkX knows, then the 20 an hour
  of one network address, and within some hours the 100 a day of everyone: the
  people there are then refused until the next hour or day. A browser stays
  known for a year after it signed in: several of them together (a former
  partner's) can use up an account's emails for 24 hours, the 5 kept for known
  browsers too. The owner's browser is told so, and has Telegram, MarkX
  support or, for the first, another network.
- A mail server that is silent about one address costs the worker up to 20
  seconds for each of at most five tries, and other emails wait that long.
- MarkX hears nothing after the mail server took an email: an address that
  does not exist brings a bounce to the mailbox, not to MarkX.
- If the worker is killed after the server took an email and before MarkX
  wrote that down, a second email may follow (it waits as any other message
  of the outbox does); both links work, and using one ends the other. A
  worker that is told to stop finishes the email in hand and leaves.
- **The browser's own history may keep the link,** as it does every address
  that was opened, until the link is used or expires. The page takes it out
  of the address bar, and out of what "Back" returns to, at once.
- Changing `MARKX_SECRET_KEY` or the site's address ends every link already
  sent; the person asks for a new one.
- Not tried: browsers other than Chromium.
- A native speaker's review of the new Amharic texts: UNKNOWN, as for every
  Amharic text.

**Tests.** All talk to a mail server of the tests' own
(`tests/standins/smtp.py`), which takes mail only encrypted and signed in.

- `tests/api/test_d122_email_sending.py` (48 tests, 112 runs): off until all
  four settings are there; the settings that stop a server; the mail server
  reached only encrypted, with its own certificate, on 465 and 587, and
  nothing but the greeting said to one that is not, even if it would take
  everything in the clear; every refusal told apart, and whom it is about;
  one time limit for everything; never an address, a password or the
  server's words in a log, wherever it refuses; never 400 emails in any 24
  hours; the waits after trouble; a mail server with one silent address and a
  working one; the alerts, and what ends them, also after 30 quiet days; every
  email in both languages with the support contact, loading nothing; the test
  command; every shipped number of the table above.
- `tests/api/test_d122_email_links.py` (73 tests, 102 runs): nothing offered,
  asked for or sent while email is off; confirming once and only from inside
  the account; a new password once, within 30 minutes, and only while the
  account has the address; one answer, the same work and the same messages
  for an address with and without an account, and so again after the worker
  ran; every other reset link, staff code and session ended; never for staff
  or blocked accounts; a blocked account holds no inbox; the seven days
  before Telegram; every limit of an hour
  and of a day, and that none stops a valid link, a signed-in person, the
  owner's own browser or the making of an account; given up after 15 minutes
  and 6 hours; what people are told in long waits and short ones; one address
  that fails holds up nobody else, and slow emails hold up nothing else of the
  worker's; an email that may have gone out is never sent a second time; what
  the settings say (contact, lifetimes) is what the emails say and the links
  do; links that went out still work after email was switched off; no link,
  address or password in any log line of the whole way; each of the 12 rules
  the database itself keeps for the two tables.
- `tests/db/test_d122_email_contention.py` (13 tests, 41 runs), with several
  requests open at once: one link used twice, two links at once, one
  confirmation twice, the last place in the total, a new link while another
  is used, a link and a staff code, a link and staff stopping a code, a staff
  code and a change of password, a link and "Sign out on every device", a link
  and the old password, and, with email off, "Sign out on every device" beside
  a changed name and a sign-in by SMS, with Telegram and of staff.
- `tests/deployment/test_d122_email_on_the_server.py` (11 tests, 23 runs): the
  operator's command, and the guide's own command run exactly as it is
  written, once at a terminal, where the password is not shown while it is
  typed, and stopped halfway, which changes nothing.
- Web: `src/lib/email-link.test.ts` (31 tests). Browser journey, new:
  `e2e/email-links.mjs`, against the same stand-in, at 360 pixels. The
  accessibility check runs on 30 screens of it, some in English, some in
  Amharic, some in both: making an account; the account page (a link on its
  way, asked for again, asked for too often, confirmed, after a reset); the
  confirmation page (signed out, signed in, done, another account's link, an
  account without an address); "Forgot password?" (by email first, asked for,
  asked for too often); choosing the new password (also with one that is too
  short, and without a connection); a used link; and both pages without a
  link. It also sees that another account's link in the same tab never stands
  under the first one's address. Looked at once by hand in both languages,
  with the same accessibility check, but by no journey: "MarkX cannot send
  email right now" and "Too many emails were asked for from here" (the same
  box with other words), the confirmation page in a staff session and after
  the session ended, no connection while the new password is saved, the link
  of an account that was blocked since, and the request form with the check
  that a person is asking (with a stand-in for Cloudflare's).
- The production rehearsal has a new last section: the four settings in the
  launch's file, a wrong app password, the right one, the email itself, a
  launch run again that keeps them, and no secret in any log.

**On the old code** (`6a8b792`) every one of these fails: the 23 runs of the
server's tests each by themselves; the two API files, the contention file and
the web file cannot even be loaded, because what they test does not exist
there. **And the other way round:** 131 mistakes were put into the finished
code, one at a time (a limit left out, or a lock, or the check of the mail
server's certificate; a rule of the database dropped; a password written to a
log; the wrong one of two numbers on a page). Each made at least one of these
tests or the journey fail, but for one that changes nothing: the lock on a
link's own row is a second safety behind the one on the account's row.

**Reviewed twice before the pull request,** each finding checked by another
reviewer who tried to refute it. First by four independent reviewers
(security, sending, the website and its words, documents and completeness):
61 findings, all confirmed but for one point of one of them. Then, once those
were mended, by two new ones who had not seen the work before: 21 more, all
confirmed, 2 of them medium and 19 low. Three of these came from the first
mending itself: one person with many accounts could use up what is kept for
people MarkX knows, strangers could keep an owner from confirming their own
address, and "Sign out on every device" could end in an error beside a
sign-in. Each was mended, in the code, in a test or in these documents; what
stays as it is stands under "What remains".

## D-123 Professional redesign, part one: browsing (the founder's request of 11 December 2026, part 3 of 4)

**The founder's request of 11 December 2026, part 3 of 4** (part 4 is the
account, the shop and buying). **It replaces, in the blueprint's design
chapter,** "no shadows in lists" and words of 16 pixels or more (I.3: on a card,
two across on a phone, the name has 14 pixels and the shop 12), "a text label
on every icon" (I.2: the three lines, and on a phone the account and the cart,
are icons alone, each with a name for screen readers), the seller's level and
the freshness mark on every card (I.5, I.8: a card has a tick for a shop of
level 2 or higher and says only when a price has **not** been confirmed lately;
the product's own page says both in full), and the word beside the menu button
that D-118 had chosen. The blueprint file itself is left as it was, as
AGENTS.md requires; this entry is the record. **Follows** D-062 (the two sizes
of a photo), D-084 (the page-weight limit), D-100 (axe in the journeys), D-107
(the total to the door, lite mode), D-113 (white and green), D-114 (the
category tree) and D-118
(the header and its menu). **Accepted.** 22 December 2026, branch
`claude/dreamy-volta-uplbjm-part3`, from `main` at `6df94a6` (the merge of
part 2) with the complete history. **No migration: no table or column is added
or changed. MarkX moves no customer's money. Nothing deployed: no server was
reached; no account or paid resource was made.**

### What the founder asked

"The founder wants MarkX to look and feel as professional as the big
marketplaces, with its own white-and-green identity. Follow the proven layout
patterns of the major shopping apps, but never copy any company's logo, icons,
images or exact design.

1. A design system: one set of colours (white and green), type sizes, spacing,
   corners, shadows and icons, used everywhere.
2. Header: a dark green bar with the three-line button, the MarkX logo, a large
   search box, and the account and cart icons with the number of items in the
   cart. Remove the word "Menu" or any text beside the three lines.
3. Home page: products first, not words. A simple banner, category shortcuts
   with pictures, then rows or grids of product cards: popular, newly added,
   and the best prices. Every card has a photo, a name of up to two lines, a
   price, a rating if any, and the shop.
4. Category and search pages: a product grid (two cards across on phones), the
   number of results, and filters and sorting in a panel that slides up.
5. Product page: swipeable photos, price, every shop's offer, delivery or
   collection information, reviews, and a sticky "Add to cart" bar on phones.
6. Loading placeholders instead of blank space, and friendly empty states."

And for the pages of parts 3 and 4: "Keep every page within the existing
page-weight limit, and load pictures only when needed."

### 1. The design system

`docs/design/DESIGN_SYSTEM.md` describes it, with the place of each part in the
code. The colours are the founder's of D-113 with two more greens: mist
(`#f3f9f6`, every second line of a table) and sage (`#8fc4ae`, only inside
MarkX's drawings). Eight type sizes, spacing in steps of 4 pixels, one corner
for boxes and one for the panel, three shadows, 22 icons and 13 drawings. **It
is used everywhere, not only on the pages of this part:** Tailwind's own sizes,
corners and shadows are switched off, and a test (`design-system.test.ts`)
fails when any page, the shop's and the staff's too, uses a colour, size,
corner, shadow or icon that is not in it, or one written by hand beside it.

**Nothing is borrowed.** The layouts are the ones people know from the big
shopping apps; no logo, icon, picture or exact design of a company is copied.
The icons were drawn for MarkX (seven of them stood on MarkX's pages before
this change; some of those were redrawn) and then compared, line by line, with
52,241 pictures of sixteen well-known free icon sets: none is the same line. A
cross, an arrow, a tick or three lines look much alike everywhere. The drawings
of the categories, the banner and the empty box are new; the mark is the one of
blueprint I.3. Nothing of an icon set, font or photo collection is in MarkX.

### 2. The header

- A dark green bar that stays at the top: the three lines, alone; the mark; the
  language; the account; the cart with the number of items in it; and a large
  white search box, on a phone on a line of its own. On a wide screen the icons
  have their words below them, and someone signed in also has "Orders" there.
  On a phone held sideways, or with very large letters, the bar goes away with
  the page: it would cover up to half of the screen there.
- The search box keeps the words that were searched, on the page of results
  only. Its suggestions can now be reached with the keyboard too.
- **No word stands beside the three lines.** Their name, "Menu", is there for
  screen readers only.
- **The number counts items, not lines** (two of one phone and three of another
  are 5; above 99 it says "99+"). The server puts it into the page; adding,
  changing, removing, ordering and "Order again" change it at once, without
  asking for the page again, and so does signing in or out: it is always the
  number of whoever is there. The other tabs of the same browser follow. An
  empty cart shows none. A new route, `GET /cart/count`, gives it: it only
  reads, makes no cart, and moves nothing. Staff have no cart and no number.
- The phone's bottom bar keeps its five words and now marks the page shown,
  with a filled shape behind its icon.

### 3. The home page

- **A still banner** (blueprint I.5's "no banner carousel" stays): the
  existing "Compare prices from trusted shops", a drawing of price tags and
  "See all products".
- **The broad categories with their pictures**, in one row a finger swipes.
- **Three groups of products, all of which can be ordered now: popular, newly
  added, the best prices**, twelve at most in each (P-123-1). "Popular" is what
  sold most often on MarkX (P-123-2), and "See all" goes on in the same order.
  "Newly added" is what a shop first offered last, also when the product itself
  is an old one (P-123-5). "Best prices" are the lowest prices that their own
  shop confirmed lately (P-123-3). One new route, `GET /search/shelves`, gives
  all three; it counts as one search towards the limit per network, as the
  page's one search did before.
- **Every card shows one shop's one offer, never the best of two:** the photo,
  the name in up to two lines, the price, the rating if somebody rated it, and
  the shop whose price it is, with a tick when MarkX has verified it to level 2
  or higher (a screen reader says the level), and how many more shops have it
  ("+2 shops"). "From" stands
  before a price only where the offers really differ. A price its shop has not
  confirmed lately says so. A tap opens the version of the product that the
  price is for. The rating is the one the product's own page shows, with the
  reviews of merged products. The API gives all this beside the cards of every
  search (`on_cards`).
- **With the buyer's area chosen, the card is about the offer that costs least
  brought to the door there** (P-123-7): its shop, its price, the total to the
  door and how long it takes. "Lowest price" and the highest price in the
  filters go by that offer too, so that no card says one price and is sorted by
  another. A digital item says that nothing is delivered.
- The three lines on protection stay, at the end.
- **Not built, because the founder's list does not name them and MarkX never
  had them:** the "price drops of the week", "verified stores" and "recent
  orders" that the blueprint (D.1, I.5) also wants on the home page.

### 4. Categories and search

- Both show the number of products and **two cards across on a phone**, three or
  four on a wide screen, 24 to a page (P-123-4).
- **"Filter and sort"** opens a panel that slides up from the bottom of a phone
  and stands beside the products on a wide screen: the order (with "Newly
  added", new), the category, the highest price, condition, rating, seller
  level, the buyer's area, the speed of delivery, and only what is in stock:
  the filters that were there before, now on every category's page too. What is
  chosen stands in the page's address and beside the button, and each choice
  goes away with one tap. After "back" and "forward" the panel marks what the
  page shown was asked for.
- **With a condition or a seller level chosen, the price on every card is that
  of an offer that has it:** with "Used" chosen, a new phone's price is never
  shown, sorted by or added up to the door.
- **The panel needs no script:** it is the browser's own popover with a plain
  form in it. A tap beside it closes it and never reaches the page behind. It
  closes by itself when a tablet is turned to the wide form, or when the
  keyboard goes on to the page.
- **An address with an area or a category that MarkX does not have** (an old
  link, an area that is no longer served) shows the same page without it,
  instead of "MarkX could not answer just now". A page past the last one is the
  last one.
- **A page of all categories**, `/categories`, with a picture for each broad one
  and the ones inside it. The bottom bar's "Categories" opens it (it opened the
  search before).

### 5. The product page

- **Photos** in a strip that a finger swipes, one at a time, with "1 of 3"; two
  round buttons and small pictures on a wide screen. Only the first is fetched
  with the page.
- **The price**, the shop, its level, the condition and the warranty, then
  "Add to cart". **On a phone the price and "Add to cart" stay at the bottom of
  the screen**, in place of the bottom bar; after adding, the same bar says
  "Added to your cart" and leads there. When something goes wrong the bar says
  what, in words (no connection, a full cart, a digital item beside things that
  are delivered), and offers "Try again" where that can help. On a low screen,
  such as a phone held sideways, the bar stands in its place on the page, so
  that it never covers what is read.
- **"Add to cart" once more never lowers what the cart already holds**
  (P-123-6). Before this change it set four of something back to one, which
  the new number on the cart made plain to see.
- **The page opens with the first version of the product that can be ordered
  now** (it opened with the first of all, also when no shop sold it). Each
  version has a best offer of its own, with the reason why, and "Added to your
  cart" is said of the version that was added, not of the next one looked at.
- **Delivery and collection:** the buyer chooses an area and reads the fee, the
  time and the total to the door, and whether the shop can be collected from.
- **Every shop's offer**, in the order of before (D.7). The first one is the
  offer at the top of the page and says so; every other one that is in stock
  has its own "Add to cart". The links "Compare 3 offers" and "4 reviews" at
  the top stop below the header, where the heading can be read.
- Then the words and figures, the price history, the shops' own photos and the
  reviews. **Each photo and review now names its shop** ("Bole Phone House"),
  also when that shop does not sell the product today: the page had shown the
  short name of its address there ("bole-phone-house"). A shop that has stopped
  trading is named without a link, because it has no page. (`stores`, beside
  the reviews and beside the photos in the API's answers.)

### 6. Waiting, nothing and trouble

- **While the next page is on its way** its shape stands in its place, in the
  faintest greens, after 0.15 seconds, so that a quick page never flashes it:
  a product, a page of products, products with their filters, or lines one
  below the other. The phone's Back button then takes back the tap and leaves
  one where one was; before, it left the page one was still reading, too.
- **Nothing found, an empty category, an empty cart, no products yet:** a
  drawing, what it means in words, and a way on. A page that could not be read
  says so and offers to try again; it never says "no products".
- **A product that is gone, or an address that never was,** has a page of its
  own in the reader's language, with the header, a drawing and two ways on. It
  was a bare line before, for an unknown address in English only. An unknown
  address says its words with the first answer, before any script has loaded
  (`proxy.ts`, `lib/pages.ts`).
- Someone who asked their phone for less movement gets none.
- **Letters twice as large** (a setting of many phones) fit the screen on every
  one of these pages; a card stands alone on its line where two would cut a
  price off, the words beside a picture or a choice move below it where they
  would have room for a few letters only, a long name in the bottom bar goes on
  in a second line, and nothing stays over the page.
- **A word longer than the screen,** which anybody can write into a review, or
  a shop into its opening hours, goes on in the next line. Such a word in its
  opening hours made a shop's page far wider than a phone before.
- In the contrast themes of Windows, buttons, fields and the search box keep
  their frames, and what is chosen is marked in the theme's colours.

### 7. Page weight

The limit is untouched (D-084): 210 KB before the pictures, of which at most
170 KB of scripts. The journeys' own check weighs the same five pages as
before; the finished code on this session's computer, in KB as they travel:

| Page | Before the pictures | Of it scripts | Pictures before scrolling |
| --- | --- | --- | --- |
| Home | 189.4 | 158.6 | 3.2 |
| Search | 187.5 | 160.6 | 1.7 |
| Product, Amharic | 190.5 | 162.1 | 2.1 |
| Product, English | 188.6 | 162.1 | 2.1 |
| Sign in | 203.3 | 165.5 | 0 |

The pull request's run prints GitHub's own numbers. Every page of this part was
also weighed in both languages with 29 made-up products, more than the journeys
have: none is over. The heaviest is the home page in Amharic (196.5 KB, of it
158.6 KB of scripts); the empty cart needs the most scripts (162.8 KB).

How it fits: the icons and drawings are lines in the page itself, not files;
there is no new library; a picture is fetched when it is near the screen (at
most four before one scrolls, one on a product's page).

### 8. PROVISIONAL values, seven (THE FOUNDER MUST CONFIRM OR CHANGE THEM BEFORE MARKX GOES LIVE)

| Id | Value | Why |
| --- | --- | --- |
| P-123-1 | **Twelve products** in each group of the home page (`SHELF_SIZE`); of "Popular" and "Best prices" a phone shows the first six, three lines of two | Twelve fill lines of two, three, four and six; a phone's page stays short |
| P-123-2 | **Popular** means sold most often on MarkX (completed orders, all of them since MarkX began); where as many were sold, the product that more shops sell comes first | The only popularity MarkX can prove. Before the first sales it shows what most shops sell |
| P-123-3 | **Best prices** means the lowest prices that can be ordered now and that their own shop confirmed in the last 3 days (`offers.sink_after_days`); of two equal ones, the product that sells more | MarkX knows no "former price", so it promises no discount. Cheap kinds of goods come first by nature |
| P-123-4 | **24 products** to a page of results (search had 20) | Whole lines of two, three and four |
| P-123-5 | **Newly added** counts from the day a shop first offered the product on MarkX | A product in the catalogue that no shop sells is of no use to a buyer |
| P-123-6 | **"Add to cart" for something the cart already holds keeps the larger number**: it neither adds one more nor lowers it. The cart is where the number is changed | A tap repeated on a bad connection must not order two; the same rule as "Order again" (P-106-3) |
| P-123-7 | **With the buyer's area chosen, the cards, "Lowest price" and the highest price in the filters go by the offer that costs least brought to the door there**, delivery included, even where another shop asks less at its counter | That is what the buyer pays. A card then says one shop, one price and one total that belong together |

### 9. Checked

- **New:** `tests/api/test_d123_browsing.py`, 44 tests in 45 runs; 86 tests in
  eleven new files of the website; and the browser journey `browsing.mjs`, ten
  sections, which runs in `journeys.yml` with the others. The sweep of every
  page got one more address, `/categories`. **No older test, journey or check
  was changed or removed.**
- **On the code of before** (`562d2fc`, part 2 without its last commit, which
  touches the security check only) all 45 runs fail, every one of the eleven
  files fails, and the journey stops at its first step: "the three lines have
  words beside them: Menu".
- **Mistakes planted on purpose** in the finished code, one at a time: 98 in
  the API and 110 in the website. Every one was noticed but one in the API,
  which nobody could see: what is sold out has no price and stands last either
  way.
- **Everything together:** 2,966 runs of the API's tests and 450 of the
  website's passed, none failed; every browser journey passed, with the
  accessibility check on 158 pages in both languages.
- **By eye:** every page of the 48 screenshots, letters at 125, 150 and 200 per
  cent, 320 pixels, a phone held sideways, a word longer than the screen in
  names, reviews and opening hours, the keyboard alone, dark mode and the
  contrast themes of Windows, no script at all, and a slow connection. Only in
  Chromium: Safari, Firefox and a real phone are UNKNOWN.
- **Speed,** measured on this session's computer with 8,000 products and
  15,680 offers: the home page asks the database 28 questions, however many
  products there are, and takes 84 to 99 ms (before: 9 questions and 34 ms); a
  search asks 17 to 24 and takes 33 to 140 ms (before: 9 or 10, and 22 to
  117 ms); the suggestions while somebody types ask 10 and take 24 ms.

### 10. What remains, and what is not known

- "Best prices" cannot mean "cheaper than last week" yet: that needs a rule of
  the founder for what counts as a deal (the blueprint's "this week's price
  drops", I.5). Until then a shop that asks 1 birr for something stands first
  there. Staff can take such an offer down; no rule stops it by itself.
- On a phone, the Back button while "Filter and sort" is open leaves the page,
  as with every panel the browser itself draws. The cross, a tap beside the
  panel and "Show products" close it.
- The product page shows every offer on one page. With very many shops for one
  product it would become long; the most in the demo data are three.
- While MarkX has few products, the same ones stand in all three groups of the
  home page: each group is one of the founder's three lists, whole.
- A card on a shop's own page opens the product's page with that shop's
  version, where a cheaper shop's offer may stand first, as always on that page
  (D.7).
- A product, category or shop that is gone still answers with an empty page
  until its scripts are there, as before: the page only finds out while it is
  being made. Without any script it stays empty.
- Whether real phones with little memory scroll as smoothly as the test browser
  is UNKNOWN: no such phone was at hand. Nor was an iPhone: Safari and Firefox
  are untested. A browser too old for the panel shows the filters in the page.
- A native speaker's review of the Amharic is UNKNOWN.

## D-124 Professional redesign, part two: the account, the shop and buying (the founder's request of 11 December 2026, part 4 of 4)

**The founder's request of 11 December 2026, part 4 of 4.** It puts the pages
that D-123 left as they were into the same design system
(`docs/design/DESIGN_SYSTEM.md`): the account, the seller centre, the cart,
checkout, the orders and the pages for signing in. **It replaces** the frame
of the seller dashboard of D-075 (a row of links in the header of a wide screen,
words alone at the bottom of a phone), whose name is now the seller centre.
**It departs from the blueprint in four points,** each named with its reason in
section 8; the blueprint stays as it was. **Follows** D-036 (the cart), D-048
(tracking links, which it makes stricter: section 6), D-073 (a shop's figures),
D-075 (the seller dashboard), D-077 (the account), D-084 (the page-weight
limit), D-108 (guests), D-115 (digital items),
D-116 and D-117 (bills and the founding months), D-118 (the side menu), D-119 to
D-122 (signing in) and D-123. **Accepted.** 22 December 2026, branch
`claude/dreamy-volta-uplbjm-part4`, from `main` at `3b15b0c` (the merge of
part 3) with the complete history; `main` at `17cfd43` (D-125) was brought in
before the last checks. **No migration: no table or column is added
or changed. MarkX moves no customer's money. Nothing deployed: no server was
reached; no account or paid resource was made.**

### What the founder asked

"1. Account page, organized like the big apps: a profile header, then clear
sections: Orders (to receive, to review, all), Addresses, Sign-in and security
(email, password, Telegram), Notifications, Language, Seller centre (or "Become
a seller"), Help and support, Sign out. No long, unorganized lists of settings.
2. Seller centre: a summary first (new orders, orders to prepare, this month's
sales, fees and bills), then quick actions (add a listing, add an offer, orders,
bills).
3. Cart, checkout and order pages in the same design system, with clear steps
and totals."

And for the pages of parts 3 and 4: "Keep every page within the existing
page-weight limit, and load pictures only when needed."

### 1. The account

- **It opens as a short menu:** the first letter of the name, the name, who is
  signed in and a pencil to change the name; then the orders, in three:
  **To receive** and **To review** with how many wait there, and **All
  orders**; then one list, each line with an icon and what stands there now:
  Addresses ("1 saved"), Sign-in and security, Notifications ("3 new"),
  Language, the Seller centre with the shop's name, or "Become a seller", Help
  and support; and "Sign out".
- **Each place opens alone,** with a way back to the menu. The part is in the
  page's address (`/account?show=addresses`), so the phone's Back button, a
  link and a page without any script all work (`lib/account-parts.ts`). A page
  asks the API only for what it shows.
- **Addresses:** the photo of a gate is folded away under a title that says
  whether there is one, and is fetched only when it is opened. As before, an
  address is not changed but removed and typed again.
- **Sign-in and security** has the email address and its password, Telegram,
  and "Sign out on every device" for a lost phone, with the same words and the
  same rules as before (D-119 to D-122). The pages the emails open and the
  messages about signing in lead there.
- **A message is one link, the whole of it,** to what it is about.
- **Language** has both languages: the one of MarkX's pages, and the one of the
  messages MarkX sends.
- **Help and support** leads to the answers and to MarkX's contact, and has the
  request for a copy of one's data or for closing the account.
- **The page's plain address,** `/account`, shows the menu first and then every
  part below it, one after the other. Links from before this change and MarkX's
  own checks use it, and no check may be changed. Of the messages it shows the
  newest ten and a link to the older ones. Every link in the header, the bottom
  bar and the side menu opens the short menu; only someone who has just made an
  account arrives at the plain address.

### 2. The orders

- **The list** has the same three views side by side, a card for each order
  with its shops, the photo of its first item, its day, its status in words and
  its total, and "Older orders" at the end: the page showed only the newest
  twenty before, with no way to the older ones.
- **An order** shows each shop's part on a card: where it is, step by step
  (Ordered, Confirmed, Packed, On the way, Received; for collection and for
  digital items their own steps), with the time of each; the shop's telephone;
  what was bought, with a line for the items, the delivery and the total; and
  the whole history, folded. **What the buyer needs now stands before the
  steps:** the code for the goods while they are on their way, "The goods are
  right" once they are there, and after a delivery that failed that the shop
  tries again. A part that ended another way says so, and
  why, in the page's language: MarkX's own reasons stood there as code words
  before ("no_answer_in_time").
- Then the whole order with its total and **where it goes**: the address as it
  was when it was ordered. It stood nowhere on the page before.
- **An order from several shops says what still waits.** The API calls it
  completed as soon as nothing moves any more and one part was handed over
  (D-038); while the buyer has not said yet that the goods of a part are right,
  or a problem is open, the page and the list say that part's word instead. A
  part that was declined, cancelled or brought back comes off the total, on a
  line of its own: nobody pays for it.
- **Cancelling is asked about once more,** for someone with an account as for a
  guest (D-109); a double tap on the button never answers the question.
- After an order is placed its page says so, and what is done there (the goods
  are right, a problem reported, a part cancelled) is confirmed with the
  order's new state.
- Cash for goods collected at the shop is called "Cash at the shop"; before, it
  was "Cash at the door" there too.
- **A guest's order** (D-108) is drawn from the same parts.
- The message about an order that ran out of time blames nobody: "Order … was
  cancelled because it was not completed in time." Before, the buyer read that
  the shop did not send it, also when it was the buyer who had not collected
  it.

### 3. The cart and checkout

- **The cart:** a card for each shop; every line has its photo, the version,
  the number, the price of one where there are several, and what the line
  comes to. **What the items come to and "Continue to checkout" stay at the
  bottom of a phone's screen,** and stand beside the cards on a wide one. The
  delivery is said to come at checkout. **A line opens the version that is in
  the cart:** before, it opened the product with whichever version stood first
  (the API's cart now names the version, `variant_id`).
- **Checkout says its four steps,** Address, Delivery, Payment and Review, with
  a tick on the done ones; each is a card. **What the order comes to so far**
  stays at the bottom of a phone's screen with the button for the next step,
  stands beside the cards on a wide one, and follows every choice. "Review"
  takes the reader to the last card: the address, the payment, each shop's
  goods with their delivery, what the server says each part and the whole order
  come to, what to read before ordering, and "Place order". When that is not
  what stood on the page a moment before, it says that a price or fee has
  changed. A buyer with an account and a guest see the same. **What is placed is
  what was reviewed:** the ways of delivery are those the server worked the
  total out with, and the goods in the review are the ones it counted
  (`items` of each shop in the quote, new in the API), not those the page
  still showed.
- **An address that has been typed is not passed over:** "Review" saves it
  first, and says so. An address typed at checkout is used at once, with the
  first way of delivery its shop offers there.
- **What only the cart puts right is said at once.** A price that changed, or
  an item that is gone, is named at checkout before anything is typed, or in
  the place of the review when it happens there, and the way to the cart stands
  where the button was. Before, one could fill in everything and was refused at
  "Review", or at "Place order" again and again. When the cart was read again,
  the delivery the buyer had chosen stays chosen where the shop still offers
  it; where it does not, checkout names what is gone and what stands chosen
  instead.
- An address in a sub-city where MarkX does not deliver any more says so, also
  when the sub-city is switched off while checkout is open. Before, checkout
  stopped at its first step there, without a word.
- An empty cart says so at checkout at once. Before, one could type an address
  and press "Review" to be told. Whoever has signed out in another tab meanwhile
  is asked to sign in again, and never reads that the cart is empty: it is not.
- **The cart keeps what was typed:** the note for an item made to order is saved
  with "Continue to checkout" too, not only with its own button. When a new
  number is lost with the connection, "Try again" sends that number.
- A phone number too short or too long to be one is named as the reason, and
  the field for it is chosen; before, the page said only that an answer was
  not valid. A message goes away once something is changed.
- Someone signed in as MarkX staff, who cannot shop in that session, reads so
  on the cart and at checkout instead of a page that fails.

### 4. The seller centre

- **The summary first:** new orders, with the time by which the first of them
  wants its answer; the orders to prepare; this month's sales, with how many
  orders; and fees and bills: what is to pay now and by when, in red once the
  day has passed, and MarkX's fee of this month so far or, in the free founding
  months, until when there is none. What waits for the shop has a green number
  and a green frame. **Each number opens the page that shows it:** the lists of
  orders, the figures, which now begin with this month's sales, and the bills,
  which now begin with what several unpaid ones come to together and with this
  month's fee. **Then the quick actions:** "Add a
  listing", "Add an offer", "Orders", "Bills". A new route,
  `GET /seller/{seller_id}/summary`, gives the four numbers; it only reads.
  **Each member of a shop sees only what their role may see** (blueprint C.3):
  someone who handles orders sees no bills, and the page has no empty place for
  them.
- **A buyer's problem stands above everything else** (P-124-7), in the seller
  centre and above the shop's orders, whichever of their lists is open: which
  order it is about, and the way to it, until the shop has had the last word or
  MarkX has decided. On that order's page the buyer's words, the photos and the
  form for the answer come first. Before, it was one order among the others in
  the list.
- **It goes by how the shop stands.** An applicant reads first what is missing,
  as before, and no numbers of orders there cannot be. A refused application
  says so with MarkX's reason, word for word (P-124-8; `review_note`, new on
  `/me`), and the form where MarkX's staff write that reason says that the
  applicant reads it. A closed shop says that it is closed. Both offer the way
  to open another (D-118) and MarkX's help. Before, both said that the member's
  role did not open the page. A suspended shop reads so and whom to ask.
- **A shop that may not trade is not offered what it would be refused:** its
  offers and listings can be read and not changed, no photo can be added (one
  can be taken down, after a question), a new order can only be declined, and
  each page says why. Once an application is sent, the legal details are read,
  and only the telephone number has a form; once it is approved, the shop's web
  address is read too. Before, every such button led to a refusal. Four things
  are still offered and then refused in words; section 12 names them. **When
  MarkX has paused a shop's orders for a bill, every member is told,** the
  reason only to who may see the bills.
- **The orders, the offers and the listings:** newest first, fifty to a page
  with the way to the older ones at the end; before, each list ended at fifty
  without a word, the offers at the oldest fifty, so that a new one could not
  be reached (`newest_first` and `before`, new on the API's list of offers).
  Where another order wants its answer first, one line above the list names it
  and leads to it. The list itself keeps its order, which the older checks read.
- **An order's page** begins with what the shop is to do, above the steps:
  "Accept the order" stands on the first screen of a phone, also of one 360
  pixels wide and 640 high, in both languages. Above it stand MarkX's fee on
  this order and what the buyer asked for with an item (a long note pushes the
  button down); what is the same for every order stands below it. An order that
  came to nothing never says "You receive" an amount, nor does one the shop has
  given the money back for. The steps, a refund and the history speak to the
  shop, not to the buyer ("You refunded the buyer"). When an order has moved on
  in another window, or the answer to a tap was lost, the page is read again and
  says so.
- **"Saved" is said only of what was saved.** Whoever types a new price and then
  pauses the offer, or puts it on sale again, reads that the price is not saved
  yet, and "Save" stays green.
- **A listing is made once.** When the answer to "Publish listing" is lost, "Try
  again" first looks whether it has arrived, and then leads to it.
- **A frame of its own:** the dark green bar with the shop's name; the shop's
  screens beside the page from a tablet's width on (768 pixels); on a phone the
  four most used at the bottom and, as the fifth place, "More", which leads to
  all of them on the overview, each with its icon.
- "Seller centre" in the account and "Your shop" in the side menu open the
  summary. The short address `/seller` still opens the first piece of work, for
  an owner the orders, as the checks that exist expect.
- **The team:** one tap takes someone off it, as before; who that was is then
  said above the list, with "Add again". A question before it would be the
  usual way, but two older checks press the button once and wait for the
  person to be gone, and no check may be changed. A manager can leave the shop
  themselves, after a question, and their account then says so; the owner
  cannot. **A photo of a listing** goes only after a question, and so does the
  whole listing.
- "Use my phone's location" on the form for legal details worked for nobody:
  the site's own rules for the browser forbade it. They now allow it to MarkX's
  own pages, and to no other site's.
- Orders, offers, listings, reviews, customers, performance, bills, the shop's
  page, team, documents, legal details and the payout account have the same
  cards, fields, buttons and words of status.
- **Words and not codes, and right for one and for many.** Where a shop looks
  for a product to sell, the category stands with its name; before, it was the
  code from the address ("electronics/phones"). A new offer is named above the
  list it now stands in. The list of customers says how each order was handed
  over: goods collected at the shop were not "delivered" (`delivery_method`, new
  in the API's list). Counted things read "Completed
  orders: 1" instead of "1 completed orders". In Amharic, "orders received" and
  "orders accepted" among a shop's figures had the same words; now they differ.

### 5. One action at a time

- **A button works once.** From the tap until the page has been read again,
  and a second longer, every other button of the page that changes something
  waits (`lib/acting.ts`). Before, the next step stood where the finger was as
  soon as the page came, and a second tap on "Accept the order" marked it as
  packed, which nobody can take back. A question before something that cannot be
  taken back takes no "yes" in its first second, and the keyboard stands on
  "no". Whoever goes on to another page while an action is on its way finds its
  buttons ready a second after the answer.
- Buttons with nothing beside them that a second tap could reach guard only
  themselves: the forms for signing in and those the emails open, "Add to cart",
  asking for a product, reporting one, a link that invites someone, opening a
  digital item or a document, sending a new listing, and signing out. Checkout
  has a guard of its own (`lib/ordering.ts`).
- **What came of it is said,** and read out to whoever listens: the place of
  the keyboard, which went away with the button, moves to the words, or back to
  the button, or to the heading of that part of the page.
- What went wrong comes into view with its "Try again", above the bars at the
  bottom.

### 6. A link to follow an order says less (stricter than D-048)

Whoever holds the link sees where the order is, and never the code for the
goods (D-048). They also read why a part had ended, why a delivery had failed
and what was noted with each step: words a shop or a buyer wrote to each other.
**These are now told only to the person who ordered:** on their own order page,
and on the link of an order placed without an account, which is that person's
only page. The API leaves them out, not only the page.

### 7. Trouble, and nothing there

- **A page never says "nothing here" when the truth is that it could not be
  read.** The orders, most of a shop's lists and the parts of the account said
  "You have no orders yet" and the like when the API did not answer. Now the
  page says that MarkX could not answer and offers to try again; where only one
  part of a page is missing, the rest stands and that part says it.
- **"Not found" is said only of what the API does not know.** Before, any
  failure on an order's or a listing's page read as if it were gone.
- **Nobody who is signed in is sent to sign in again** because MarkX did not
  answer: only the API's own "not signed in" leads there.
- **Three refusals have words now:** more addresses than an account can keep,
  an order at one's own shop, and a stock lower than what is reserved for
  orders. They read "Something went wrong" before.
- A screen that a member's role does not open says so in words; most of them
  looked empty. Someone signed in as MarkX staff who opens a buyer's orders is
  told that staff have none, with a way to sign out; the page said "You have no
  orders yet".
- An empty list says so in words, with a drawing where it has the page to
  itself. A buyer's has a way on there too; a shop's has none: what fills it
  comes from buyers, or the button for it stands above it.
- **After a lost connection, "Try again" at checkout goes by what is chosen
  now.** Before, it ordered with the address, the delivery and the payment
  chosen when the connection was lost, also when the buyer had chosen others
  since. An order is still placed only once (D-100): if the lost one had arrived
  after all, or arrives while the buyer orders again, whatever they press next
  leads to that order. **If something was changed in between, the page says that
  it was placed as it was first sent,** that the change is not in it, and what
  to do: cancel it before the shop answers, and order again. A guest reads the
  name, the telephone, the place and the payment of that order there. Before,
  "Review" then said that the cart was empty, and nothing of the order.
- **Two messages written at the same moment** (a shop declines, another shop
  has the same thing) keep their order, the later one first. Before, they stood
  in whatever order the database found them.
- The browser's tab names each of these pages, and an order by its code; all
  of them had the same title before. **When MarkX does not answer, the page that
  says so has a title too:** what a title had to read failed together with the
  page, and then there was none. The pages of a product, a category and a shop
  had this fault before; an order's page would have had it from now on
  (`network-recovery.mjs` found it). Now the site's own title stands.
- **With letters twice as large** no page is wider than a phone's screen of 360
  pixels, and the words beside a photo or a choice move below it where they
  would have room for a few letters only. The bars at the bottom, the one with
  the sum and the site's own, go with the page where the screen is low, such as
  on a phone held sideways, instead of covering it; at checkout the site's own
  is away on every screen. **A name longer than the screen** goes on in the next
  line.
- **The space beside the words of a button or a choice does not grow with the
  letters.** GitHub's computer has a wider font than this session's, and its
  first run of the new journey found a telephone number in three lines on the
  page of a shop's customers. The address chosen at checkout had the same
  fault. With letters of the usual size nothing has changed.
- **A keyboard keeps its place.** When a tap has emptied the page or changed what
  the cart is, the place of the keyboard goes to the words that say so, and they
  are read out; the form for a problem begins at its first answer.
- **The filters panel of D-123 closed again at once** when the keyboard opened
  it just after the screen had become narrower: the browser says a moment later
  that the width has changed, and the panel took that for a screen with room to
  show it beside the page. It closes now only when there is that room. The
  journey of D-123 failed once on GitHub for this reason ("the keyboard does not
  open the panel"; D-125 names it as not known). Here it happened once in 70
  tries on a busy computer before the change, and never in 400 after it.

### 8. What it changes in the blueprint

| The blueprint says | What is built | Why |
| --- | --- | --- |
| I.4: the seller dashboard has a bottom bar with Orders, Offers, Stock, Performance and More, and opens on the orders that need an answer | Overview, Orders, Offers, Reviews and More, as since D-075, which had no "More"; the account and the side menu open the summary. `/seller` still opens the orders | The founder asked for a summary first; the orders that need an answer are its first number |
| D.10 and I.5: checkout is one page and one column | One column on a phone; on a wide screen what the order comes to stands beside the steps | The founder asked for clear totals; there they are in sight at every step |
| D.26 and I.3: Amharic words of 16 pixels or larger | As D-123 has it for the cards: notes have 14 pixels, and the smallest signs 12 (`docs/design/DESIGN_SYSTEM.md`, "Type", names every one) | A phone's screen holds more at a glance, as in the big shops' apps; whoever sets larger letters gets them everywhere |
| D.10: the cart has the delivery choice and fee of each shop | They stand at checkout, as before this change; the cart now says so | The fee depends on the address, which checkout asks for |

### 9. Page weight

The limit is untouched (D-084): 210 KB before the pictures, of which at most
170 KB of scripts. The five pages that the journeys weigh and every page of
this part were weighed the same way on the finished code, in both languages, on
this session's computer. **None is over.** The heaviest, in KB as they travel:

| Page | Before the pictures | Of it scripts |
| --- | --- | --- |
| Checkout as a guest, Amharic | 207.6 | 168.1 |
| A shop's order with a problem, Amharic | 206.5 | 162.2 |
| Checkout, Amharic | 206.1 | 167.9 |
| An order, Amharic | 204.4 | 164.7 |
| Checkout as a guest, English | 203.8 | 168.1 |
| A shop's offers, Amharic | 203.3 | 158.4 |
| The settings of a shop's page, Amharic | 202.4 | 164.3 |
| The seller centre, Amharic | 200.5 | 160.0 |
| Notifications, Amharic | 198.5 | 165.9 |
| The account, Amharic | 191.6 | 165.9 |
| The cart, Amharic | 190.0 | 162.3 |

Checkout as a guest in Amharic comes nearest to both limits: 2.4 KB of the page
and 1.9 KB of its scripts are left. What is added there next has to take
something away first. The account asks the API only for the part that is shown;
the pictures of an order wait until they are near the screen; no library was
added. One thing was taken away from every page of the site: Next.js puts the
page for a failure of the whole site (`global-error.tsx`) into the script of
all of them, and that page brought the code for links a second time, about
3 KB. It has a plain link now, and a test sees to it.

### 10. PROVISIONAL values, eight (THE FOUNDER MUST CONFIRM OR CHANGE THEM BEFORE MARKX GOES LIVE)

| Id | Value | Why |
| --- | --- | --- |
| P-124-1 | **To receive** counts an order until every shop's part has ended: also one that was handed over, until the buyer says the goods are right or the time for reporting a problem runs out; and one with an open problem, until it is decided | The buyer still has something to do there, so it must not leave their sight |
| P-124-2 | **To review** counts products, not orders: every bought item that can still be rated | It is what the page behind it lists |
| P-124-3 | **Orders to prepare** are the ones the shop has accepted, paid or not, and not marked as packed yet | The shop's next piece of work |
| P-124-4 | **This month's sales** are the items of the orders completed since the first day of the month, Addis Ababa time, without the delivery. An order the shop refunds after it was completed still counts; only MarkX's fee on it is taken back (D-116) | The month of MarkX's bill (D-116), and the same sum as long as every sale has a line on it; a sale with no fee for another reason than the free months has none (P-116-3) |
| P-124-5 | **Fees and bills** shows first what the bills already sent and not paid come to; below it MarkX's fee on this month's sales so far, or the day the free founding months end | What has to be paid now comes first; the rest is no debt yet |
| P-124-6 | **Twenty orders** to a page of the buyer's list; fifty to a page of a shop's orders, offers and listings | The numbers the pages showed before |
| P-124-7 | **A buyer's problem** stands at the top of the seller centre and of the shop's orders until the shop has had the last word in it, or MarkX has decided it; a new message of the buyer brings it back | The buyer waits, and MarkX decides with what both have said |
| P-124-8 | **A refused applicant reads the reason** MarkX's staff wrote, word for word, and may apply again (P-118-2) | They can put right what was wrong; and staff are told so where they write it |

### 11. Checked

- **New:** `tests/api/test_d124_account_and_seller_centre.py`, 23 tests in 26 runs;
  251 tests in 25 new files of the website and two more in
  `notifications.test.ts`; and two browser journeys, which run in `journeys.yml`
  with the others: `account-and-seller-centre.mjs`, fourteen steps from an empty
  account to a buyer's problem that the shop answers, and
  `lost-and-changed.mjs`, nine steps in which answers are lost, a second tab is
  open, and a shop or MarkX changes something while somebody buys or sells.
  **No older test, journey or check was changed or removed.**
- **On the code of before** (part 3's last commit) every one of these tests
  fails, and both journeys stop at their first step.
- **Mistakes planted on purpose** in the finished code, one at a time: 58 in
  the API and 259 in the website. All were noticed but five,
  and those five change nothing: another part of the code does the same.
- **Everything together:** 3,036 runs of the API's tests (2,993, then the 43 of
  D-125 once `main` had them) and 703 of the website's passed, none failed;
  every browser journey passed, with the accessibility check on 158 pages in
  both languages. One older journey, `network-recovery.mjs`, had found a fault
  first: a page without a title (section 7).
- **An independent review** of the finished code, the last of several, named 27
  points. What was wrong for buyers, shops, money, stock, privacy, signing in or
  accessibility is mended, each with a test; the smaller wishes are in
  section 12.
- **By eye:** every page of the 156 screenshots, letters at 200 per cent, 320
  pixels, the keyboard alone, the contrast themes of Windows, and no script at
  all. Only in Chromium: Safari, Firefox and a real phone are UNKNOWN.

### 12. What remains, and what is not known

- **The pages of MarkX's staff** keep their layout. They use the same colours,
  sizes and shapes (D-123), but no one asked for a new arrangement there.
- The plain address of the account shows all parts below the menu (section 1).
- The numbers on the account and in the seller centre are those of the moment
  the page was opened. They change with the next page, not by themselves.
- A shop's orders are listed newest first, not by when their answer is due; the
  one due first is named above them (section 4).
- With letters twice as large a single long word may be broken once, in the
  middle of a line of its own. On a device whose own letters are wide that can
  happen at the usual size too: "Categories" in the bar at the bottom.
  **Since D-128 the words of the bar stay on one line.**
- **A guest who loads the page again after ordering loses the link to the
  order,** as before (D-108): it is shown once, with the words "Save this link
  now." **Since D-128 the same tab finds it again for 30 minutes.**
- **Four things are still offered to a shop and then refused in words:** the
  roles in a team that cannot be given yet (an older test holds that list), a
  place in the team when none is free, the team of an individual seller, and
  "Send my application" while something is missing. **Done on 23 December 2026:
  the first three in D-127, the last in D-128.**
- "Mark as packed" and the steps after it have no question before them. They
  cannot be taken back; the second's pause (section 5) is all that guards them.
- A message about a problem, sent again after a lost connection, may arrive
  twice: only orders have a key against that (D-100), and a new listing is
  looked for (section 4). What happens to a suggested product was not tried.
  **Since D-128 messages, photos of a problem and suggested products have a key
  too.**
- A shop's answer to a problem that MarkX has decided meanwhile is refused in
  words, but the page is not read again by itself. **Since D-128 it is.**
- Some fifteen older browser journeys measure the width of a page in a way that
  sees nothing on an emulated phone. No check may be changed; the journeys of
  the new design measure their pages rightly.
  **Done on 23 December 2026 (D-126): fourteen journeys now measure rightly,
  and no page was too wide.**
- When a page is read again, as after every action, Next.js makes its title
  anew, and for a third of a second the browser may show none. That harms
  nobody and is left as it is: the way to switch it off would hold back the
  placeholders of D-123 while a page loads. The two new journeys wait for the
  title before they check a page; an older one whose accessibility check comes
  just then would fail by chance, and passes when it is run again.
  **Since D-126 the accessibility check itself waits for the title, in every
  journey.**
- For its list of orders the API asks the database eight times for each order,
  as before this change; with twenty orders to a page that is quick enough, and
  it is the first thing to better when it is not.
- An order placed before this change has the same steps; a time that MarkX did
  not note then is left out.
- **GitHub's check of the API** needed nearly all the time it might take, or
  more than that on a slow machine. The founder has decided what is done about
  it (F-39), and it is done (D-125): the tests of this part joined the four
  parts by themselves.
- Whether Safari and Firefox show these pages the same is UNKNOWN: neither was
  at hand. Nor was a real phone. A native speaker's review of the Amharic is
  UNKNOWN.

## D-125 The API tests run in four parts at the same time, with a guard that no test is lost; the picomatch exception is removed

**Engineering decision at the founder's request, 22 December 2026.** Branch
`claude/optimistic-ritchie-qnrbbm`, from `main` at `3b15b0c` (the merge of
pull request #31, D-123) with the complete history; pull request #33.
**Follows** D-097 (one run per change; "CI result") and D-084 (the npm
audit's list of exceptions). D-124 is the number of the session that builds
part 4 of the redesign at the same time. **The CI workflow, one helper for
it, one new test file and documents only: nothing under `apps/api/markx` or
`apps/web` changed, and no existing test, check, command, setting or image.
No migration. Nothing deployed; no account, no paid resource, no money.**

### The problem

The API tests ran one after another as one step of the job "API (lint,
types, migrations, tests)", whose time limit is 30 minutes. On 22 December
2026:

- CI run 232 (pull request #31, `efb89ba`): the job passed in 25 minutes
  34 seconds, 23 minutes 54 seconds of them the tests (2,963 passed, 3
  skipped).
- CI run 233 (the same code, merged into `main` as `3b15b0c`): GitHub
  stopped the job at 30 minutes, twice. The tests stood at 92% the first
  time and at 87% the second; no test had failed. The machines GitHub gave
  that run were about a quarter slower (1.25 and 1.26 times, measured at the
  same place in the tests).

So `main` showed a failed check although nothing was wrong, and part 4 adds
more tests.

### What changed

1. **Four parts at the same time** (`.github/workflows/ci.yml`, the new job
   "API tests (part 1 of 4)" to "(part 4 of 4)"). Each part is a job of its
   own on a machine of its own, with its own PostgreSQL and MinIO. They are
   the API job's very services and settings: the workflow gives those two
   blocks a name and the parts use them by that name, so there is no copy
   that could differ. Each part is prepared by the same five steps and runs
   the same command as before, `uv run pytest -q -p no:cacheprovider`, with
   only this after it: which part it is, and where it writes down what it
   ran. The limit of each part is 30 minutes, as it was. A part that fails
   does not stop the others.
2. **Nobody keeps a list of which file runs where.**
   `.github/scripts/api_test_parts.py` is loaded by pytest. Every part
   collects every test, as pytest always does, and one rule deals the test
   FILES out: the longest file first, each to the part with the least to do
   so far. A file always runs whole, in one part, in the order it always
   ran. How long a file takes is read from
   `.github/scripts/api-test-timings.json`, measured on GitHub. A file that
   is not in it, a new one, counts as an average test for each of its tests.
   **So a new test file joins a part by itself,** and the timings only
   decide how even the parts are, never whether a test runs.
3. **A guard** (the new job "API tests (every test ran exactly once)"). It
   asks pytest itself, without the helper, for the full list of tests, and
   compares that list with what the four parts wrote down while they ran.
   It fails when a test of the list ran in no part, when a test ran twice,
   when a part was given another list than the full one or did not run all
   of its share, and when a part did not run to its end or left no record.
   It runs after a part failed or was stopped too, and names what is
   missing. A test that failed did run: its own part reports that.
4. **The other steps of the API job run once, exactly as before:** lint,
   formatting, types, the migrations, the API description (both copies) and
   both recovery drills. Only the tests step left that job; its name now
   ends "recovery drills" instead of "tests". `main` has no rule that names
   a check (read from GitHub on 22 December 2026), so no name was needed
   elsewhere.
5. **"CI result" is still the one final result.** It waits for the four
   parts, which GitHub gives one result together, and for the guard. It
   fails when any part failed, was stopped (the time limit too) or was
   skipped on a code change, and when the guard did. A change to documents
   only still skips the heavy jobs, these two among them, and passes.
6. **The picomatch exception is removed** from
   `.github/security/npm-audit-allowlist.json`. It would have ended by
   itself on 31 December 2026. The audit no longer reports that weakness
   (GHSA-fc5q-39xc-vjpf): since CI run 232 the check itself said "allowed
   but no longer found; remove it". Without the entry the audit passes, here
   and on GitHub (CI runs 234 to 239): nothing in what visitors get, one
   notice of low seriousness (minimatch) in the development tools.
   picomatch itself is the version it was, 4.0.7. **Why the notice is gone
   is UNKNOWN:** the list of weaknesses changed, not MarkX.

### Why four parts

Measured on GitHub on 22 December 2026 (CI run 234): the tests need 27.4
minutes when their times are added up, and no single file more than 78
seconds. Dealt out by the measured times:

| Parts | Each part's tests | On a machine a quarter slower |
| --- | --- | --- |
| 2 | 13.7 minutes | 17.3 minutes: over half of the limit |
| 3 | 9.1 minutes | 11.5 minutes |
| **4** | **6.9 minutes** | **8.6 minutes** |
| 5 | 5.5 minutes | 6.9 minutes |

Each part needs about 45 seconds more to start its machine and services.
With four, a part stays under half of the limit (15 minutes) even on the
slow machines, and the tests can grow by about two thirds before a part on
a slow machine reaches that half. Three would leave little room for part 4.
More than four would not make a run faster: the longest job of a run is the
production rehearsal (11 to 14 minutes), not the tests.

### Times and numbers, before and after

| | Before (CI run 232) | After (CI run 235, pull request #33, `6f80642`) |
| --- | --- | --- |
| The tests | one job, 23 minutes 54 seconds | four parts at the same time: 7.8, 5.0, 8.1 and 7.7 minutes |
| The longest job with tests in it | 25 minutes 34 seconds (stopped at 30 in run 233) | 8 minutes 55 seconds |
| The API job's other steps | in the same job | 1 minute 43 seconds |
| The guard | none | 24 seconds |
| The whole run, start to "CI result" | 25 minutes 57 seconds | 11 minutes 46 seconds |
| Tests | 2,966: 2,963 passed, 3 skipped | 3,009: 3,006 passed, 3 skipped |

The 3,009 are the 2,966 of before, with the same result (2,963 passed and
the same 3 skipped), and 43 new ones of this change. The three skipped need
to be the machine's administrator, which GitHub's machines are not for the
tests; the production rehearsal covers that. The parts differ in time
because GitHub's machines differ: part 2 had a fast one.

### Proved on a trial pull request (#32, closed without merging)

- **A failing test in a part makes "CI result" fail** (CI run 236): one new
  test file, listed nowhere, with a test that fails. It joined part 3 by
  itself; part 3 failed; the guard passed, since all 3,010 tests ran exactly
  once; "CI result" failed. Run again with "Re-run failed jobs", only part 3
  ran again, in 6 minutes 27 seconds; the guard ran again, found all four
  records and passed; "CI result" failed again.
- **A test left out makes the guard fail** (CI run 237): a mistake
  planted on purpose in the helper left one test,
  `tests/unit/test_money.py::test_formats_negative_amounts`, out of every
  part, and no part said so. All four parts passed. The guard failed: it
  said that one test of the full list ran in no part, and named it. "CI
  result" failed.
- **A part that GitHub stops at its limit makes the guard and "CI result"
  fail** (CI run 238): one new test file, listed nowhere, with a test that
  never ends. It joined part 3 by itself. GitHub stopped part 3 at 30
  minutes, as it had stopped the one job in CI run 233. The other three
  parts passed, in 5.7 to 7.7 minutes. The guard failed: it said that part
  3 did not run to its end and left no record, and that 802 tests of the
  full list ran in no part, and named the first of them. "CI result"
  failed. Unlike in run 233, the results of the other 2,208 tests were
  there to read (2,206 passed, 2 skipped).
- The first trial run (CI run 234) measured the timings. One new test
  failed in it as expected, because the timings did not exist yet, and
  "CI result" failed with it.

### PROVISIONAL values, four (THE FOUNDER MAY CONFIRM OR CHANGE THEM)

| Id | Value | Why |
| --- | --- | --- |
| P-125-1 | **Four parts** | See "Why four parts". One line of the workflow changes it: the list under `part` |
| P-125-2 | **The guard warns, and does not fail, when a part's tests need more than half of the limit (15 minutes)** | A slow machine should not fail a correct change; the warning says to measure the timings again or to add a part, long before the limit is near |
| P-125-3 | **What each part wrote down is kept 30 days** on GitHub | As long as the recovery drill's report; enough to measure the timings again |
| P-125-4 | **The guard's own time limit is 10 minutes** | It needs about half a minute |

### Checked

- **New:** `apps/api/tests/unit/test_d125_tests_in_parts.py`, 43 tests. They
  check the rule that deals the files out; they give the guard a test left
  out, a test that ran twice, a part that left no record or gave up, and a
  part that saw another list; they run pytest itself in parts on a small
  suite of its own and the guard on what was written down; they check that
  the parts have the API job's services, settings, preparation, command and
  limit; and they run the last job's own script with every result a part
  can have. **No existing test was changed, removed or skipped.**
- **On GitHub:** CI runs 234 to 238, above. Every other job passed in each
  of them: the API job with both recovery drills, the web app, security,
  containers and the production rehearsal. CI run 239, pull request #33
  with this record in it (`6049de2`), passed whole in 12 minutes 1 second:
  the parts' tests took 5.7, 7.1, 7.3 and 7.5 minutes, and the guard
  counted 3,009 tests, 3,006 passed and 3 skipped. The browser journeys
  passed on the pull request both times (runs 111 and 115).
- **Here,** on PostgreSQL 17.12 and MinIO from CI's own images, four parts
  at the same time, each with its own database and MinIO: 3,009 tests,
  dealt out two different ways: every test ran exactly once both times.
  The first time one new test failed as it should, because the timings did
  not exist yet; the second time one older test failed by bad luck (below)
  and passed when run again. None is skipped here, because this computer
  runs the tests as its administrator.
- `ruff check`, `ruff format --check` (340 files), `infra/check-image-pins.sh`
  and the npm audit pass here. The helper itself also passes `ruff` and
  `mypy --strict`.

### What remains, and what is not known

- **The timings grow old** as tests are added. Nothing breaks: a part only
  takes longer than the others, and the guard warns when one passes 15
  minutes. To measure again, download the four records of any run
  (`api-tests-part-1` to `-4`) into a folder and, in `apps/api`, run
  `uv run python ../../.github/scripts/api_test_parts.py timings --records FOLDER --measured "CI run N, DATE"`.
- **To run one part on a laptop:** in `apps/api`,
  `PYTHONPATH=../../.github/scripts uv run pytest -q -p no:cacheprovider -p api_test_parts --part 2/4`.
  `uv run pytest` alone still runs everything in one go, as before.
- **A new test file can move other files to another part.** A file runs
  whole and in its usual order, but beside other files than before. A test
  that passes only because another file ran before it would show itself
  then. None was found: the files were dealt out three different ways here
  and on GitHub, and no test failed for that reason.
- **Three older tests can fail by bad luck, and were not changed.** Two are
  named under D-121 and D-122. The third was found here:
  `tests/api/test_performance.py`,
  `test_the_weekly_message_goes_once_to_every_trading_store`, fails about
  once in 3,500 runs, when an identifier made by chance holds the digits
  `0911` that the test takes for a phone number (the status document has
  the details). Making it sure would change an existing test, so it waits
  for the founder's approval. When one of the three fails, "Re-run failed
  jobs" on GitHub now runs only its part again, about 7 minutes, then the
  guard and "CI result".
  **All three were made sure on 23 December 2026 (D-126).**
- **One browser journey failed once on the trial pull request, and was not
  touched** (Browser journeys run 113): "Browsing" stopped with "the
  keyboard does not open the panel", at the filters panel on a tablet
  (`apps/web/e2e/browsing.mjs`). The commit under it changed only the
  helper of this change, which no journey reads, and the same journey
  passed on the same website in the six other runs of that day (runs 109
  to 112, 114 and 115). Why it failed that once is UNKNOWN: it was not
  looked into, because the website and its journeys were another session's
  to change. This change does not touch the journeys: they are one job as
  before, about 12 minutes.
- **How fast GitHub's machines will be is UNKNOWN.** On 22 December they
  differed by a quarter within one hour.
- GitHub prints a notice that `actions/checkout@v4`,
  `actions/upload-artifact@v4`, `astral-sh/setup-uv@v6` and, new here,
  `actions/download-artifact@v4` are built for an older Node.js and are run
  on a newer one. It printed it before this change for the first three;
  nothing fails. Not touched here.

**Where:** `.github/workflows/ci.yml`; `.github/scripts/api_test_parts.py`
and `api-test-timings.json`; `.github/security/npm-audit-allowlist.json`;
`apps/api/tests/unit/test_d125_tests_in_parts.py`.

## D-126 The checks tell the truth: three API tests no longer fail by bad luck, the journeys measure a page's width rightly and wait for its title

**Engineering decision at the founder's request, 23 December 2026:** part 1
of the founder's three-part request of 22 December 2026. Branch
`claude/gifted-keller-ydh0rc`, from `main` at `ef363b2` (the merge of pull
request #34, D-124) with the complete history; pull request #36.
**Follows** D-121, D-122 and D-125, which each named a test that can fail by
bad luck and left it alone, and D-124, which named the journeys' width
measure and the title. **Only tests and the tools of the tests changed:
nothing under `apps/api/markx`, no page, no rule of MarkX, no table. No
migration. Nothing deployed; no account, no paid resource, no money.** The
founder approved changing the existing tests named here; none is removed,
and each checks at least as much as before. No PROVISIONAL value and no new
question.

### 1. The two simultaneous orders (`tests/db/test_buyer_limit_contention.py`)

**What the test is for:** a buyer has two open orders and may have three;
two more orders, sent at the same moment, must give exactly one.

**Why it failed by bad luck.** The two orders are not alike: the first buys
from the shop Beta only, the second from Beta and Alpha, and puts Alpha's
item into the cart on its way. Both need the cart, and whichever gets it
first decides everything; the limit never comes into it, because the cart is
empty or changed for the one that comes second. The test listed the refusals
it accepted for the loser, and one was missing: when the order for Beta alone
gets the cart first, it buys Beta's item, and the second order then names a
way of delivery for Beta, a shop that is no longer in its cart. The API
refuses that with `delivery_choice_unknown`, rightly, and the test stopped.

**What changed.**

- `test_two_simultaneous_orders_cannot_pass_the_open_order_limit_together`
  keeps its name and its five rounds. It accepts the missing refusal, and it
  no longer stops at a list: it checks that the refusal fits what really
  happened. When the order for Beta alone was made, the other must have been
  refused for a shop that is not in the cart, and name Beta; Alpha's item
  must still be in the cart, and none of Alpha's stock held. When the order
  for both shops was made, the other must not have been refused for an
  unknown shop, a refusal for a missing choice must name Alpha, the order
  holds both items and the cart is empty. Either way: three open orders, the
  limit still three, the stock right, and a fourth order is refused with
  `too_many_open_orders` and holds nothing. So the limit itself is now
  tested in the same test, which it was not before.
- `test_whichever_order_reaches_the_cart_first_the_other_is_refused_for_what_happened`
  is new. It plays the three possible orders of events on purpose, one after
  the other instead of at the same moment, and checks each refusal:
  `delivery_choice_unknown`, `delivery_choice_missing`, `cart_empty`.

**Proof.** With the unlucky order of events played on purpose, the old list
failed 20 of 20 times. The other two racing tests of that file (the limit for
one offer and for one shop) were read line by line: both orders in them are
alike, so nothing of the kind can happen there, and they were not touched.

### 2. The forged dump (`tests/storage/test_backup_trust.py`)

**What the test is for:** a backup that was tampered with must not be able
to run a program on the machine that restores it. The test makes such a
backup: it holds a command that tells the database to start a program.

**Why it failed by bad luck.** The planted program was `true`, which ends at
once without reading. The database writes one line to the program it
started; when the program is gone before that, the database reports a
broken pipe and the command fails. The test restores the backup twice: once
the safe way, where the command must be refused, and once with full rights,
to show that the backup really is dangerous. The second restore then failed
for the broken pipe, not for the reason under test.

**What changed.** The planted program is now `cat` that adds to a file with a
name made by chance, on the database's own machine. `cat` reads what it is
given, so the pipe cannot break. And the file shows what really happened, which the
test could not see before: **it must not exist** after the backup is made,
after the safe restore of MarkX and after the safe restore by hand, and **it
must exist, with the one line in it,** after the restore with full rights:
the program ran, once.
The test removes the file at its end, also when it fails. Every older check
of the test is still there.

**Proof.** The single command, 3,000 times on a quiet machine: `true` failed
once, `cat` never. With the machine kept busy by eight such loops at once:
`true` failed 5,245 of 24,000 times, `cat` 0 of 24,000. The whole test, old
and new side by side with the machine kept busy: the old one failed 9 of 80
times, the repaired one passed 160 of 160, and 160 of 160 again in its last
wording (after the review, `cat >>` for `cat >`).

### 3. The weekly message (`tests/api/test_performance.py`)

**What the test is for:** the weekly message to a shop must hold no phone
number.

**Why it failed by bad luck.** Its last line looked for the digits `0911`
in everything the message carries, and that includes two identifiers made
by chance (the shop's and the report's). About one identifier in 7,000 holds
those digits, so the test failed about once in 3,500 runs with no phone
number there.

**What changed.** The two identifiers are compared with the ones the message
must carry, exactly, and are then left out of the search: an identifier that
is the right one cannot be a phone number. Everything else the message
carries is searched as before for `0911`, and now also for every phone number
that is in the database at that moment (the staff member's and both owners'),
each written four ways: `+251…`, `251…`, `0…` and the bare nine digits. So
the search is wider than it was. Two new tests:
`test_the_weekly_message_is_judged_the_same_when_its_identifiers_hold_0911`
makes every identifier hold `0911` and runs the whole test again, and
`test_the_weekly_message_check_finds_a_phone_number_wherever_it_stands`
plants a number in ten ways and expects the check to find each.

**A second way to fail by bad luck, found by the review of this change.** The
test made its orders, about two seconds of work, and then read the clock that
chooses the week. If Monday 00:00 in Addis Ababa came in between, the week it
reported had none of them. The test now lets a Monday that is less than a
minute away begin first (`_until_the_week_has_turned`), and
`test_the_weekly_message_test_waits_for_a_monday_that_is_about_to_begin`
checks that wait at seven moments around a Monday.

**Proof.** With identifiers that hold `0911`, the old last line failed 20 of
20 times. With the test's clock moved past the coming Monday, the test without
the wait stopped with "(0, 0) == (3, 1)" (the reviewer's own run).

### 4. The browser journeys (`apps/web/e2e`)

- **`admin-queues.mjs` made a key that was too short.** The key of its
  order was `adminqueues` and the run's number, which is the clock's last
  six digits without leading zeros. The API takes a key of 16 to 64
  characters, and a number under 10,000 gives fewer: one run in a hundred
  (10,000 of the 1,000,000 numbers). The number is now always written with
  six digits: 17 characters.
- **The accessibility check waits for the title.** Next.js makes a page's
  title anew each time the page is read again, as after every action, and
  for a third of a second there may be none (D-124). The journeys of the new
  design wait for it; the older ones did not, and a check that looked just
  then failed with `document-title`. `checkAccessibility` in `a11y.mjs`,
  which every journey uses, now waits itself: ten seconds at most, and then
  it looks whatever it found. A page whose title is missing for good still
  fails, in axe's own words, ten seconds later. The review found that a title
  could still go in the tenth of a second between the wait and the look, so
  when the look finds no title the check waits for it once more, in what is
  left of the ten seconds, and looks again; only the title is judged by that
  second look, and all else the first one found stays.
- **Fourteen journeys measured a page's width against `window.innerWidth`.**
  On a phone as Playwright emulates it, that number grows with a page that
  is too wide, so the difference is always 0 and nothing is ever found. Of
  the fourteen, three open such a phone (`side-menu`, `email-account`,
  `email-links`); the other eleven open a plain window 360 px wide, where
  the old measure did see a wide page. All fourteen now compare with
  `document.documentElement.clientWidth`, the width the page has to stand
  in, exactly as `fits()` in `e2e/phone.mjs` does.
- **No page was too wide.** With the right measure every journey passed:
  here with GitHub's wider font (DejaVu Sans), and on GitHub (Browser
  journeys run 121). So no page had to be repaired.
- **`apps/web/src/lib/journeys.test.ts` is new** and keeps this so: no
  journey may measure against `window.innerWidth` again; at least seventeen
  measure the right way; the key of admin-queues fits the API's rule (read
  from `apps/api/markx/orders/schemas.py`) for every length of the run's
  number; the accessibility check waits for a title that comes late, looks
  once more when it went in between, waits ten seconds at most in all, throws
  away nothing else it found, and still fails a page that never has a title.
  On the journeys as they were on `main`, seven of its eight tests fail; the
  eighth, the page without a title, is there so that the check stays strict.

**Proof in a real browser.** A page of the site made 156 px too wide on
purpose: on an emulated phone the old measure says 0 px and the new one 156
px; in a plain window both say 156 px. Four pages of the site with the title
taken away for a third of a second, judged at that moment: the old check
failed 100 of 100 times, the new one passed 100 of 100; with the title gone
for good, the new check failed 4 of 4. With the title taken away after the
wait had seen it, at four moments and with axe already in the page or not,
the last check passed 24 of 24 and the one without the second look failed
each time (the reviewer's own runs). Next.js itself did not leave the title
out here in 80 pages read again on this session's computer, so the moment was
made by hand.

### 5. How often each repaired check ran

On this session's computer, PostgreSQL 17.12 and MinIO from CI's own images.
Of the API's tests every run passed.

| Check | Ran | Passed |
| --- | --- | --- |
| The two simultaneous orders (each run is one race) | 548 | 548 |
| The three orders of events, played on purpose | 300 (100 each) | 300 |
| The weekly message, as it was (100 of them with the wait for a Monday) | 200 | 200 |
| The weekly message with identifiers that hold `0911` | 200 | 200 |
| The weekly message check finds a planted phone number | 100 | 100 |
| The forged dump, with the machine kept busy (160 of them in its last wording) | 320 | 320 |
| The title wait, in a real browser | 100 | 100 |
| admin-queues' key | every one of the 1,000,000 run numbers, by calculation | all |
| The 14 journeys with the new measure, admin-queues among them (`telegram-connection` twice each time: Telegram off and on) | 94 in all, each at least 6 times | 91; three runs of `shop-screens` stopped at something else |

In all 548 races the order for both shops was made and the other was
refused; the unlucky order of events did not come by chance here, which is
why it is also played on purpose. No run of a journey failed for a width, a
title or a key. The three that stopped: twice the journey through the shop's
screens did not wait for a photo ("What remains"), and once MarkX itself
refused an eleventh report within an hour from one address, which these
repeats had used up.

### 6. The existing tests that were changed

All were named in the founder's request. None is removed.

| Test or check | What changed | Why |
| --- | --- | --- |
| `test_two_simultaneous_orders_cannot_pass_the_open_order_limit_together` | One more refusal accepted; the refusal must now fit what happened; the cart, the stock and a fourth order are checked too | It failed by bad luck (section 1) |
| `test_a_forged_dump_cannot_run_a_program_on_the_recovery_machine` and its helper `_forged_set` | The planted program is `cat` that adds to a file, not `true`; four new checks of that file | It failed by bad luck (section 2) |
| `test_the_weekly_message_goes_once_to_every_trading_store` | Its last line: the two identifiers are compared exactly and left out of the search, and the search is wider. Its first line: a Monday that is about to begin begins first | It failed by bad luck (section 3) |
| `e2e/admin-queues.mjs` | The order's key has six digits | The key was too short one run in a hundred |
| `e2e/a11y.mjs` | Waits for the title before it looks, and looks once more when it was gone | It could look while there was none |
| Fourteen journeys: `admin-queues`, `digital-download`, `email-account`, `email-links`, `guest-checkout`, `invitation-link`, `own-listing`, `seller-dashboard`, `setup-and-account`, `shop-screens`, `side-menu`, `telegram-choice`, `telegram-connection`, `telegram-sign-in` | One line each: the width is measured against `document.documentElement.clientWidth` | The old measure saw nothing on an emulated phone |

**New tests that also pass on the old code,** by the letter of "new tests
must fail on the old code": two of the three orders of events of section 1
(`delivery_choice_missing` and `cart_empty` were on the old list too), and
the page whose title is missing for good. They keep the checks from getting
weaker. Every other new test fails on the old code.

### 7. The independent review

One, of the whole change, and then one check of its fixes. It found no test
that checks less than before and nothing wrong for buyers, shops, money,
stock, privacy, sign-in or accessibility. Its two findings that mattered are
fixed (the title going between the wait and the look; the Monday), and the
check of the fixes closed both. Its smaller wishes, not done: name the one
true refusal for each branch of the race of two orders instead of a list
(two on it cannot happen there); a shorter wait for the title than the ten
seconds; `journeys.test.ts` reading only the journeys that are in the
repository, not a scratch file left beside them; a test that the weekly test
really calls its wait.

### What remains

- **One browser journey failed once on 22 December for a reason not known**
  (D-125, "Browsing": "the keyboard does not open the panel"). It was not
  among the checks named in the request and was not touched. That failure
  did not come back; another did, once: in one of five runs here the same
  journey did not see the total within 30 seconds of choosing an
  area, though the API had answered everything at once. That step, 60 more
  times by itself, passed every time. Why is UNKNOWN.
- (Repaired on 23 December 2026: D-132, section 4.) **The journey through the
  shop's screens can fail by bad luck, and that check was not changed** (it was not among those named). After loading a
  page again it looks at once whether the shop's own photo of a problem is
  there, and the page loads pictures lazily, so the photo may still be on
  its way ("the shop cannot see its own photo"). It happened in two of the
  nine runs counted here, and in one more that was stopped for the review's
  fixes; never on GitHub in this session. When it does, running the job again
  is enough; waiting for the photo would mend it.
- The journeys still run only in Chromium. Whether Safari and Firefox show
  a page wider than the screen is UNKNOWN, as before.
- Next.js leaving the title out could not be made to happen on this
  session's computer (80 pages read again, none without a title). That it
  happens on GitHub's slower machines is D-124's finding; the wait is the
  same one the journeys of the new design have used since then.

**Where:** `apps/api/tests/db/test_buyer_limit_contention.py`,
`apps/api/tests/storage/test_backup_trust.py`,
`apps/api/tests/api/test_performance.py`; `apps/web/e2e/a11y.mjs`,
`apps/web/e2e/admin-queues.mjs` and the thirteen other journeys named
above; `apps/web/src/lib/journeys.test.ts`.

## D-127 Nobody joins a team by a typed phone number: a link for one role, the person's own acceptance, the maker's confirmation (F-37, option a)

**Decided by the founder: F-37, option (a), in the request of 22 December
2026; built on 23 December 2026** as part 2 of that request. Branch
`claude/gifted-keller-ydh0rc-part2`, from `main` at `c8b13e7` (the merge of
pull request #36, D-126) with the complete history; pull request #37.
**Changes** D-024 (a shop adds a team member by phone number), D-065 (a super
administrator makes a staff account from one) and what D-121 left open.
**Follows** D-119 (one account for everyone), D-101 (staff sign in with
Telegram first), D-122 (what stands after the "#" of a link never reaches a
server) and D-124 (the way back after a tap on the wrong person). One
migration (`0036`, one new table and two new columns; no row is changed or
deleted). **Nothing deployed; no account, no paid resource, no money.** Ten
PROVISIONAL values, P-127-1 to P-127-10, and no new question.

### 1. What happens now

1. A shop's owner or manager presses "Make an invitation link" on the Team
   page; a super administrator does so on the Staff accounts page, after
   choosing a role. **No phone number is typed, and no account is made.** The
   link is shown once, to be given to the person.
2. The person opens it. Whoever is not signed in is asked to sign in or to
   make an account, and comes back to the invitation. They see who invites
   them by name, to which team and for which role, and what the inviter will
   see of them. **They accept or decline.**
3. **Accepting adds nothing.** The one who made the link gets a message, sees
   who accepted, and confirms with one tap, or ends the invitation. **Only
   then** can the person see or do anything. The maker sees the name and the
   number. **An account made with an email address has no number, and while
   nobody has confirmed the address nothing but a name stands for the person,
   which anyone can type:** the page then says that MarkX cannot say who this
   is, and to ask the person before confirming. That is the ordinary case as
   long as the server sends no email (D-122).

A link is for one person: once somebody has accepted or declined it, it works
for nobody else. It ends 72 hours after it was made, confirmation included. Its
maker can cancel it at any time before the confirmation. A link that was used,
declined, cancelled, is too old or never was gets one answer, which does not
say why.

### 2. The rules, and the PROVISIONAL values

(The ten values were accepted by the founder as they are on 23 December 2026: D-130.)

| Id | Value | Why |
| --- | --- | --- |
| P-127-1 | The link alone is not enough: until its maker confirms, the person who accepted can see and do nothing | The founder's own safe default: a link can be sent on, or end in the wrong hands |
| P-127-2 | A link, its acceptance and its confirmation all end 72 hours after it was made (`auth.invitation_link_hours`, the setting of D-121; 1 to 336) | One time to explain, for both kinds of link |
| P-127-3 | Only its maker confirms a link; anyone who may invite to that team may cancel it | Only the maker knows whom they gave it to; stopping something is always safe |
| P-127-4 | One person may look at, accept or decline links 60 times an hour | A link cannot be guessed (256 random bits); this only stops one account from trying by the thousand |
| P-127-5 | Whoever took somebody off a shop's team can put them back with one tap for 10 minutes, with the role they had. Not somebody who left by themselves, and nobody else can | D-124's way back typed the number again; the seat is now switched on again instead |
| P-127-6 | An open link holds a place in a shop's team | Otherwise a shop could hand out more links than it has places, and the last person to accept would be refused |
| P-127-7 | An invitation is deleted 30 days after it ended, as the links of D-121; who invited whom stays in the audit log | The privacy rule for one-time links (H.2) |
| P-127-8 | The maker, and nobody else, sees of the person: the name; for a shop the whole number, for staff its last four digits (as the two lists show them); an email address only if it is confirmed. The person is told before accepting. The others who manage the team see that somebody accepted. Both sides have a name: whoever makes a link or accepts one gives theirs when their account has none | The maker has to recognise the person, and the person has to see who invites them; an address nobody confirmed proves nothing |
| P-127-9 | An invitation to MarkX's staff is accepted only by someone who signed in with Telegram (or an SMS code while SMS is on), at most 30 minutes before they set up their authenticator and at most 60 before they accept | The staff step is taken only from such a session (D-101, D-119). A sign-in lasts for months: a phone left lying about must not be enough to choose a staff password, as it is not for an ordinary one (P-119-11) |
| P-127-10 | The open links of somebody who leaves a team, is taken off it, or stops being a super administrator end at once | Nobody could confirm them any more, and in a shop each would hold a place |

**Unchanged:** who may invite (a shop's owner and manager; a super
administrator), the one role a shop can give today (manager), the number of
places, the rule that only an approved shop has a team (P-121-12), 20 links an
hour for a shop and for a person, the authenticator for staff, the audit log,
and F-36: a number never connects Telegram to an account.

### 3. MarkX's staff

A member of staff signs in with a password and an authenticator app (blueprint
C.5). Until now the super administrator chose the password and read out the
authenticator secret. **Now the person chooses both while accepting, and nobody
else at MarkX ever sees them:** the page shows them their own secret once, and
accepting needs a code from it. Until the confirmation the password (hashed)
and the secret (encrypted) wait on the invitation; the confirmation moves them
to the staff account, and they are removed when the invitation is declined,
taken back or cancelled (a database rule too). When its time runs out nobody
can use them any more, and the worker's daily job removes them and tells the
person that they were not confirmed. The code that proved the authenticator is
not taken a second time.

**The first staff account is still made by hand on the server**
(`docs/DEPLOYMENT.md`, "After the launch").

### 4. What the pages no longer offer

The API now says what it would refuse (`GET /seller/{id}/invitations`), and the
Team page offers nothing else: the roles that can be given today (one: it is
said, not asked), a link only while a place is free, and for a shop that is not
approved, an individual seller or a full team the reason instead of a button.
When something is refused all the same, because somebody was faster or the
answer to an earlier tap was lost with the connection, the page is read again
and shows how it stands.

### 5. What is stored, and who can read it

- **`team_invitations`**: the kind of team, the shop, the role, who made it, a
  keyed hash of the link's token (never the token), when it ends, who accepted
  and when, how it ended. The database itself refuses an owner's role, a
  person who accepts their own link, an accepted link without a person, and a
  staff password on anything but an accepted staff link. Its read-only role
  may not read the table, as it may not read the staff accounts.
- **`seller_members.removed_at` and `removed_by_user_id`**: for the way back.
- The shop's row is locked first, then the invitation's, as everywhere; what
  the inviter may do is checked again once the row is held. Among MarkX's
  staff the staff table's lock stands in the shop's place, in the same way.

**Everyone who was a member of a team or of staff stays.** Nothing was deleted.
The two routes that made accounts from a typed number are gone
(`POST /seller/{id}/members`, `POST /admin/staff`). The Telegram links of D-121
stay, only for the accounts that were made from a number before this.

### 6. How a number held by an unused account can be freed

Accounts made from a typed number that nobody ever signed in to still exist
where a shop or an administrator made them before this change. No new ones are
made. **How many there are on the live server is UNKNOWN:** nothing was run
there; `docs/DEPLOYMENT.md` ("After the launch") has a question for the
database that counts them. Two ways:

1. **The person takes the account.** While they are in the team, whoever added
   them makes the older link on the Team page (or the Staff accounts page), and
   the person opens it in Telegram and shares that number. Nothing is deleted.
2. **By hand on the server, with the founder's written approval for that one
   number.** An account must have a number or an email address, so the number
   cannot simply be taken off: the unused account itself has to go, with what
   hangs on it (its team seat, the notices it was sent, its old links). There is
   no tool for it, on purpose (F-24).

Until then the number's real holder can still register with an email address;
only "Create a new account" with Telegram is refused (P-121-8).

### 7. The existing tests that were changed

The request allows it for tests and helpers that add a person by number. None
is removed without a test of the new rule in its place.

| Where | What changed |
| --- | --- |
| `tests/factories.py` | New helpers for the only way into a team (`join_team`, `join_staff`; both sides give a name), and one that makes what D-121's links are for: a member as before this change (`add_to_team_by_number`) |
| `test_seller_team.py` | `_add_manager` and five tests join by a link. "The owner adds a manager by phone number" is now "… lets a manager in by an invitation link", with the same checks and more |
| `test_d121_number_never_connects_telegram.py` | The members and staff its links are for are made directly in the database, since no route makes them any more. "A shop not approved adds nobody", "a shop closed while an addition waits adds nobody" and "someone with an email account keeps one account" test the same three things of a link |
| `test_seller_isolation.py` | Another shop now also attacks the four new routes and an invitation somebody has accepted; the shop's state it compares includes its invitations |
| `test_admin_tools.py`, `test_staff_conflict.py`, `test_checkout.py`, `test_offers.py`, `test_seller_documents.py`, `test_d119_email_sign_in.py`, `test_d119_review_fixes.py`, `test_telegram_linking.py`, `test_telegram_recycled_number.py` | The person they need in a team joins by a link (the last one: is there as before this change). Their own checks are as they were |
| `test_phone_digits.py`, `test_phone_digit_limits.py` | "Add a team member / make a staff account with other digits": no number is typed there any more. They now check the staff account made by hand, and that somebody who signs in with any digits is the same member |
| `apps/web`: `account-and-seller-pages.test.ts`, `invitation-link.test.ts`, `notifications.test.ts` | "Say before a member is added which role can be given" is now "offer only what would not be refused"; the words about typing a number are the new words; four new messages |
| Journeys `invitation-link`, `admin-queues`, `account-and-seller-centre`, `lost-and-changed`, `seller-dashboard` | They let people in by a link. The last one chose the role "orders" on the Team page and read that it is refused; now it checks that the page does not offer it, and that the page still says the refusal when it is asked for all the same. `page-weight` and `every-page-a11y` look at one page more |

**The scan for secrets has one written exception more, and is as strict as
before.** On the pull request's first run it stopped at a made-up token in one
of the new unit tests (`0123456789abcdef`, four times over). That was no
secret. The line has another value now, but the scan reads the whole history,
the commit was on GitHub already, and history is not rewritten without the
founder's written approval. So `.gitleaks.toml` names that one line: this
value, in this file, in this commit (`97b4420`), all three together. A commit
never changes, so nothing else can ever pass there. Tried with the scan's own
program (8.28.0): with the exception the old commit passes; the same value in
another file, the same value in the same file in another commit, and another
value in the same file are all still found.

### 8. New tests

- `tests/api/test_d127_team_invitations.py` (46 tests, 57 runs): the old routes
  make nobody any more; the whole way into a shop's team and into MarkX's
  staff; one person for one link and one answer for every dead one; 72 hours;
  cancelling, declining, taking back; who may confirm, cancel or see; the
  places; the roles; the shop that is closed, not approved or an individual
  seller; the way back and its limits; the links of a manager or an
  administrator who stops being one, and what a manager's request still does
  when they are taken off the team while it waits (nothing; that order of
  events is made on purpose), and the same for an administrator who is
  switched off; what a future member of staff chose never outlives the
  invitation; the names of both sides; who sees whom; how long ago a future
  member of staff may have signed in; the limits, each by itself; a blocked
  account; what is told and kept when the time runs out; D-121's links for
  the accounts made before.
- `tests/db/test_team_invitation_contention.py` (9 tests, 50 runs): two links
  for the last place, two people with one link, a confirmation and a
  cancellation, a confirmation and an acceptance taken back, a confirmation
  pressed twice, an acceptance and a cancellation, two confirmations for one
  place, two administrators who confirm one person, and a manager taken off
  the team while their own request waits, each at the same moment, five times.
  With the lock on the shop's row taken out of a scratch copy 15 of the 50
  fail; with the locks on the invitation taken out, 15 others.
- `tests/db/test_team_invitation_rules.py` (6 tests, 25 runs): the database
  refuses every invitation that cannot be, and its read-only role cannot read
  them.
- `apps/web`: `invited.test.ts`, `team-words.test.ts`, and more in
  `account-and-seller-pages.test.ts` and `notifications.test.ts` (722 tests in
  all, 711 before).
- The journey `e2e/team-invitation.mjs`, a step of its own on GitHub: both
  teams from the first tap to the last, on a phone and on a computer, in
  English and Amharic, answers that are lost on the way, an acceptance that is
  taken back while the other page still offers to confirm it, somebody who is
  only a name, a sign-in that was too long ago, what is read out and how often,
  and the keyboard's place; with the accessibility and the width checked 22
  times on the way.

All of them fail on the code before D-127, which has no such routes, table or
pages.

**Page weight.** The Staff accounts page was over the limit before this change
already (216 KB before images, the limit is 210); it is 196 KB now. A shop's
Team page went from 201 to 185 KB, and an invitation weighs 191. The three send
only their own words, held to the API's code by `team-words.test.ts`. Checkout
was not touched.

### 9. What the independent review found, and what was done

No way into a team or onto MarkX's staff without both the acceptance and the
confirmation. Repaired: the maker was asked "Is this the person you invited?"
about somebody who was nothing but a typed name, and was not told so; after an
acceptance whose answer was lost, the page called the link dead; by keyboard
"Set up my authenticator app" ended on "Decline"; the Team page was not read
again after a refusal and contradicted itself; everybody who manages a shop saw
who had accepted, though the person was told that only the inviter does; a
sign-in of months ago was enough to choose a staff password; the person who
invites often had no name; the name was asked for only by the page; the way
back opened to an account that had been blocked; a request to invite staff was
not asked again after its maker was switched off; nobody told the person who
waited when the time ran out. Twelve rules had no test that noticed when they
were taken out; now each has (tried by taking out one after another in a
scratch copy: two are guarded twice, and noticed once both guards are gone).
Two tests of the limits could fail when the hour turned while they ran, and
wait for the next one now.

**The one check of these repairs** found them right, and no new way in, no
deadlock and no loop (56 races of its own). Four small things were left, and
are mended: a name of nothing but spaces read "Something went wrong" instead of
"Enter your name."; "No connection" stayed beside the good news after a lost
acceptance; when the page changed after a refusal nothing was read out to
somebody who listens, and the keyboard was nowhere; and "This invitation has
ended" was read out twice. The journey checks each of them, and fails without
the repair.

**Smaller wishes, not done:** a question before "Cancel this invitation" and
"No, end the invitation"; "Put back" again after the Team page is loaded again
(the API would allow it for the rest of the ten minutes); a message to the
maker when somebody declines or takes an acceptance back; plainer words for
somebody who is signed in to the staff area in another tab, or whose staff
account was switched off; the name of an authenticator app for people who have
none.

### 10. What remains

- **The Amharic words were written by the engineer.** A native speaker's
  review: UNKNOWN, as for every Amharic text.
- **Before SMS is ever switched on:** a code sent to a number signs in to the
  account that has it (P-121-11), an unused one made from a typed number too.
  SMS is off (D-101).
- An invitation to staff cannot be accepted by somebody who has only an email
  address and a password, until they connect Telegram and sign in with it. The
  page says how.
- Whether a shop will ever give the roles "catalogue", "orders" and "finance"
  is as open as before (Release 2); the links are ready for them.

**Where:** `apps/api/markx/teams/` (new), `markx/sellers/service.py` and
`router.py`, `markx/admin/service.py` and `router.py`, `markx/ops/retention.py`,
`migrations/versions/20261223_0900_nobody_joins_a_team_by_a_typed_number.py`;
`apps/web/src/app/[lang]/(shop)/invitation/page.tsx`,
`components/Invited.tsx`, `components/TeamInvitations.tsx`,
`components/seller/TeamList.tsx`, `lib/invited.ts`, `lib/team-words.ts`;
`apps/web/e2e/team-invitation.mjs`; pictures:
`docs/design/screenshots/teams.md`.

## D-128 Seven small repairs: an address that is corrected, things that arrive once, a decision that shows, an application that says what is missing, a guest's link, a word on one line, a light health check (the founder's request of 22 December 2026, part 3)

**Asked for by the founder in the request of 22 December 2026; built on
23 December 2026** as part 3 of that request. Branch
`claude/gifted-keller-ydh0rc-part3`, from `main` at `d469f7e` (the merge
of pull request #37, D-127) with the complete history; pull request #38.
**Decided by the founder: F-38, option (b)** (an address that is not confirmed
yet can be corrected; the rest of F-38 waits for the domain). **Follows** D-122
(links by email, their limits and their equal answers), D-100 and D.10 (an order
is placed once), D-108 (a guest's link), D-124 ("What remains") and D-091 (the
worker's sign of life). One migration (`0037`: five new columns, all of which may
stay empty; no row is changed or deleted). **Nothing deployed; no account, no
paid resource, no money.** Three PROVISIONAL values, P-128-1 to P-128-3, and no
new question. No existing test was changed.

### 1. An email address that is not confirmed yet can be corrected

On the account page, under "How you sign in": "Is this address wrong? Correct
it". It needs the password; wrong ones pause this sign-in only, and all tries
count together with those of changing the password and of adding an address (10
an hour). **The new address waits beside the old one until the link
that goes to it is opened,** signed in to the account; then it is the account's
address, confirmed at once. Until then the person signs in with the old one; the
email says so, without naming it, and so does the page of the link where nobody
is signed in.

That is so for two reasons. A second mistake locks nobody out. And **the
answer is the same whether or not another account has the new address** (the
founder's rule of D-122): if the address changed at once, one that is taken would
have to be refused, and the page would tell who is on MarkX. Now only the worker
looks: for an address somebody has it sends nothing, and says so to nobody. The
request does the same work for both, to the last question it asks the database
(a test compares them), and the words on the page are true for both: "If no
other MarkX account has this address, a link is on its way to it." Whoever
opens the link has the inbox, and is told when another account got the address
first.

- **The old links end at once,** and a request for one that still waits for the
  worker sends nothing to the old address, which may be a stranger's.
- **The limits of D-122 hold:** the emails count with the account's other
  confirmations (3 an hour, 5 a day), with those of the new address's inbox (5
  and 10), with the network's, and with the total. An address that only waits
  keeps no share of its own when others have used up its inbox's: that would
  show that somebody has it.
- Typing the account's own address again takes a correction back.
- An address that is confirmed is not changed here, and nothing is offered while
  the server sends no email: nobody could confirm it. **On the live server that
  is so until the mailbox's four settings are there** (D-122).
- The person gets a message inside MarkX afterwards, and the audit log has both
  steps, with the addresses masked.

### 2. A message about a problem, a photo of it, and a suggested product arrive once

As an order has one (D.10, D-100), each carries a key now
(`apps/web/src/lib/send-once.ts`). When the answer is lost with the connection
and the person presses "Try again", the same thing goes out with the same key,
and MarkX answers with the one that is there: written once, told once, and a
photo takes one of its places and not two. What somebody changed before trying
again is a new message with a key of its own, so nothing they wrote is lost. The
founder asked for messages and suggestions; the photos go with them, because
they are sent from the same place on the same slow connection. One that had
arrived says so also when MarkX has decided the problem in between. A page that
was open before this change sends no key, and everything is as it was. The
report of a problem itself was always there once: an order has one.

### 3. A problem that MarkX has decided shows its decision

When a shop answers a problem, or a buyer adds to it, and MarkX has decided in
the meantime, what they sent is not added, as before. Now the page is read again
and shows the decision, and says above that what was sent was not added.

### 4. "Send my application" says what is missing before it is pressed

While something is missing the button is off, and says under it what: the list
with the way to each thing stands above, as before. The API checks it all the
same.

### 5. A guest who loads the page again after ordering finds the order

The link is all a guest has (D-108), and the page showed it once. Now the tab
keeps the key the order was placed with, and MarkX gives the link again for it
(`POST /checkout/guest/again`). **In a way that is safe on a phone others use
too:** the key alone opens nothing. It takes this browser's own cookie with it,
which no script can read, for 30 minutes after the order (P-128-3), and not
while somebody is signed in. A tab somebody else opens does not have the key. It
is in no address and no history, and holds no name, number, address or link. It
goes with the button "Remove it from this page", when somebody signs out in that
tab, and an order that was cancelled as a whole is not found again. **What it
cannot do:** the order's own page, once opened, stands in the browser's history,
as every page does and as before (the link is its address, D-108); the page says
so when the link is removed. And a computer's browser may open a closed tab
again, within the 30 minutes. That also helps a guest whose order arrived while its answer was lost, and who loads the
page again: before, they read "Your cart is empty" and nothing of an order.

### 6. The words of the bar at the bottom stay on one line

The five columns of the bar were equally wide, and "Categories" in wide letters
needs 73 pixels where a phone of 320 or 360 gives it 64 or 72. Now each column
gets what its word needs and an even share of the rest: they look alike, and a
long word gets a little more. With letters twice as large the words together are
wider than the screen; then, as before, a long one goes on in a second line and
none lies over the next. The seller centre's bar is made the same way.

### 7. The worker's health check is light

Every 30 seconds the container asked how old one file is, and started the whole
application for that question. Here it took 1.3 to 2.5 seconds of a processor
each time, out of the half processor the worker has on the small server; there
it went over its 10 seconds three times during a launch, and a worker that
worked was called unhealthy. **It needs nothing but Python itself now: 0.02 to
0.03 seconds.** In a container here with half a processor that was busy, as
during a launch, the old one answered after 6.1 to 6.3 seconds and the new one
after 0.02 to 0.10. (How fast the live server's processor is: UNKNOWN.) A
worker whose pass does not end is found as before, five minutes after its last
one; and also when the server's clock was set back, which hid it before.

### 8. Found on the way: suggestions for other words

On this change's first run on GitHub the older journey "Browsing" stopped:
"suggestions were asked for "" instead of "te"". It types "tecno spark" into the
search box, then "t", then "te". The box kept the last suggestions it had, and
showed them at once under the next words, until theirs came: on a slow day those
for "tecno spark" had arrived in between. People saw the same for a moment. Made
on purpose it happened 10 of 10 times. **With fewer than two letters in the box
the suggestions of the words before are over now** (20 of 20 times right). The
older check was not touched; the new journey has a step for it.

### 9. PROVISIONAL values, three (accepted by the founder as they are on 23 December 2026: D-130)

| Id | Value | Why |
| --- | --- | --- |
| P-128-1 | A corrected address becomes the account's only when its link is opened; until then the old one signs in | A second mistake locks nobody out, and nobody learns whether another account has the address |
| P-128-2 | A corrected address nobody confirms is taken off the account again after 7 days | It may be a mistake, or somebody else's |
| P-128-3 | For 30 minutes a guest's own tab gets the link to the order again, with a button that takes it away | Long enough for a page that is loaded again, or a phone that threw it away meanwhile; short, for a phone others use too |

### 10. Page weight

Checkout as a guest in Amharic had the least left (D-124). First something was
taken away: both checkouts carried every word MarkX has about digital items, for
shops and for downloads, and now get the four or five they show (2 KB less).
With the guest's link on it the page weighs 207.4 KB, 0.7 less than before; its
scripts 168.7 of 170, 0.6 more. No other page comes nearer to its limit.

### 11. New tests

Each fails on the code before D-128 (tried on it), and passes on the new. The
API's were repeated 1,500 times side by side: one of them failed at first when a
second turned while it ran, and does not now.

- `tests/api/test_d128_email_correction.py` (20 tests, 25 runs): the whole way;
  a correction that is corrected or taken back; a request that still waited; the
  password, and how often it is looked at; who may; email off; what the email
  says; whose link works, and when; the same answer, and the same questions to
  the database, for an address somebody has; an address somebody else gets
  first; each limit; a pause; the 7 days; the database's own rules.
- `tests/api/test_d128_arrives_once.py` (8 tests): the buyer's message, the
  shop's answer, a photo and a suggestion, each there once and told once; what
  had arrived says so after the decision too, and whatever happened to the shop.
- `tests/api/test_d128_guest_link_again.py` (5 tests): for half an hour; also
  after a lost answer; neither the browser nor the key alone; not once it is
  cancelled; never an account's.
- `tests/db/test_d128_contention.py` (6 tests, 30 runs): two accounts that wait
  for one address, one link pressed twice, an account made with the address at
  the same moment, an old link
  against the correction, and two of the same message, photo or suggestion at
  once.
- `tests/deployment/test_preflight_and_worker_heartbeat.py`: two more, what the
  check loads, and a worker stuck in a pass.
- 43 rules were taken out of a scratch copy of the API, one after another. 41
  are noticed. The other two guard the same thing, that one address belongs to
  one account: whether another account has it is looked at, the address is
  locked, and the database allows it once.
- `apps/web`: `send-once.test.ts`, `guest-order.test.ts`,
  `small-repairs.test.ts` (18 tests; 740 in all, 722 before). Twenty mistakes
  were made on purpose in a scratch copy, one at a time: each is noticed.
- The journey `e2e/small-repairs.mjs`: repairs 2 to 6 and section 8 in a real
  browser on phones of 320 and 360 pixels, with answers that are really lost on
  the way; each of its six steps fails on the code before. And `e2e/correct-email.mjs`: repair 1
  with a mail server the journey plays itself (`e2e/mail.mjs`). Both are steps
  of their own on GitHub.

### 12. What the independent review found, and what was done

Three things had to be repaired, and are. **The password was looked at without a
count:** looking takes a processor a moment's full work, so one account that sent
its own right password again and again could have made MarkX slow for everybody
(others waited over 20 seconds instead of about 12 thousandths of one, tried
with one processor); now it is counted first, together with changing the
password, and others wait 0.05 seconds at most (120 requests in 6 seconds). **The
email about a corrected address, and the page of its link, sent people to a
sign-in that cannot work yet;** some would have made a second account. **"The
link is removed from this phone" was not true** once the order's page had been
opened there. Also repaired: a second tap on the link at the same moment read a
refusal; a guest's order was shown again after somebody had signed in and out in
that tab, or after it was cancelled; the words when a link is asked for again
said that older ones no longer work, and they do; two rules had no test that
noticed when they were taken out; and one test could fail when a quarter of an
hour turned while it ran. The one check of these repairs found them right, and
nothing that got worse.

**Smaller wishes, not done:** what somebody typed to a problem that was decided
meanwhile is gone with its form, and cannot be copied; a button that is off is
faint (allowed, but faint).

### 13. What remains

- **An address is not corrected while email is off** (section 1).
- (Repaired on 23 December 2026: D-132, section 4.) The older journey
  "Browsing" can still stop by bad luck where it begins to
  listen for suggestions: the pause before the ones for "tecno spark" may end in
  that very moment. It was not seen. Its check was not changed here.
- **The limit of an inbox tells a little:** five confirmations an hour go to one
  inbox. If the person who has the address asked for one in that hour, the fifth
  correction to it is refused, and for a free address it is not. "Create an
  account" tells more, at once (P-119-9), until F-38's option (a).
- A guest who puts something new in the cart sees the new checkout, not the last
  order; its link is then only where they saved it.
- What is typed again by hand after the page was loaded again has a new key: a
  message or a suggestion sent twice in that way is there twice.
- Whether Safari and Firefox keep a tab's memory when they throw a page away for
  want of room is UNKNOWN: only Chromium was at hand. Nor was a real phone. A
  native speaker's review of the Amharic is UNKNOWN.

**Where:** `apps/api/markx/accounts/email_links.py` (`ask_correction`,
`_confirm_corrected`), `markx/orders/service.py` (`_add_dispute_message`,
`guest_order_again`), `markx/images/service.py`, `markx/catalog/service.py`
(`proposal_sent_before`), `markx/worker/heartbeat.py` (new),
`markx/ops/retention.py`,
`migrations/versions/20261223_1100_a_corrected_address_and_things_that_arrive_once.py`;
`apps/web/src/components/EmailSettings.tsx`, `ProblemMessageForm.tsx`,
`PhotoUpload.tsx`, `ProductForm.tsx`, `GuestCheckout.tsx`,
`seller/SellerForms.tsx`, `SearchBox.tsx`, `lib/send-once.ts`, `lib/guest-order.ts`,
`app/globals.css` (`.bottom-bar`); `apps/web/e2e/small-repairs.mjs`,
`correct-email.mjs`, `mail.mjs`; pictures:
`docs/design/screenshots/repairs.md`.

## D-129 The master blueprint is edition 3.0, and there is less to read before work (the founder's request of 23 December 2026, part 4)

**Asked for by the founder on 23 December 2026,** as part 4 of that request;
documents only. The blueprint came with pull request #35, merged as `16f7cfe`
after its checks passed on the then latest `main`; this entry and the reading
rule came with a pull request of their own, on branch
`claude/loving-franklin-mjelvq-part4`, from `main` at `16f7cfe`. No code, no
migration, nothing deployed.

1. **`MARKX_MASTER_BLUEPRINT.md` is edition 3.0 since 23 December 2026.** The
   founder's architect wrote it at the founder's request. There is still exactly
   one master blueprint.
2. **Part One is new, and wins** where the two parts disagree. It says where MarkX
   stands, what was decided since edition 2.0, and what comes next. It describes
   MarkX as it stood at `ef363b2` (D-125): that is right for a dated text. What
   exists today is in the code and in `docs/DEVELOPMENT_STATUS.md`.
3. **Part Two is edition 2.0 of 16 November 2026, word for word.** It is never
   edited; it only gets notes marked "Edition 3.0 note" under its headings.
4. **One file, two places, the same bytes:** the repository and the founder's
   Claude Project. Whoever changes it changes both: the repository with a pull
   request, the Project by uploading the same file.
5. **What an engineer reads before working** (`AGENTS.md`, section 1): of the
   blueprint, Part One completely, and of Part Two section Q and the sections the
   task touches; of `docs/DEVELOPMENT_STATUS.md` and `docs/HANDOFF.md`, the short
   state at the top and the newest part; of `docs/DECISIONS.md`, the entries the
   task touches, found by searching. These four files have come to about
   25,000 lines.
6. `docs/DEVELOPMENT_STATUS.md` begins with a state of at most 40 lines, and
   `README.md` says what is true today: built, and live for testing since 2
   December 2026, with no real customers yet.

**Checked before the merge of #35:** it changes only `MARKX_MASTER_BLUEPRINT.md`;
it adds 555 lines and removes or changes none; the secret scan of this repository
found no secret in it, and neither did a reader. No PROVISIONAL value and no new
question.

## D-130 A Telegram link alone opens nothing: a code from the bot, typed where the step began; a new password needs the old one; the owner is told (F-25, decided by the founder)

**Decided by the founder: F-25, "with a code", in the request of 23 December
2026 after the audit of that day; built the same day** as part 1 of that
request. Branch `claude/loving-franklin-mjelvq`, from `main` at `8ab42c2` with
the complete history. **Changes** D-101 (signing in ended in Telegram), D-093
(Start alone connected), D-120 (the bot's two buttons acted at once) and D-119,
P-119-11 (a new password without the old one after a Telegram sign-in).
**Follows** D-122 (email and its limits). One migration (`0038`; it adds
columns and widens checks; no row is changed or deleted). **Nothing deployed;
no account, no paid resource, no money.** Eight PROVISIONAL values, P-130-1 to
P-130-8, and no new question.

**The founder accepted on 23 December 2026, as they are, the 13 values that
were PROVISIONAL until now: P-127-1 to P-127-10 and P-128-1 to P-128-3.** They
are decided and need no more confirming.

### 1. What happens now

1. **Signing in.** After the number is shared the bot shows six digits, and the
   page where the sign-in began asks for them. Until the right ones are typed
   in that same browser nobody is signed in, no account is looked up for the
   page, made or connected. If the question of F-35 will come, its two choices
   stand under the code. Pressed there, they are noted and do nothing until the
   code is typed; the page then goes on with what was chosen. The staff page
   works the same way, before the password and the authenticator.
2. **Connecting Telegram on the account page.** Start alone connects nothing.
   The bot shows a code; the account page asks for it, only in the sign-in that
   asked for the link.
3. **The code.** Every message with a code says to type it only on the MarkX
   page where one started, to give it to nobody, and that MarkX never asks for
   it. A button under it copies it (Telegram's `copy_text`, read in Telegram's
   documentation on 23 December 2026). The page shows the number keys, takes a
   pasted code, and waits while the person is in Telegram, also when the phone
   threw the page away. The code works once, ends with its link (10 minutes),
   and allows five wrong tries. What is no six digits is not counted. It is
   derived from the server's secret, so it is stored nowhere, and the bot can
   show it again when its answer was lost.
4. **A new password needs the old one,** also right after signing in with
   Telegram. The way without it stays where "Forgot password?" by email cannot
   help. "Forgot password?" and the account page say so.
5. **A new way into an account needs proof.** Connecting Telegram, or adding an
   email address, needs the account's password unless the sign-in is at most
   ten minutes old. An account without a password signs in again, and comes
   straight back.
6. **The owner is told at once,** in MarkX and in Telegram, in words of its own
   for each: a new sign-in, Telegram connected, an email address added or
   corrected, a new password, a recovery code made by staff. All but the first
   also go by email to a confirmed address; the warning about a recovery code
   also to one that is not confirmed, without a name or anything about orders.
   Each says what to do if it was not them.

### 2. PROVISIONAL values, eight

| Id | Value | Why |
| --- | --- | --- |
| P-130-1 | Five wrong codes, then the person starts again | Named by the founder. Five tries in a million |
| P-130-2 | "Recent" is a sign-in of the last 10 minutes | Named by the founder |
| P-130-3 | A new sign-in is told when the browser has not signed in to the account before, or when somebody is signed in to it elsewhere too; never for the sign-in that made the account, nor each time the Mini App opens | Every ordinary sign-in would teach people not to read it |
| P-130-4 | At most 50 of the 399 emails a day are such notices (`email.daily_notices`); the warning about a recovery code is held only by the total | They must not use up the links of people who are locked out |
| P-130-5 | One account gets at most 5 notices a day by email, counted apart from its links; what more happens is told in MarkX and in Telegram | Whoever is in somebody's account cannot use up the emails its owner needs |
| P-130-6 | A member of staff keeps the way without the old password (for the ordinary password of their own account) for 30 minutes after a Telegram sign-in | No link by email ever opens a staff account (P-119-10), so email cannot help there |
| P-130-7 | A notice that cannot go out by email is tried for 24 hours | Late is better than never |
| P-130-8 | The page learns why a sign-in is refused only after the code | Until then nobody has shown whose sign-in it is |

### 3. Every other link that opens the bot

- **The older invitation links (D-121) need no code.** No browser waits for
  their answer: they connect the Telegram account that opens them to an account
  nobody has ever signed in to, made for exactly the number it must share.
  Whoever passes one on gets nothing.
- **The new invitations to a team (D-127)** do not open the bot at all.
- **The Mini App needs none today.** Telegram gives its signed start-up data
  only to the page open inside that very Telegram account. Its connecting asks
  for the password or a recent sign-in as the website does. **When its screens
  are built** they must never carry a MarkX sign-in from a link into Telegram;
  if one ever does, it needs this code.

### 4. How a wrongly connected Telegram account could be taken off for good (F-24; not built)

"Disconnect Telegram" stops messages, but the account stays bound to that
Telegram account, which can sign in again (D-101, rule 2a; the database refuses
to clear it). A safe way for the owner: signed in, with the password, on an
account whose email address is confirmed, they choose "Take this Telegram
account off for good". Signing in with it stops at once, every other sign-in
ends, both sides are told, and after a wait of some days, in which it can be
called back by email, the binding is cleared and written in the audit log. An
account without a confirmed address would need two members of staff and the
checks of the recovery tool. It needs one migration, because the database's own
rule must allow exactly this move.

### 5. The existing tests that were changed

Each described the old rule, or reached a signed-in or connected person through
it. Each checks at least as much as before.

| Where | What changed |
| --- | --- |
| `tests/telegram_play.py` | `sign_in` types the code; new helpers read it and press the bot's buttons |
| `test_telegram_sign_in.py` (9), `test_telegram_recycled_number.py` (8), `test_d120_ask_before_new_account.py` (4 and its helper), `test_d121_number_never_connects_telegram.py` (8 and its helper) | The code is typed where the number alone was enough; each now also checks that nothing had happened before. A refusal is read on the page after the code, no more in the bot before it (P-130-8). The bot's two choices are buttons under the code |
| `test_telegram_linking.py` (19 and two helpers) | Start shows a code; typing it connects. The two races (one Telegram account, many accounts; a new link at the same moment) are run on the code too. Counts of messages include the new "Telegram connected". Telegram's second delivery of an update is answered with the same code instead of nothing, and the two tests about it now also check that nothing was opened or connected twice |
| `test_d119_email_sign_in.py`, `test_d119_review_fixes.py`, `test_d122_email_contention.py`, `conftest.py` | One helper types the code, two tests read the refusal after it, one row has the new column, the mail server of the tests also serves the notices |
| `test_d122_email_links.py` (1), `test_d128_email_correction.py` (1) | They count the emails: one more, the notice of the new password or address, which they now name; no reset link goes out, as before |
| Journey `email-links` | The two new passwords are each followed by the notice, which is checked: to whom, both languages, no name, no one-time link |
| Journeys `telegram-sign-in`, `telegram-choice`, `telegram-connection`, `invitation-link` | They type the code, and check that nobody is signed in or connected before it |
| `notifications.test.ts` | One message more |

### 6. New tests

- `tests/api/test_d130_code_from_the_bot.py`: a link passed on, both choices in
  the bot and on the page, five wrong codes also all at once, once, with its
  link, another browser or sign-in, what was under way when this is deployed,
  how a code may be typed, what the bot says, where the code is not stored, the
  password and the ten minutes.
- `tests/api/test_d130_the_owner_is_told.py`: the old password, every message in
  both languages, who gets an email and who does not, the shares, a mail server
  that takes nothing.
- `apps/web`: `telegram-code.test.ts`. The journey `telegram-connection` has a
  part for a phone that has been signed in for a while.

All fail on the code before D-130.

### 7. What the independent review found, and what was done

One independent review read the change and ran about 1,900 tests; it took 46
rules out one at a time to see whether a test noticed. **It found no way around
the code or the password.** Repaired, each with a test:

- **Accessibility and clarity:** while the code was waited for, the account
  page could ask for the password again, or to sign in again. It asks for one
  thing at a time now, and says aloud that a code is waited for or was wrong
  too often.
- **A code lost on its way** came back only if the person knew what to do. When
  Telegram delivers the same message again, the bot now shows the same code
  again, and changes nothing.
- **Words** that promised a new password through Telegram, on the account page
  and for staff.
- **Privacy:** whoever shared a number and never typed the code left it, and
  their Telegram account, in the table for up to 30 days. The daily job now
  takes both off once the time has run out.
- Telegram connected again by signing in is told; signing in again in the only
  browser is not called a new sign-in; the operations watch says when the share
  of the notices is used up; nine rules that no test had noticed have one.

The check of the repairs found two things, both repaired: the daily job took
its locks in another order than the rest of MarkX (accounts come first now;
a test runs both at the same moment), and two older tests had to follow the
code that is shown again.

### 8. What remains

- **For the founder to know:** somebody with a connected Telegram account and a
  confirmed email address who loses both the mailbox and the password can still
  sign in with Telegram, but has no way to a new password: email does not reach
  them, Telegram needs the old password, and staff may make no code for an
  account with Telegram. It follows from rule 4.
- The notice "an email address was added" goes by email only where the address
  is confirmed already, which a new one is not: in practice it is told in MarkX
  and in Telegram, and the new address gets the link that confirms it.
- **UNKNOWN:** whether the copy button and the new messages look right on a
  real phone with the real bot; nothing here was sent to Telegram. A native
  speaker's review of the Amharic.
- An email about a change tells only what was already possible: it does not
  undo it. Taking a Telegram account off for good is F-24 (section 4).

**Where:** `apps/api/markx/accounts/telegram_codes.py` (new),
`telegram_sign_in.py`, `telegram_link.py`, `passwords.py`, `signed_in.py`,
`router.py`; `markx/notifications/security.py` (new), `texts.py`,
`email_texts.py`, `email.py`;
`migrations/versions/20261223_1500_a_telegram_link_alone_opens_nothing.py`;
`apps/web/src/components/TelegramCode.tsx` (new), `TelegramSignIn.tsx`,
`TelegramConnection.tsx`, `lib/telegram-code.ts`; pictures and the bot's words:
`docs/design/screenshots/telegram-code.md`.

## D-131 Fair bills, and email addresses that cannot be taken (the founder's request of 23 December 2026, part 2)

**Asked for by the founder on 23 December 2026, built the same day** as part 2
of that request. Branch `claude/loving-franklin-mjelvq-part2`, from `main` at
`389ff5e` (the merge of pull request #39, D-130). **Follows** D-098 (staff
decide nothing about their own shop), D-116 and D-117 (the fee, the bills, the
founding shops' free months) and D-122 (what "Forgot password?" may tell). No
migration. **Nothing deployed; no account, no paid resource, no money.** Six
PROVISIONAL values, P-131-1 to P-131-6, and no new question.

### 1. What happens now

1. **Nobody decides the bill of their own shop.** Staff who belong to a shop
   cannot send its bill, mark it paid or take back one of its fees; nor the fee
   on an order they placed themselves. It is the one check of D-098, so each try
   is refused, written in the audit log, and shown to nobody but staff.
2. **A bill comes before a new shop.** Whoever opened a shop that still owes
   MarkX a bill cannot begin or send another application. "Become a seller" says
   so, names the shop, the month and the amount, and how to pay. Once staff have
   recorded the payment the application is open. When the bill comes while an
   application is being written, it stands on the application's own page, in place
   of the button that sends it.
3. **The free founding months are given once:** not again to a person who opened
   a founding shop before, and not again to the same TIN, whoever applies with
   it. An application MarkX refused never had them, so it uses nothing up.
4. **Staff see what went before.** Every application shows the earlier shops of
   the person and of the TIN: how each ended and when, why MarkX refused it, its
   bills not paid yet, and MarkX's fees that are on no bill yet. The applicant is
   told nothing of a shop that was not theirs: they read the same words whether
   or not the TIN was here before.
5. **A shop may still close.** Its bills stay; staff see and record them as
   before; the closed shop's page shows its owner what is still to pay.
6. **An address comes back to whoever reads its mailbox.** "Forgot password?"
   also sends its link to an address nobody ever confirmed, while the account
   holds nothing yet. Using the link confirms the address, drops a corrected
   address that still waited, ends every other sign-in and forgets the browsers
   that were known there. The page says the same in every case (D-122); its words
   now name this case for everybody.

### 2. "Holds nothing yet"

The founder's list: no order, no shop or application, no place in a team, no
open invitation, no saved address, no Telegram, no staff role. It is asked when
the link is sent and again when it is used, so an account that has something by
then keeps it, and the link does nothing. An account with a phone number counts
as holding something (P-131-1): somebody proved that number. So does one that has
asked MarkX about its data (P-131-5): the request and its words are nobody else's.

Because such links go to addresses nobody confirmed, they are counted by inbox
now, however the address is written, as the links that confirm an address are
(P-122-4); and a browser that made an account with somebody's address has no
share of its own.

### 3. PROVISIONAL values, six

| Id | Value | Why |
| --- | --- | --- |
| P-131-1 | An account with a confirmed phone number holds something, so an unconfirmed address of it gets no link | Its owner proved the number; the mailbox alone must not outweigh that |
| P-131-2 | Only a bill that was sent and has something to pay stands in the way of a new shop; a draft does not, and staff see it | The person has not been told of a draft yet |
| P-131-3 | The bill stands in the way of the person who opened the shop (its owner), not of the members of its team | They owe nothing |
| P-131-4 | The free months count as given once a shop was approved in the founding period, also when it closed early | They were promised once, not "until used" |
| P-131-5 | An account that has asked MarkX about its data holds something | The founder's list does not name it; without it the next owner of the address would read the request, and staff would carry it out on the wrong person |
| P-131-6 | What MarkX owes a person's shops for fees taken back covers their bills, the oldest first and whole bills only; any other bill is paid in full, and the rest stays theirs. The page and staff see it | A closed shop gets no later bill it could come off, so its owner would have to pay what is owed to them |

### 4. The existing tests that were changed

| Where | What changed |
| --- | --- |
| `test_d118_open_applications.py` (2), `test_seller_onboarding.py` (1) | The answer to "may I apply?" has one field more, `owes`; the whole answer is still compared |
| `test_d122_email_links.py`, `test_the_answer_never_says…` | An unconfirmed address may get a link now, so the case "gets none" is an account that holds something; the equal answers are compared for one case more |

### 5. New tests

`tests/api/test_d131_fair_bills.py` (21), `tests/api/test_d131_the_address_comes_back.py`
(18), `fair-bills.test.ts`, and the journey `fair-bills`. All fail on the code
before D-131.

### 6. What the independent review found, and what was done

One independent review ran the new tests and took 30 rules out one at a time.
**No applicant can learn anything of somebody else's shop, and the six rules hold
on their main ways.** Repaired, each with a test:

- **Somebody's inbox:** one stranger with many accounts could have had more links
  sent to one person than the limits mean. They are counted by inbox now.
- **A bill that was no debt:** a fee taken back after its bill was sent did not
  help the owner of a closed shop, who had to pay what MarkX owed them (P-131-6).
- **A request about one's data** passed on to the next owner of the address
  (P-131-5).
- **A bill that comes while an application is written** was named only by a
  refusal. The application's page says which bill, and how to pay.
- Clearer words on "Forgot password?" and in its email; a failed answer about the
  bills is said; four rules that no test had noticed have one: who counts as the
  person for the free months and for the list, when an application was refused,
  and that a paid bill is not shown as unpaid.

The check of the repairs found one flaw in them: what MarkX owes could count
twice, once as "pay only the difference" and once against a later bill. It
covers whole bills only now, and every bill that is paid is paid and recorded in
full; two tests hold it.

### 7. What remains

- **For the founder to decide:** how MarkX gives a closed shop back what it owes
  it. Today it is written down and set against what the person owes; no page pays
  it out.
- An account that comes back to the owner of its address keeps the name and the
  cart that were there. Clearing them would also hit people who only forgot to
  confirm their own address.
- `billing.markx_payment_details` is empty until the founder fills it in Settings;
  until then the page says that staff tell how to pay.
- Fees of a closed shop that are on no bill yet are billed as always, at the end
  of the month. Until then they stand in nobody's way: staff see them on the new
  application and can wait with it.
- **UNKNOWN:** a native speaker's review of the Amharic.

**Where:** `apps/api/markx/billing/service.py`, `billing/founding.py`,
`sellers/history.py` (new), `sellers/service.py`, `accounts/email_links.py`;
`apps/web/src/components/OwedBills.tsx`, `components/admin/EarlierShops.tsx`
(new); pictures: `docs/design/screenshots/fair-bills.md`.

## D-132 A buyer of a digital product is not left alone (the founder's request of 23 December 2026, part 3)

**Asked for by the founder on 23 December 2026, built the same day** as part 3
of that request. Branch `claude/loving-franklin-mjelvq-part3`, from `main` at
`49b7327` (the merge of pull request #40, D-131). **Builds on** D-115
(digital items: the shop records the payment, and only that releases the item)
and D-043 (an accepted order that nobody completes is cancelled). One migration
(`0039`: three new, empty tables; no row is changed or deleted). **Nothing
deployed; no account, no paid resource, no money.** Nine PROVISIONAL values,
P-132-1 to P-132-9, and no new question.

### 1. What happens now

1. **The shop writes where buyers pay:** a telebirr number or a bank account,
   and the name on it, on a page of its own in the Seller centre, "Where buyers
   pay you". Only the shop's owner reads or changes it, as with the payout
   account. The owner is told of every change, the first one too: in MarkX, in
   Telegram and by email. It is kept encrypted. It is not the payout account,
   which stays secret.
2. **Without it no digital order can be accepted** (P-132-1), neither on the site
   nor in the bot, and the shop reads why. It can still decline.
3. **The buyer sees it on their own order only, once the shop has accepted:** the
   number, large, with a button that copies it, and the name to look for before
   paying. Never before, not in the list of orders, not on the link that opens
   without signing in, and in no message. The shop and staff see the last four
   digits. The order keeps what its buyer was told, whatever the shop changes
   afterwards; then the page says to call the shop before paying, for the first
   place may have been wrong. Of a shop that MarkX has suspended no number is
   shown, and the page says not to pay (P-132-9).
4. **"I have paid":** the way of paying and the payment's reference number. The
   shop is told at once. It releases nothing: it is the buyer's word. It may be
   corrected; all that was said stays.
5. **The shop records the payment as before, or answers "I have not received
   it".** The page tells the shop to look in its own account, never at a picture.
   The answer is to the reference the shop has read: one that was corrected in
   the meantime is never answered unread. The buyer reads the answer, and
   corrects the reference, cancels, or asks MarkX. If the buyer does not come back
   for seven days, the shop can end the order itself (P-132-8).
6. **From the first "I have paid" the order is not cancelled by itself.** Before
   the buyer cancels it themselves, the page says that MarkX does not hold their
   money.
7. **If the shop is silent for 24 hours, or says it received nothing, the buyer
   can report a problem.** Staff find the order in their list "Problems", with
   everything that was said, and it counts on the dashboard. What the buyer writes
   to MarkX is not sent to the shop. One such order does not use up one of the
   buyer's open orders. The operations watch names an order
   whose report has waited longer than the 48 hours staff have, and one that was
   said to be paid and is still open after the 14 days for fulfilment.

### 2. PROVISIONAL values, nine

| Id | Value | Why |
| --- | --- | --- |
| P-132-1 | A shop cannot accept a digital order before it has written where buyers pay | Named by the founder |
| P-132-2 | 24 hours of silence before the buyer can report a problem (`orders.digital_silence_hours`), counted from the first "I have paid"; at once after "not received" | Named by the founder. A correction does not start the day again |
| P-132-3 | "I have paid" at most 5 times for one order, and 10 times an hour for one person; at most 5 reports a day | Enough to correct a number; the shop is not flooded |
| P-132-4 | One order reported this way does not count against the buyer's open orders; any further one does | The shop's silence must not stop the buyer; but reporting again and again must not open more and more orders |
| P-132-5 | One place to pay for each shop; a change holds for the orders accepted from then on | One is easier to check than several |
| P-132-6 | A reference is 4 to 40 letters and digits | What telebirr and banks give; no sentences or links |
| P-132-7 | An order accepted before this keeps working: its page has "I have paid" too, and the shop tells the buyer where to pay as until now | Nobody loses an open order |
| P-132-8 | Seven days after "I have not received it", with nothing new from the buyer, the shop can end the order; where the buyer asked MarkX for help, not before 30 days after that. The buyer reads from when | It is a person's decision, never a job's. Without it one false "I have paid" would keep the order open, and the shop from closing, for ever |
| P-132-9 | The buyer is held back from paying when the shop is suspended, and warned when the shop has written another place since | A number that was wrong, or that somebody else wrote, must not go on collecting money |

### 3. What staff can do in such a case today, and what is missing

**Today** staff see the order in their list, what the buyer was told, every "I
have paid" with its reference, every answer and the buyer's report. They can call
the shop and the buyer. The shop can still record the payment, which releases the
item and ends the matter; the buyer can still cancel. Staff can suspend a shop
that does this again and again.

**Missing, for the founder to decide:**

- Staff cannot **end** such an order, nor mark a report as looked at. It stays in
  the list until the shop records the payment, the buyer cancels, or the shop ends
  it, which it can 30 days after the report at the earliest.
- Staff cannot **write to the two sides** inside the order, as they can with a
  problem on a delivered one; nor can the shop answer the report in words.
- MarkX cannot **give money back**: it never holds any. A shop that took the
  money and stays silent can only be suspended.
- MarkX cannot **check a reference** with telebirr or a bank.

### 4. Two journeys that stopped by bad luck

The founder approved changing both; each checks at least as much as before.

- **"Browsing"** began to listen for suggestions while those of the words before
  might still be asked for. It now waits until they have been asked for, which it
  did not check until now.
- **"The shop's screens"** looked once whether a photo was there, though pages
  load photos only near the screen. It now brings each one there and gives it 15
  seconds; one that is broken or does not come still fails. And it forgets the
  reports of the runs before it, because MarkX takes 10 an hour from one address.

**How often each passed,** on this session's computer, busy with other work: 25 of
25 times each, every round on a fresh demo database, as on GitHub. Before that,
one after another on the same database: "The shop's screens" 6 of 6 times within
eight minutes, which the limit of 10 reports would have stopped; "Browsing" 4 of
5 times. The fifth stopped because the runs before it had bought the last phones
of the second shop, so a product had one offer left; on fresh data that cannot
happen.

### 5. The existing tests that were changed

| Where | What changed |
| --- | --- |
| `test_d115_digital.py`, `test_d119_email_sign_in.py` (1) | Their shop first writes where buyers pay, or it could accept nothing |
| `test_d130_the_owner_is_told.py` (1) | The list of what goes by email has one message more |
| `menu.test.ts`, `notifications.test.ts` | One page and four messages more |
| `order-reason.test.ts` | One reason more |
| Journey `every-page-a11y` | One page more, `buyers-pay` |
| Journey `digital-download` | The shop writes where buyers pay; the buyer reads the number and the name and says "I have paid"; the tracking link does not show the number |

### 6. New tests

`tests/api/test_d132_paying_for_a_digital_item.py` (38), `digital-pay.test.ts`, and the
journey `digital-paying`. All fail on the code before D-132.

### 7. What the independent review found, and what was done

One independent review ran the new tests, seven calls at the same moment for
several rounds, and took rules out one at a time. **"I have paid" releases
nothing, and the whole number reaches nobody but the order's own buyer and the
shop's owner.** Repaired, each with a test:

- **An order nobody could end:** after a false "I have paid" only that buyer
  could. The shop can now, after seven days (P-132-8).
- **An answer to the wrong reference:** "I have not received it" could meet one
  the buyer had corrected a moment before.
- **"Try again"** did nothing after a lost connection, on the buyer's two forms.
- **What the buyer writes to MarkX** was in what the shop's page is sent, though
  it did not show it.
- **More and more open orders** by reporting each one (P-132-4).
- **A number that was wrong or not the shop's** stayed under "Pay here" on orders
  already accepted (P-132-9).
- Names take Latin and Ethiopic letters only: nothing invisible, no letters that
  look like others, no long number. A message for the telephone was too long. The
  list of problems keeps room for those that wait for a decision. Nine rules that
  no test had noticed have one.

The check of the repairs found that a false claim followed by a report still kept
an order open for ever, that the buyer did not read from when the shop may end it,
and that a telephone number still fitted into the name with commas or brackets.
All three are repaired and tested.

### 8. What remains

- **UNKNOWN:** whether every bank's reference fits 4 to 40 letters and digits; a
  native speaker's review of the Amharic.
- Changing where buyers pay does not ask for the password again; the owner is
  told at once. A wait before a change counts, as for the payout account, would
  be a decision for the founder.

**Where:** `apps/api/markx/orders/paying.py` (new), `orders/service.py`,
`sellers/buyer_payments.py` (new);
`migrations/versions/20261223_1900_a_digital_buyer_is_not_left_alone.py`;
`apps/web/src/components/DigitalPay.tsx`, `DigitalPayPart.tsx`,
`seller/BuyersPayForm.tsx` (new); pictures: `docs/design/screenshots/digital-paying.md`.

## D-133 The second look before real customers: what was repaired (the founder's request of 23 December 2026, second of that day, part 1)

**Asked for by the founder on 23 December 2026, built the same day** as part 1
of four. Branch `claude/modest-albattani-t6v1dd`, from `main` at `f47d8bb` with
the complete history. **Follows** the audit of 23 December (D-130 to D-132) and
looks at what it did not reach: the pages and what stays in the browser, the
staff pages and their exports, reviews, pictures and files, search, the
backups, the server's scripts and the database's set-up. One migration
(`0040`: rights and one index; no table, column or row changes). **Nothing deployed; no
account, no paid resource, no money.** Seven PROVISIONAL values, P-133-1 to
P-133-7, and no new question.

**The founder accepted on 23 December 2026, as they are, the 23 values that were
PROVISIONAL until now: P-130-1 to P-130-8, P-131-1 to P-131-6 and P-132-1 to
P-132-9.** They are decided and need no more confirming. **He also decided:**

- Somebody who lost both the mailbox and the password goes on signing in with
  Telegram; that stays as it is for now (D-130, section 8).
- What MarkX owes a closed shop is paid by hand with telebirr when it happens; a
  page for it comes later (D-131, section 7).

### 1. What happens now

1. **Where a shop's money goes.** Writing or changing where buyers pay, and
   changing the payout account, needs the account's password or a sign-in of the
   last ten minutes, as connecting Telegram does (P-130-2). An account without a
   password signs in again and comes straight back. The page says why it asks.
2. **Photos.** One is decoded at a time in each process, and none is kept with a
   side longer than 3,000 pixels, so one photo no longer takes the memory that the
   API and the worker need for everything else. Too many at once are asked to come
   again in a moment, and nobody waits for an order, an address or a listing while
   its photo waits. A photo that carries a second one, as many phones write it, is
   read as well.
3. **The worker's queue.** An attempt at a message is counted before it begins.
   A message that ends the worker's process waits its turn like any that failed,
   everything behind it goes out, and after eight attempts it is given up with
   the usual alert.
4. **Backups bring back everything MarkX keeps,** what shops sell as files
   included (D-115), also from the sets that exist already. This closes BK-10.
5. **A shop's own listing stands and falls with its shop.** While staff have
   taken it down, or its shop does not trade, nothing of it is shown: page,
   words, photos, reviews, search. What buyers bought stays on their orders. The
   staff pages say the same as buyers see.
6. **Links of this site stay on it,** however their address is written.
7. **"Sign out"** leads home only once the server has ended the session;
   otherwise it says so and offers "Try again".
8. **The shop's offers page** follows what the server says, so saving a price
   never brings an older number of pieces back; what is typed and not saved stays.
9. **Fees that were taken back** are marked in the exports, with what is still
   owed, and are no income on the staff's dashboard.
10. **Staff:** nobody closes a report about, or takes a photo off, a listing of
    their own shop (D-098). Who opens an order, or a shop's papers, is written in
    the audit log once an hour. Finance sees an order without the buyer's phone,
    landmark and notes.
11. **A shop's name** is written with Latin or Ethiopic letters, and is neither
    MarkX's nor another trading shop's. A new application's name is checked for
    the first two; whether another shop has it, staff see.
12. **The proxy:** waiting for Telegram no longer uses up a carrier address's
    tries to sign in; files on their way wait on the disk, a few at a time; an
    order's own link is not written into its error log; a page's many small
    requests have more room.
13. **The server's watch** also tells when a container never gets past its start,
    and when the disk is nearly full; a deployment does not begin then. What to
    do: `docs/runbooks/deploy.md`, "The disk is nearly full".
14. **The database's role for analysis** reads no table of signing in, and in the
    tables that figures need no column that says who somebody is, how to reach
    them, where they live or what they wrote to somebody (what people search for
    and ask for is what the figures are about). A test names every table and every
    such column, so whoever adds one decides it.

### 2. PROVISIONAL values, seven

| Id | Value | Why |
| --- | --- | --- |
| P-133-1 | The first payout account of an application needs no proof; every change does, and where buyers pay always | Nothing is changed by it, and staff compare it with the papers |
| P-133-2 | Photos are kept with a longest side of 3,000 pixels; a WebP may have 16 megapixels, a picture with a fourth channel 30, any other 40 as before | The largest picture MarkX shows has 1,200; papers stay easy to read |
| P-133-3 | A photo waits up to 15 seconds for its turn, and at most eight wait | The API keeps room for everything else |
| P-133-4 | No shop has "MarkX" (also in Amharic) or a trading shop's name in place of its own | Buyers pay the shop directly: its name is what they trust |
| P-133-5 | The role "finance" sees an order without how to reach the buyer | It decides about bills, not about deliveries |
| P-133-6 | For one network address 192 requests on their way at once (was 64) and 6 files; 12 files for everybody together | Many phones share one carrier address |
| P-133-7 | "Nearly full" is less than 3 GB, or less than a tenth, of the disk | Three new images and a night's backup need about that |

### 3. The existing tests that were changed

| Where | What changed |
| --- | --- |
| `tests/worker/test_worker.py`, `test_a_worker_that_dies_in_the_middle_of_a_message_does_not_lose_it` | The attempt counts and the message waits its delay, instead of being as if nothing had happened. It still checks that nothing of the handler's work survives and that the message is delivered once |
| `tests/api/test_notification_delivery.py`, the four tests of a worker that ends before or after a provider answers | The same rule: they look for the message when it is due again; two of them also check that it is not taken at once. What is sent, and how often, is checked as before |
| `tests/api/test_d114_listings.py`, `test_staff_see_each_new_listing_with_its_reports_and_take_one_down` | After staff take a listing down it had no offers; now its page, its offers and its photos are gone, and all three are checked |
| `tests/api/test_d131_fair_bills.py` (its helper `_refusals`) | It asks the database for the log in the order of time; without that the order was luck. No check changed |
| `apps/web/src/lib/account-words.test.ts` | It reads the refusals of a gate's photo from the two functions that give them now. No check changed |
| `tests/deployment/test_d105_scripts.py` | Its server has a disk of its own (a stand-in for `df`), so that no test depends on the computer it runs on. No check changed |

### 4. New tests

`tests/api/test_d133_second_look.py` (13), fifteen in `tests/unit/test_images.py`
(the memory of the largest pictures is measured), two more in
`tests/worker/test_worker.py`, one or two in `tests/storage/test_backup_recovery.py` and
`tests/db/test_protection.py`, five in `tests/deployment`, `money-proof.test.ts`,
cases in `browser.test.ts` and `safe-next.test.ts`, and the journey
`second-look`. They fail on the code before D-133. The proxy's new rules were
also tried in the real nginx image, with 20 MB files.

### 5. What the independent review found, and what was done

One reviewer read everything, took 26 of the new rules out one by one and ran the
tests: 18 were noticed. It found no fault about money, no message sent twice and
no deadlock. Repaired after it, each with a test where one can be written:

- The analysis role still read some columns about people in the tables of orders,
  shops and deliveries. They are taken out, and a test names them (point 14).
- A photo of a problem or of a gate waited for its turn while its order or address
  was locked. It is now drawn before anything is locked, in one turn.
- Looking for listings that staff took down had no index, and made search slower
  with every listing. It has one.
- Staff whose shop once proposed a *shared* product may remove its photos as
  before: that is question F-23, which is the founder's.
- "Landmark XL Store" and names like it are free to use. The check of the fixes
  found that names with a word joined to ours had become free too; they are not.
- A piece sold in the moment a new number of pieces is saved is taken off that
  number on the shop's page.
- Seven rules that no test had noticed have one now.

### 6. What remains

- The seven values, for the founder to confirm.
- What needs his decision, or more work than belongs here, is in the session's
  report.
- **UNKNOWN:** how many customers share one carrier address; the live server's
  disk; a native speaker's review of the Amharic.

**Where:** `apps/api/markx/core/images.py`, `worker/outbox.py`,
`backup/restore.py`, `backup/runner.py`, `catalog/visibility.py`,
`accounts/passwords.py` (`prove_owner`), `sellers/names.py` (new),
`audit/service.py` (`record_view`), `exports/service.py`;
`migrations/versions/20261223_2200_the_analysis_role_reads_no_way_in.py`;
`apps/web/src/components/seller/MoneyProof.tsx` (new), `SellerOfferRow.tsx`,
`SignOutButton.tsx`, `lib/safe-next.ts`; `infra/production/`; pictures:
`docs/design/screenshots/second-look.md`.

## D-134 The three old findings of the first audit: fair reviews, sales that are not lost from the bills, old records and people's data (the founder's request of 23 December 2026, second of that day, part 2)

**Asked for by the founder on 23 December 2026, built on 23 December 2026** as
part 2 of four. Branch `claude/modest-albattani-t6v1dd-part2`, from `main` at
`bad5d4f`. It answers M1, M5 and L4 of the first audit. One migration (`0041`:
three new, empty tables; no row changes). **Nothing deployed; no account, no paid
resource, no money.** Eight PROVISIONAL values, P-134-1 to P-134-8, and no new
question.

### 1. A shop cannot praise itself (M1)

- A review waits for staff, as held reviews do, when the buyer's account and
  somebody who is or was in the shop's team have signed in with the same browser,
  or when the order or the buyer's account has the phone number of somebody in the
  team, or the shop's own. Staff read which of the two it is; the buyer reads only
  that the review is being checked. Before, the API also gave the buyer the reason.
- **One buyer counts once in a shop's rating:** the newest of their published
  reviews. All of them can still be read, and a product's own rating counts each
  bought item as before. The daily job counts every shop's rating again.

### 2. A sale is not lost from the bills (M5)

- When a shop marks an accepted order as failed or returned, or the order ends by
  itself because nobody marked it, the buyer's message also asks: "Did you get this
  order?" The order's page has the two buttons for 7 days; a guest has them on the
  order's own link. An answer can be corrected in that time. A parcel that failed
  and then went back is asked about once; one that is sent out again, once more.
- **A parcel that the shop sent out and never spoke of again** never ends by itself,
  because nobody knows where the goods are (D-099). Its buyer is asked once its time
  on the road is over (P-099-1: 48 hours, or the promised time).
- **"No"** ends it, and nobody is told. **"Yes"** puts the order into the staff's
  list "Problems" with what both sides say; the shop hears of it, once. It stays
  there whatever the shop does next, until staff decide or the buyer hands over the
  code.
- **Staff can write to both sides on the order.** Buyer, shop and staff read the
  same, and both can answer. Staff begin; it closes with the decision. A guest gets
  no message (D-108), so the page tells staff to call the number on the order.
- **Staff decide**, with a written reason that both sides read, never about their
  own shop or order (D-098), and once. *Delivered:* it is written beside what the
  shop said, the fee is charged as for every completed sale (a founding shop's free
  months included), and the shop is told. An order that had ended stays as it ended
  and is charged at once, on the bill of that month. One that is still open becomes
  delivered on the usual way: its stock leaves the count, its buyer keeps the usual
  time to report a problem, and it is charged when that time is over.
  A wrong decision is put right by taking the fee back (D-116). *Not delivered:*
  nothing is charged and nothing changes.
- **Orders without a sale:** a new staff page shows for each shop how many of the
  orders it accepted in the last 30 days ended without a sale, how many of these
  came back and how many nobody marked, beside the same for all shops together.
- Nothing here records a payment or moves the buyer's or the shop's money.

### 3. Old records go (L4)

By the daily clean-up job that exists. **What still counts or compares was looked at
first:** every limit on codes and messages looks back a day at most; a message is
tried for a few hours; whether somebody ever signed in to an account (which decides
whether an invitation link may hand it over, F-36) is known from the account
itself, and is written there first where it was missing.

| What | Kept |
| --- | --- |
| Sign-in codes | 24 hours after their time ended |
| Ended sessions | 90 days after they ended |
| Records of sent SMS and Telegram messages | 90 days |
| Messages in MarkX | 12 months after they were read; an unread one stays |

Never deleted: orders, bills, everything about money, reviews, the record of
actions. **The first night on the server deletes all that is already older.**

### 4. People who ask about their data are answered (L4)

Staff who handle cases get the list "Requests about data": who asks for what, and
since when. They write an answer; the person is told and reads it on the account
page; then staff close the request as done or as not done. It is closed only once
it was answered, nobody answers their own, and who opened the list is written down.
**Nothing is copied, corrected or deleted by it:** what is done by hand is in
`docs/runbooks/checklists.md`, "A request about somebody's data". The operations
watch warns when a request waits for more than 14 days.

### 5. PROVISIONAL values, eight

| Id | Value | Why |
| --- | --- | --- |
| P-134-1 | What ties a buyer to a shop's team: a browser both signed in with (kept a year, D-119), or a phone number on the order or the account | Named by the founder. A family that shares a phone waits for staff too, and staff publish the review |
| P-134-2 | One buyer counts once in a shop's rating, with the newest review | Named by the founder |
| P-134-3 | The buyer can answer for 7 days | Named by the founder |
| P-134-4 | A request about data that waits 14 days is an alert | Long enough to answer by hand, short enough to be polite |
| P-134-5 | Each side writes at most 20 messages about one order | Enough to ask and answer |
| P-134-6 | How long old records are kept (section 3) | Named by the founder |
| P-134-7 | One person has at most three open requests about data | One of each kind |
| P-134-8 | Staff with the roles support, operations and super administrator write, decide and answer | The roles that handle problems today |

### 6. The existing tests that were changed

| Where | What changed |
| --- | --- |
| `tests/api/test_reviews.py` | A buyer no longer reads why a review is held; the test now checks that they do not, and still that staff do |
| `tests/db/test_protection.py` | The three new tables stand in its lists |
| `tests/worker/test_worker.py` (2) | Their lists of all jobs have one more |
| Journeys `every-page-a11y`, `admin-queues` | Three pages more; two places more in the staff's menu and one figure more on the dashboard |
| `menu.test.ts`, `labels.test.ts`, `notifications.test.ts` | Two new places in the staff's menu, two reasons, eight messages. The message about an order that ran out of time also asks; it is still checked, word for word, that it blames nobody |

### 7. New tests

`tests/api/test_d134_did_you_get_it.py` (26), `test_d134_fair_reviews.py` (10) and
`test_d134_data_requests.py` (5), cases in `test_retention.py` and
`notifications.test.ts`, and the journey `after-delivery` (English and Amharic, on a
phone and a desktop screen, with the accessibility check). They fail on the code
before D-134: the pages, the routes and the rules did not exist.

### 8. What the independent review found, and what was done

One reviewer tried answers, decisions and returns at the same moment, all kinds of
access, the bill, the export and the clean-up, and took the new rules out one by one.
**One fee was charged in every race, and nobody could read or answer what was not
theirs.** Repaired, each with a test:

- **The shop's start page** left out the fee of an order decided as delivered, though
  the bill had it.
- **A parcel left "on the road"** was never asked about, and sending an order out
  again took a "yes" away from staff.
- **A buyer whose order was decided as delivered** could no longer report a problem
  with it.
- Read messages went twelve months after they were *written*; now after they were
  read, as the founder said.
- Staff were told that a guest had been told. The shop heard of a "yes" again each
  time it was corrected. The same answer to a data request, sent twice at the same
  moment, was an error.
- Fifteen rules that no test had noticed have one now.

The check of the repairs found that the shop read "charged" before such an order was
charged, that a "no" said while a parcel was on its way answered for later too, and
that a test of the worker's list of jobs did not know the new one. All three are
repaired.

**Found by the journeys on GitHub:** in Amharic the shop's page of an order was
0.6 KB over the limit of 210 KB. It sent all of the seller centre's words to the
browser; now it sends the thirty that its buttons need (`lib/order-words.ts`).

### 9. What remains

- The eight values, for the founder to confirm.
- A copy of somebody's data is put together by hand, and deleting an account is not
  built. What the law asks of MarkX here is UNKNOWN until a lawyer says it.
- **UNKNOWN:** how often buyers answer; how many honest reviews wait because a
  family shares a phone; a native speaker's review of the Amharic.

**Where:** `apps/api/markx/orders/received.py`, `talk.py`, `aftercare.py` (new),
`accounts/data_requests.py` (new), `reviews/service.py`, `ops/retention.py`,
`ops/checks.py`, `billing/service.py`;
`migrations/versions/20261224_0900_did_you_get_this_order.py`;
`apps/web/src/components/ReceivedPart.tsx`, `ReceivedForms.tsx`,
`admin/StaffReceived.tsx`, `admin/ReceivedForms.tsx` (new), the staff pages
`data-requests` and `without-sale`; pictures and the bot's words:
`docs/design/screenshots/after-delivery.md`.

## D-135 Two things the founder decided: taking a Telegram account off for good (F-24), and what staff do about a digital order that was said to be paid (the founder's request of 23 December 2026, second of that day, part 3)

**Decided by the founder on 23 December 2026, built the same day** as part 3 of
four. Branch `claude/modest-albattani-t6v1dd-part3`, from `main` at `32a49e1`.
**Builds on** D-130, section 4, D-132, section 3, and D-134 (the conversation on an
order). One migration (`0042`: one new, empty table; three empty columns; the
database's own rule about a Telegram account allows one more move). **Nothing
deployed; no account, no paid resource, no money.** Seven PROVISIONAL values, P-135-1
to P-135-7, and no new question. **F-24 is decided** and no longer in the list of
questions.

### 1. Taking a Telegram account off for good

1. **The owner asks** under "Sign-in and security", signed in, with the account's
   password. The account must have an email address and a password: they are the way
   in afterwards, and both have stood for some days (7, the time of P-122-9). A wrong
   password changes nothing.
2. **With a confirmed email address it begins at once.** Signing in with that
   Telegram account stops, on the website, in the bot and in the Mini App; so does
   signing in with the phone number that came with it. Every other phone and
   computer is signed out; its messages stop; the browsers that were known are
   strangers again. No other Telegram account can be connected meanwhile.
3. **Both sides are told:** the owner in MarkX and by email, whoever has the Telegram
   account in a message there, with what to do if it was not them.
4. **For 7 days the link in the email calls it back,** once its button is pressed;
   nobody has to be signed in. Everything is as before then, everybody is signed
   out, and the page says to choose a new password: whoever asked knew the old one.
   The 7 days begin when the email has gone out; while it cannot, nothing is final.
5. **Then the tie is cut,** by a job, and it is written in the audit log. The owner
   can connect another Telegram account, and the other side can have an account of
   its own.
6. **Without a confirmed email address,** or where the server sends no email, nothing
   changes until two members of staff agree: one checks an order with the person,
   as for a recovery code (D-119), another approves. The owner is told when it is
   asked, in MarkX and in that Telegram. Until staff agree the owner can take the
   request back with the password; a password changed with the old one, or chosen by a
   link or a staff code, ends it, and so do 30 days without an answer. The owner is
   told when it ends. Nothing ends it that needs only a sign-in with Telegram; staff
   see when a password was chosen that way since. Once two agree it goes on as above,
   and MarkX support can call it back.
7. **Staff can end any request while it waits,** with a reason: it only ever keeps
   what was. Nobody does any of this for their own account or for somebody in a shop
   they belong to (D-098).

**The careful choices.**

- **The phone number goes with the Telegram account.** That Telegram account
  confirmed it, so it is the other side's: left on the account it could sign in by
  SMS, and its owner could never have an account of their own. The owner gets a
  number again by signing in with their own Telegram account.
- **A member of MarkX staff keeps theirs,** because it belongs to how they sign in to
  the staff area. A super administrator switches the staff role off first. An account
  that becomes a staff account while a request waits keeps its Telegram too.
- **Not in the first days of a new address or a new password,** however it was chosen
  (P-119-20, P-122-9): the owner has been told of it and has time to say no.
- **A blocked account keeps what it has** until it is not blocked any more.
- **No SMS goes to that number while it waits.** Staff see its last four digits, to
  find the account of somebody who calls.
- **The rule about reviews (D-134) outlives it:** a keyed hash of what was taken off
  is kept, only for that.
- **The database** still refuses to change a Telegram account to another, and lets go
  of one only for a request whose time has come.

### 2. A digital order that was said to be paid

Where the buyer asked MarkX for help (D-132), staff can now:

1. **mark the report as looked at.** The buyer reads that they have. The order stays
   in the list, below the ones nobody looked at, and comes up again after 7 days;
2. **write to both sides in the order,** as in D-134: buyer, shop and staff read the
   same, and both can answer. What the buyer wrote to MarkX alone stays there;
3. **end the order with a reason.** Both are told, read the reason and can answer it
   for 7 days. The page says that MarkX never held the money, and who has to give it
   back. What was held for the order is free again.

**Staff can never record a payment, release the item or move money.** If the shop
records the payment at the very moment staff end the order, one of the two happens.

### 3. PROVISIONAL values, seven

| Id | Value | Why |
| --- | --- | --- |
| P-135-1 | It can be called back for 7 days | Named by the founder |
| P-135-2 | The phone number that came with the Telegram account goes with it; a staff account keeps its Telegram | The careful way (section 1) |
| P-135-3 | A report that was looked at comes up again after 7 days | Nobody forgets it, and it does not hide new ones |
| P-135-4 | Both sides can answer for 7 days after staff ended an order | The same time as for "Did you get this order?" |
| P-135-5 | One member of staff can end a request while it waits | It keeps what was; taking off is what needs two |
| P-135-6 | An account without orders cannot be checked by staff, as for recovery | There is nothing only its owner would know; the person can make a new account |
| P-135-7 | A request that waits for staff ends after 30 days | Nobody keeps it open for ever; it can be asked again |

### 4. The existing tests that were changed

| Where | What changed |
| --- | --- |
| `tests/conftest.py` | The fixture that switches email on also does so for the new part |
| `tests/api/test_d130_the_owner_is_told.py` | The list of what goes by email has two messages more, held to the same words |
| `tests/worker/test_worker.py` (2), `tests/db/test_protection.py` | One job and one table more |
| `account-words.test.ts` and its list, `pages.ts`, `notifications.test.ts`, `telegram-sign-in.test.ts`, `digital-pay.test.ts` | Twelve refusals, one page, six messages, one reason and one field more |
| Journey `every-page-a11y` | One page more |

### 5. New tests

`tests/api/test_d135_telegram_off_for_good.py` (29) and
`test_d135_staff_and_a_paid_digital_order.py` (8), and the journeys `telegram-off` and
`staff-ends-digital` (English and Amharic, on a phone and a desktop screen, with the
accessibility check). They fail on the code before D-135.

### 6. What the independent review found, and what was done

One independent review, then a check of the repairs. Repaired, each with a test:

- a new address or password has to stand for some days first;
- a sign-in in the Mini App at the very moment it begins does not stay;
- a request that waits for staff ends with a new password, can be taken back with the
  password, and ends after 30 days; the owner is told when it is asked and when it ends;
- no SMS to the number while it waits; nothing is cut, and the email is not given up,
  for a blocked account; where the server may send no email, staff agree first;
- the words where no email was sent; the rule about reviews afterwards;
- the job takes the accounts in the same order as everything else;
- tests for the rules that no test held.

The check of the repairs found that the first version let a request for staff be ended
by a sign-in alone, that an SMS tried again could still go to that number, and that the
rule about reviews forgot the number on an order. All three are repaired, each with a
test.

### 7. What remains

- The seven values, for the founder to confirm.
- **Somebody who cannot sign in at all** (their number is on an account that belongs to
  another Telegram account, and they have no password) is still told to contact
  support, and staff have no tool for them: they make a new account with another
  number. A phone number proves nothing (rule 2a of D-101).
- MarkX cannot check a payment's reference with telebirr or a bank, and cannot give
  money back.
- **UNKNOWN:** whether the bot's message reaches a Telegram account that has blocked
  the bot (it does not, and MarkX does not try again); how the messages look on a real
  phone; a native speaker's review of the Amharic.

**Where:** `apps/api/markx/accounts/telegram_removal.py` (new),
`recovery_codes.py` (`telegram_removal_waits`), `orders/paying.py`, `orders/talk.py`,
`orders/aftercare.py`; `migrations/versions/20261224_1200_a_telegram_account_taken_off_for_good.py`;
`apps/web/src/components/TelegramOff.tsx`, `KeepTelegram.tsx`,
`admin/TelegramRemovals.tsx`, `admin/ReportForms.tsx` (new); pictures, the bot's words
and the email: `docs/design/screenshots/telegram-off.md`.

## D-136 The main journeys in other browsers and on a small, slow phone (the founder's request of 23 December 2026, second of that day, part 4)

**Asked for by the founder on 23 December 2026, built the same day** as part 4, the
last. Branch `claude/modest-albattani-t6v1dd-part4`, from `main` at `57bac73`. No
migration. **Nothing deployed; no account, no paid resource, no money.** Two
PROVISIONAL values, P-136-1 and P-136-2, and no new question.

### 1. What runs now on GitHub

One new journey, `e2e/main-journeys.mjs`, does on the pages what most people do: an
account with an email address, made, signed out and in again; a phone found by its
name and ordered, as a member and as a guest; the shop accepts, packs and sends it and
types the buyer's code; Telegram with its number, its code and a new account; a digital
item from "Where to pay" to the key. On every page nothing may be wider than the
screen, and every button, field and link that stands alone is at least 44 pixels.

It runs three times, at the same time, beside the journeys that were there, each on a
runner and a fresh demo database of its own:

| Job | What it is | It takes |
| --- | --- | --- |
| WebKit | The engine of Safari and of every browser on an iPhone, with an iPhone 13's screen | about 3 minutes |
| Firefox | A window as wide as a phone, with a touch screen | about 2 minutes |
| A small, slow phone | Chromium, 320 pixels wide, a processor six times slower, a slow 3G network | about 5 minutes |

The other browser journeys take about 20 minutes, so a pull request waits no longer
than before.

### 2. What did not work, and is repaired

- **WebKit and Firefox:** the main journeys worked in both without a repair of MarkX. One
  note of WebKit's own, about a question that the next page cut off, is passed over in
  that job; every other error still fails it.
- **On a slow network "Continue with Telegram" could throw a person back to the
  start.** The page asks whether a sign-in is waiting in this browser; when that answer
  came after the new link, it took the link off the page. An answer to an earlier
  question changes nothing now, there and where Telegram is connected on the account
  page. The journey holds that answer back each time, in all three jobs.
- **A button pressed in the first seconds did nothing.** On the slow phone a page is
  there after about a second and its scripts after about five; what was pressed between
  was lost, and a form lost what was typed. Now the last press waits, marked; when the
  page answers it is told what was typed and chosen, and the press is done, once: under
  1 KB at the top of every page (`lib/early-press.ts`). A link pressed after it takes it
  back. The journey makes an account, fills a cart and signs a shop in that way in all
  three jobs. Links, search and filters never needed a script. To make room for it the
  account and an order send the browser only the words that their buttons need.
- **A price longer than any price** in the address of the API's search was an error; now
  it finds nothing dearer. The page itself already left such a number out.
- **Nothing was too wide or hard to press at 320 pixels.**

### 3. How fast it is on the slow phone

What a person came for is on the screen within about 3 seconds on every page that is
opened, and after signing in with email and placing an order. The first page of a visit answers a
press after about 5 seconds, when its scripts have arrived, and does then what was
pressed before; the pages after it answer at once. The checks allow 15 seconds for a
first page and 8 for the others.

### 4. PROVISIONAL values, two

| Id | Value | Why |
| --- | --- | --- |
| P-136-1 | The small, slow phone: 320 pixels wide (named by the founder), a processor six times slower than GitHub's, 400 kilobits a second with a delay of 0.4 seconds | Chromium's own "Slow 3G"; a cheap phone of some years ago |
| P-136-2 | At most 15 seconds for the first page of a visit and 8 for each other one | Well above what is measured, so that it fails only when something has become much slower |

### 5. What this proves, and what only a real phone can prove

**It proves** that the main journeys work from the first press to the last in the
engines of Safari and Firefox, that nothing on these pages is too wide or too small at
320 pixels, and that they can be done on a slow network with a slow processor.

**This WebKit is not Safari itself:** it is the newest engine, built for the computers
of GitHub. An older iPhone has an older engine, and other letters and films.

**Only a real phone can prove:** how Safari on an iPhone itself behaves (its keyboard
over a field, its bars, its zoom, "Add to Home Screen", what it forgets after some
days); going to the Telegram app and back; the camera and photos from it; copying a
number with one press and pasting it into telebirr; the letters of Amharic on that
phone; a screen reader (VoiceOver, TalkBack); a real carrier's network, which comes and
goes. A processor slowed down on a fast computer is not a cheap phone either: its
memory is not small.

### 6. The existing tests that were changed

`tests/api/test_search.py`, `test_filters`: it also asks for a price longer than any
price. The journey `telegram-off` (D-135) waits until the page takes the next action
before it types: it had typed while the page was being read again, and failed for that
on `main` twice, before a third run of the same commit passed. It checks what it did before. Nothing else. New:
`lib/early-press.test.ts` (8).

### 7. What the independent review found, and what was done

One independent review, then a check of the repairs. It found no weakened test. Repaired:

- the press in the first seconds, which the journey had waited around (section 2);
- a sign-in that was waiting was not found again when a new start failed;
- the time limits did not cover signing in, placing an order and loading again;
- two checks of the journey could have checked nothing without saying so;
- three sentences here that said more than was proved.

The check of the repairs found that a form whose text the page keeps itself was sent
empty when it was filled in too early (the number a shop signs in with), and that a
press at the very moment the page wakes counted twice. Both are repaired, each with a
test.

### 8. What remains

- The two values, for the founder to confirm.
- The main journeys run in English there; both languages are tested in Chromium.
- Of several presses before a page answers only the last is done, and that it waits is
  shown, not said aloud by a screen reader.
- **UNKNOWN:** whether "Copy", pressed before the page answers, works in Safari.
- **UNKNOWN:** all that section 5 names as provable on a real phone only.

**Where:** `apps/web/e2e/main-journeys.mjs`, `src/lib/early-press.ts`,
`src/components/EarlyPress.tsx` (new), `.github/workflows/journeys.yml`
(the job `main-journeys`), `apps/web/src/components/TelegramSignIn.tsx`,
`TelegramConnection.tsx`, `src/lib/order-words.ts`, `account-words.ts`,
`apps/api/markx/search/router.py`.

## D-137 What the second look left: pictures that are really gone, old program files, and six small repairs (the founder's request of 23 December 2026, third of that day, part 1)

**Asked for by the founder on 23 December 2026, built the same night** as part 1 of
seven. Branch `claude/focused-heisenberg-kkv4kz-part1`, from `main` at `570df14`.
**Changes** D-062, D-090, D-106 and D-114 where they said that no feature removes a
file. One migration (`0043`: two empty columns; no row changes). **Nothing deployed;
no account, no paid resource, no money.** Five PROVISIONAL values, P-137-1 to
P-137-5, and no new question.

**The founder accepted on 23 December 2026, as they are, the 24 values that were
PROVISIONAL until now: P-133-1 to P-133-7, P-134-1 to P-134-8, P-135-1 to P-135-7,
P-136-1 and P-136-2.** They are decided and need no more confirming.

### 1. A picture that was taken down is gone for everybody

- **The public copies leave the public store** when staff or a shop take a picture
  down, and those of all photos of a listing while staff have the listing down (or
  have archived it). The private original, the row, who did it and why stay.
- **They come back with the listing,** drawn again from the original, at the same
  address and with the same bytes. A photo that is still being prepared when staff
  take its listing down never becomes public.
- **What a shop offers of a shared product is a listing too:** while staff have that
  offer down, the shop's own photos of the product are not on its page and not in
  the public store. MarkX's own pictures of the product stay.
- **The shop and the staff still see such a photo** on their own pages, through a link
  of five minutes that opens only for the person it was made for.
- **A logo** that its shop replaced or took down goes to the private store.
- **Nothing is lost:** a copy is removed only once its original is found; none is
  removed while a backup is being made, however long that takes; a pass that ended
  halfway is put right by the next one, or by the daily job when it was given up.
- **What was taken down before this version goes too:** a daily job finds those
  pictures, the listings that staff archived and the logos that no shop shows.
- **What a buyer bought stays on the order,** without the photo while the listing is
  down. A listing that its shop ended keeps its photos for that reason.

**How long a copy may still come from a memory on the way.** A browser, a carrier's
proxy and Google's own network may keep a public picture as long as MarkX allowed it
when the picture was stored, and nobody can make them forget it earlier. It is
one day for every picture stored from this version on (P-137-3). What somebody has saved, nobody can take back.

### 2. Program files of old versions

After a deployment that was verified, `deploy.sh` removes the three images of all but
the last three releases that ran on the server. It names each image it removes, never
by force, and touches no volume, backup, setting, code or build cache. When it is not
sure which releases to keep, it removes nothing.

### 3. Six small repairs

1. **Letters that nobody sees** (zero-width spaces, joiners, soft hyphens, fillers and
   their like) count for nothing in the check for things never sold.
2. **The record of actions** keeps the old and the new words of a listing or product,
   for each text that changed, whoever changed it.
3. **The zero character** in an address is "not found", after the question mark "not
   valid", and "not valid" in what is sent. A journey tries it in every word of every
   address of the site.
4. **A screen reader says that a press waits** when a button is pressed before the page
   is ready (D-136), and falls silent when it is done or taken back.
5. **"You can answer there for 7 days"** on an order that staff ended goes when the
   seven days are over. The reason stays to be read.
6. **The operations watch** warns when taking a Telegram account off (D-135) has waited
   for more than three hours for its email.

### 4. PROVISIONAL values, five

| Id | Value | Why |
| --- | --- | --- |
| P-137-1 | A listing that staff archived has no public photos either; one that its shop ended keeps them | Archived by staff is taken down for good; orders keep the photo of what was bought |
| P-137-2 | A shop's own photos of a shared product go with its offer that staff took down, also while another version of it is on sale | The careful way; the shop can ask staff |
| P-137-3 | A public picture may be remembered for one day | Long enough to spare a phone's data, short enough for a takedown |
| P-137-4 | Staff are told after three hours without the email | A mail server that is busy needs less |
| P-137-5 | The last three releases stay on the server | Named by the founder |

### 5. The existing tests that were changed

| Where | What changed |
| --- | --- |
| `tests/api/test_pictures.py`, `tests/storage/test_object_store.py`, `test_gcs_files.py` | A public picture is remembered for a day, not a year; the first of them now checks the whole line |
| `tests/api/test_d133_second_look.py`, `test_a_listing_that_staff_took_down_is_shown_to_nobody` | After the takedown is lifted the worker makes the copies first; then the page is there, as before |
| `tests/worker/test_worker.py` (2) | One job more in their lists |
| `tests/api/test_d135_staff_and_a_paid_digital_order.py`, the journeys `staff-ends-digital` and `main-journeys` | They check more: the end of the seven days, and what is said aloud |
| `early-press.test.ts`, `digital-pay.test.ts` | Their made-up page and order have what the new code reads; new cases |

### 6. New tests

`tests/api/test_d137_what_the_second_look_left.py` (39), `tests/unit/test_ids.py` (3), `tests/deployment/test_d137_old_images.py`
(7), one in `tests/storage/test_backup_recovery.py`, two checks in the rehearsal of a
deployment, and the journeys `taken-down` and `zero-character`. They fail on the code
before D-137.

### 7. What the independent review found, and what was done

One reviewer stopped the worker, the store and the backup at the wrong moments, took 18
rules out one by one and read every place that gives a picture's address. It found no
deadlock, no place that gives the address of a picture that is out, and no weakened test.
Repaired, each with a test:

- a takedown that ended halfway and was then lifted, or the other way round, was never
  put right. The row is written first now, and the store is compared each time;
- a takedown was given up when a backup took more than an hour. It waits now;
- listings that staff had archived before, and those their shop had ended first, kept
  their photos;
- three more kinds of letters that nobody sees;
- the staff's list of products without a photo named those that staff had taken down;
- eleven rules that no test had noticed have one now.

The check of the repairs found that a deletion which the store refused for hours was then
never found again (the daily job looks for it now), and five rules still without a test
(they have one).

**An old test that failed by chance** (`test_one_bad_message_does_not_block_the_rest`, on
`main` too): keys made in the same millisecond had no order, so messages written together
could leave in any. Keys rise within a process now (`core/ids.py`), and the test is as it
was.

**On GitHub** two checks failed on the way, both from this change: journeys that look for
the first "status" on a page found the new line for screen readers (it is announced
without that role now), and the help of `deploy.sh` ended one line too early.

### 8. What remains

- The five values, for the founder to confirm.
- **Going back to an older release is not backward-compatible for the backups.** The
  release before this one expects every public copy: once one has been taken out, each
  backup it makes is "incomplete", with its alert, until this version runs again
  (`docs/runbooks/rollback.md`).
- The messages about an order that staff ended still say "for 7 days" in the list of
  messages, where each has its date.
- **UNKNOWN:** how many pictures were taken down on the live server before; a native
  speaker's review of the Amharic.

**Where:** `apps/api/markx/images/copies.py` (new), `images/service.py`,
`images/selectors.py`, `catalog/visibility.py`, `core/ethiopic.py`, `core/http.py`,
`ops/checks.py`, `backup/runner.py` (the lock), `backup/references.py`;
`migrations/versions/20261224_1500_public_copies_that_are_taken_out.py`;
`core/ids.py`; `infra/production/deploy.sh` (`remove_old_images`); `apps/web/src/lib/early-press.ts`;
pictures: `docs/design/screenshots/taken-down.md`.

## D-138 Backups that prove themselves: one of everything comes back byte for byte, a weekly check, and six old findings closed (the founder's request of 23 December 2026, third of that day, part 2)

**Asked for by the founder on 23 December 2026, built the same night** as part 2 of
seven. Branch `claude/focused-heisenberg-kkv4kz-part2`, from `main` at `37f1238`.
**Builds on** D-094, D-096, D-105, D-111 and D-133. **Closes** BK-8, BK-11, BK-13, BK-14,
BK-15 and BK-16 of the audit of 19 November 2026 (BK-10 was closed by D-133). BK-9, BK-12
and BK-18 stay as they are: they need the server or the founder. No migration. **Nothing
deployed; no account, no paid resource, no money.** Four PROVISIONAL values, P-138-1 to
P-138-4, and no new question.

### 1. The rehearsal brings back everything

- `scripts/one_of_everything.py` puts a row into every table that has none, and one file
  of every kind into the stores. `drill --everything` then backs all of it up, brings it
  back and compares it with the original: **95 tables, all their columns, as PostgreSQL
  writes them out, and 9 kinds of file, byte for byte.** GitHub does it with every pull
  request.
- A column that no row has a value in would prove nothing, so 136 of those get one as
  well. 98 stay empty, because a rule of their table asks for more than one column can
  tell; the script prints their names. Every type of column is among those with a value.
- **Something new cannot be forgotten.** The kinds of file stand in one list
  (`markx/core/files.py`, `KINDS`), and the application's stores refuse a file of any
  other kind, so a new one fails at its own first test. The rehearsal fails for a kind
  without an example, a stored file of a kind that is not in the list, a column of the database that is named
  like a file's and that nobody has decided about, and a table without a row. A new table
  gets its row by itself, worked out from its columns and rules; where that is not enough,
  the script says which rule asks for more.

### 2. The six findings

| Finding | What happens now |
| --- | --- |
| BK-8 | On a real server a backup place whose address is this server's, the site's, or in a private network is refused, at the start and by each run |
| BK-11 | Once a week, after the night's backup, sets are read completely: the newest, which must be the last this server wrote down; the older one that was read longest ago; and each that was found damaged before. Every byte is compared with the checksum of the day it was written. Written down in `backup_runs`; a failure is tried again every night, a damaged set stays an alert until it reads well or is gone, and the next backup uploads a damaged file again |
| BK-13 | After each backup a request without credentials asks for the manifest and the dump. If one is given, that is a critical alert |
| BK-14 | Every page of unfinished uploads is cleared, not only the first |
| BK-15 | What is not encrypted counts nothing and names no table. The counts are in a piece of their own, encrypted like the rest, that the signed manifest names |
| BK-16 | A restore that breaks off, whatever the reason, removes its half database and says FAILED; a report lies there before it begins |

**A doubt never stops a good backup:** an address that cannot be looked up, a privacy
question without an answer, a file with nothing to compare it with, a check that broke
off: each is an alert of its own, and the backup counts.

**The weekly check opens nothing,** because the key that opens the sets does not belong on
the server. It proves that the bytes are still the ones that were checked; the rehearsal
and the monthly drill prove that they can be opened. It reads piece by piece, takes no
lock and needs no more memory for a large set.

### 3. The sets that exist already

They are verified, restored, checked every week and kept by retention as before; tried
with a set made by the version before this one. The key that opens them is the same.
**A set made from now on needs this version or a newer one to be restored,** and the drill
on the recovery machine has to use it too.

### 4. PROVISIONAL values, four

| Id | Value | Why |
| --- | --- | --- |
| P-138-1 | Two sets once a week | Named by the founder |
| P-138-2 | After 10 days without a weekly check that ended well staff are told, counted from the first backup of this version | One missed night is no reason |
| P-138-3 | The list of blobs has at least 1,024 lines, then the next power of two | The list says at most in which range the number of files lies |
| P-138-4 | A weekly check ends after six hours | It must not keep the next night's backup waiting |

### 5. The existing tests that were changed

| Where | What changed |
| --- | --- |
| `tests/storage/test_backup_rn.py` (its helper `_blob_keys`) | It leaves out the names in the list that are no blobs. No check changed |
| `tests/storage/test_gcs_files.py` | Two tests stored files under made-up names (`sellers/`, `c.png`), which the store refuses now; they use a real kind's name (`seller-documents/`). No check changed |
| `drill.py`'s own fault "the manifest edited" | It edits a time, because the number of rows is not in the open any more. It must be refused as before |

The CI step of the drill compares everything instead of six sample files, and checks
three lines more of its report.

### 6. New tests

`tests/storage/test_d138_backups_that_prove_themselves.py` (24),
`tests/unit/test_d138_backup_place.py` (16), six in `tests/api/test_backup_monitoring.py`, one in
`tests/unit/test_backup_retention.py`, one in `tests/storage/test_backup_gcs.py`. They fail on the code before D-138.

### 7. The independent review

It found eleven things to repair before the merge, and each has a test now: an alert about
a damaged set closed itself the next night; old sets were read once and never again; what
was found was lost when the check broke off; a damaged file was counted as good by the
next backup; two lists side by side told the made-up names from the real ones; a new kind
of file could be stored without anybody noticing; a newest set whose manifest had gone was
not missed; a full disk could empty the report of a restore; a database that was only half
made stayed behind; the first days on a server gave a false alarm; and two of the new tests
could fail by chance, when two backups fell into one second. The check of these repairs
found three more: a connection that broke in the middle of an object made the service
forget what it had found; the note that proves a damage was thrown away with it, and with
it the alert about a file written again (RN-1); and `drill --seed-sample-files` used a name
that is no kind of file. The review's wish that empty columns be
filled as well was followed (section 1).

### 8. What remains

- The four values, for the founder to confirm.
- **UNKNOWN:** how long the weekly check takes on the real bucket, and whether Google asks
  money for reading so much (within one region it is said to be free; not checked).

**Where:** `apps/api/markx/backup/weekly.py`, `place.py`, `contents.py` (new), `manifest.py`,
`runner.py`, `restore.py`, `destination.py`, `references.py`, `__main__.py`;
`apps/api/markx/core/files.py` (new), `core/storage.py`;
`apps/api/scripts/one_of_everything.py` (new); `ops/checks.py`; `.github/workflows/ci.yml`;
`infra/production/compose.yaml`; `docs/runbooks/backup-and-restore.md`.

## D-139 A shop never disappears without a warning (the founder's request of 23 December 2026, third of that day, part 3)

**Asked for by the founder on 23 December 2026, built the same night** as part 3 of
seven. Branch `claude/focused-heisenberg-kkv4kz-part3`, from `main` at `391e9f3`.
**Builds on** D-029 (a price nobody confirmed for `offers.stale_after_days` hides the
product), D-092, D-102, D-122, D-124 and D-130. One migration (`0044`: two new, empty
tables and two empty columns; no row changes). **Nothing deployed; no account, no paid resource, no money.**
Seven PROVISIONAL values, P-139-1 to P-139-7, and no new question.

### 1. What the shop is told

- **Three days before, one day before, and when it has happened:** how many of its
  products, on which day, and that one press keeps them or brings them back. Counted in
  days of the calendar in Addis Ababa.
- **One message for all its products, at most one a day, between 8:00 and 20:00.** When
  some are hidden and others will be, one message says both.
- **In MarkX, and in Telegram** with the button "All my prices and stock are still right"
  and a link to the shop's products, to the owner and to every member who may change
  offers. The button is the one the bot has had since D-102: it confirms every shop in
  which that person may change offers.
- **By email to an owner without Telegram** whose address is confirmed. It counts as a
  notice of D-130: inside their part of the day's total and the account's share, and at
  most half of that part, so that what changed about somebody's sign-in has room.
- **The top of the Seller centre says the same,** with the same button, from the day of
  the first warning on, to whoever may confirm.

- **Nothing is hidden unannounced.** The job that hides products waits for one whose shop
  was not told on an earlier day: the worker had stood still, or staff had shortened the
  time. Such a shop is told in the morning, and the product goes the day after.
- **When staff change how long a price may stand,** the warnings begin anew.

### 2. Who is told nothing

- A shop that is suspended or closed, or has nothing that a buyer could order: an
  approved product with a piece free, one made to order, or a digital one.
- A shop whose new orders are paused for an unpaid bill: buyers see none of its products
  then. What was hidden meanwhile is said on the day it sells again.
- **A shop that has confirmed since.** Telegram and email ask again at the moment of
  sending: they say the numbers of that moment, or nothing.

### 3. Nothing goes out twice

- One row for a shop and a day (`price_reminders`), and what each product was told about
  (`price_reminder_offers`), are written with the messages in one transaction. A worker
  that stops in the middle has done all of it or none.
- A message that may have reached Telegram or the mail server is not sent again. That is
  other than for orders (D-034), where one too many is better than one too few: here the
  Seller centre says it all the time, and staff see the shop among those to call.
- A message that the worker comes to after 20:00 waits for 8:00 and is that day's message
  then; it is dropped when the day has something new to say, which a new one says.

### 4. Staff: "Shops to call"

A page for the roles that handle cases (super administrator, operations, support): the
shops with hidden products, or with some that will be within three days, the longest
hidden first, since when, the shop's number and its owner's name, whether the owner has
Telegram, and when MarkX last wrote. That somebody opened it is written down, once an
hour (as D-133 does for orders). **Nothing on it confirms a price: it stays the shop's own
word.**

### 5. PROVISIONAL values, seven

| Id | Value | Why |
| --- | --- | --- |
| P-139-1 | Three days before and one day before | Named by the founder. A price that may stand for two or three days is only warned about one day before; for one day, not at all (said at the setting) |
| P-139-2 | Between 8:00 and 20:00, Addis Ababa | Named by the founder |
| P-139-3 | A shop paused for an unpaid bill is not told until it sells again | It has nothing on sale |
| P-139-4 | A shop whose products were hidden before this version is told once, on the first day of it | Otherwise it would never hear why |
| P-139-5 | The list "Shops to call" is for the roles that handle cases | They already call shops and buyers |
| P-139-6 | A product whose shop was not warned stays at most seven days longer than the job first found it due | Should the messages ever fail, an old price does not stay for good |
| P-139-7 | At most half of the day's notices by email are about prices | What changed about a sign-in goes first |

### 6. The existing tests that were changed

| Where | What changed |
| --- | --- |
| `tests/worker/test_worker.py` | The list of the worker's jobs has one more; the shop is warned before its product is hidden |
| `tests/api/test_offers.py`, `tests/api/test_search_index.py` | A product is hidden only after a warning on an earlier day: the first now also checks that it is not hidden without one |
| `tests/db/test_protection.py` | The two new tables are among those the reading role may read: numbers and days, nothing about a person |
| `tests/conftest.py` (`email_on`) | Switches email on for the new module too |
| `notifications.test.ts`, `menu.test.ts`, `order-and-shop-figures.test.ts`, the journey `admin-queues` | The new messages, the new page in the menu, the summary's new part |

None checks less than before.

### 7. New tests

`tests/api/test_d139_a_shop_is_told_before_its_products_are_hidden.py` (32), two in
`notifications.test.ts`, and the journey `prices-confirmed`. They fail on the code before
D-139.

### 8. The independent review

It found eight things to repair before the merge, and each has a test or a step of the
journey now: a message that waited for the morning and the new day's came both; a longer
time brought no new warning; the staff's list could name a day in the future; products
were hidden unannounced after the worker had stood still; emails about prices could take
the room of notices about a sign-in; three texts promised a next message that does not
come; a shop with more than 13,000 products could not be told; and what the press did
vanished with the box. The check of these repairs found two that were half done: a
strongly shortened time still hid at once, and "hidden since" moved when a shop touched a
hidden product. Both have a time of their own now, which only the job writes.

### 9. What remains

- The seven values, for the founder to confirm.
- Whether a shop reads its messages: MarkX knows only that Telegram took them.

**Where:** `apps/api/markx/offers/reminders.py` (new), `offers/models.py`,
`offers/router.py`, `notifications/delivery.py`, `texts.py`, `email_texts.py`,
`telegram_bot/keyboards.py`, `performance/service.py`, `worker/jobs.py`,
`worker/outbox.py`; `apps/web`: the Seller centre's first page, `admin/(desk)/shops-to-call`,
`lib/notifications.ts`. The pages and the bot's words:
`docs/design/screenshots/prices-confirmed.md`.

## D-140 Who asks for a product gets an answer (the founder's request of 23 December 2026, third of that day, part 4)

**Asked for by the founder on 23 December 2026, built the same night** as part 4 of
seven. Branch `claude/focused-heisenberg-kkv4kz-part4`, from `main` at `25d5b30`.
**Builds on** D-064, D-083, D-114, D-133 and D-134. One migration (`0045`: new columns on
`product_requests`, one new table; the requests that exist get their words in the form
that is compared when the list is first opened). **Nothing deployed; no account, no paid resource, no money.** Four
PROVISIONAL values, P-140-1 to P-140-4, and no new question.

### 1. Staff: "Products people ask for"

- **The same words are one line,** however they were typed (small and large letters,
  punctuation, letters that sound the same), with how many people asked, when first and
  when last. What most people ask for comes first. A plus or a sharp makes another product
  ("S23" and "S23+"), and a request in other words shows its own.
- **People are counted, not presses:** by account, else by number, else by the network the
  request came from, kept as a keyed hash. Several people behind one network count as one.
- **One answer for all who asked for the same** and had asked when the page was read:
  "MarkX has it now", with a product that buyers can order (D-144), or "not yet"; each with a short
  note if staff write one. Whoever was signed in is told in MarkX, with their own words and
  the note, and in Telegram, without them. The first leads to the product, and nobody can
  send it for a product of their own shop (the rule of D-098).
- **Whoever only left a number waits for a call.** They stay under "To call", also after an
  answer, until staff mark that they called.
- When there are more lines than the page shows, it says so.

### 2. The phone number

- No list has a number, an email address or a messenger's name in it, also not one that
  somebody wrote into their words, for any role (`core/reach.py`: one rule for hiding and
  for refusing). **A role that sees how to reach a buyer in an order (P-133-5) opens it one
  by one,** and that it was opened is written down, once an hour, as for an order.
- **90 days after the answer it is taken off,** also out of the words; the request stays,
  and still counts as the same person.

### 3. Shops: "What buyers look for"

A page in the Seller centre for whoever may add products: the words that staff released,
written by staff, and how many people asked and still wait. Never who, a number, or the
details. Each leads to the search for a product to sell. Staff see what shops read now and
take it back at any time; "MarkX has it now" takes it back by itself.

### 4. PROVISIONAL values, four

| Id | Value | Why |
| --- | --- | --- |
| P-140-1 | The list is for the roles that keep the catalogue and those that handle cases; the numbers only for the latter | The first know what is missing; the second call people |
| P-140-2 | One answer goes to all who asked for the same and still wait | Nobody writes the same twice |
| P-140-3 | The number goes 90 days after the answer | Named by the founder; a setting |
| P-140-4 | After "not yet" shops still read a released wish | They may still bring it |

### 5. The existing tests that were changed

| Where | What changed |
| --- | --- |
| `tests/db/test_protection.py` | What the reading role may see: not what somebody typed, nor what staff wrote to them |
| `tests/api/test_d122_email_links.py` | One test has a clock of its own: it failed by chance on a busy machine |
| `admin-queues.mjs`, `every-page-a11y.mjs` | The staff's menu has one more line; the new pages |
| `notifications.test.ts`, the two `menu.test.ts` | The new messages and pages |

None checks less than before.

### 6. New tests

`tests/api/test_d140_who_asks_for_a_product_gets_an_answer.py` (18),
`tests/unit/test_d140_reach.py`, one in `notifications.test.ts`, and the journey
`asked-for`. They fail on the code before D-140.

### 7. The independent review

It found twelve things to repair, and the check of the repairs three more; each has a test
now. The important ones: a guest who left a number could be answered without being called;
numbers written in another way reached the lists; different products stood on one line;
people were counted by presses; and requests of before this version could stand as one.

### 8. What remains

- The four values, for the founder to confirm.
- A number that nobody answers stays until somebody does. One that was answered and never
  called is taken off with the others, 90 days after the answer.
- Whoever was told "not yet" is not told by itself when MarkX has it later.

**Where:** `apps/api/markx/search/requests.py` (new), `search/router.py`,
`catalog/models.py`, `ops/retention.py`, `notifications/texts.py`,
`telegram_bot/keyboards.py`; `apps/web`: `admin/(desk)/asked-for`, `seller/[sellerId]/wishes`,
`components/admin/AskedForms.tsx`. The pages and the bot's words:
`docs/design/screenshots/asked-for.md`.

## D-141 A shared link shows the product (the founder's request of 23 December 2026, third of that day, part 5)

**Asked for by the founder on 23 December 2026, built the same night** as part 5 of
seven. Branch `claude/focused-heisenberg-kkv4kz-part5`, from `main` at `1894430`.
**Builds on** D-048, D-062, D-107, D-113, D-124 and D-137. No migration. **Nothing deployed;
no account, no paid resource, no money.** Four PROVISIONAL values, P-141-1 to P-141-4, and
no new question.

### 1. The card of a link

- **A product:** its name, its first words (200 letters at most) and its photo, in the
  language of the link. **A shop:** its name and its own picture. **The home page, the
  categories, the search, Help and the list of things never sold:** the page's name and
  MarkX's own picture.
- **The picture is a JPEG of 1200 × 630,** drawn when a chat asks for it: the whole photo
  on white. Every chat reads that; not every one reads the WebP of the pages. No price
  and no other word stands on it. A new first photo is a new address.
- **A product that buyers do not see and a shop that does not trade have none.** A chat
  that has a card already keeps it as long as it likes.
- **What is about a person, an order, a team or the staff says only "MarkX":** no name, no
  words, no picture. A tracking page, which opens without signing in, names MarkX's own
  picture, because some chats look for one on the page when none is named. That is every page that uses `titled` (`lib/title.ts`) and all of the
  staff's; a new page of that kind gets it by itself, and a test walks through all pages.

### 2. The icon

The X of MarkX's name, a tick crossed by a short stroke (D-118), white on the site's green:
in the browser's tab, for a phone's home screen, and in the manifest. Two of its files are
asked for by browsers and phones themselves, so no page has to name them. From the home
screen MarkX opens as a normal page in the browser.

### 3. Search engines

- A product's page carries the facts they read (schema.org): name, words, photos, the
  prices of the shops that have the version it shows, whether one has it, and the rating. Only what the page
  itself says.
- `/sitemap.xml` lists every page that everybody may open, in both languages.
- **Until one setting says `allow` (`MARKX_SEARCH_ENGINES` in `compose.env`), every page
  asks search engines not to list it** (`X-Robots-Tag`). `robots.txt` closes nothing: the
  chats read it too, and a search engine must be able to read the request. The list of
  pages is named there only once they may be listed.

### 4. PROVISIONAL values, four

| Id | Value | Why |
| --- | --- | --- |
| P-141-1 | No price on a card | Named by the founder: a card stays as it was when the link was sent |
| P-141-2 | One address gets at most 240 cards a minute | Drawing one costs the server a little work; a chat asks for everybody's from a few addresses |
| P-141-3 | Search engines are asked to stay away until MarkX has a domain | Named by the founder: a temporary address would stay in their lists |
| P-141-4 | From the home screen MarkX opens in the browser | Named by the founder |

### 5. The existing tests that were changed

`title.test.ts` is as it was; what it says about search engines holds. `tsc` asked for
nothing else. No existing test changed.

### 6. New tests

`tests/api/test_d141_a_shared_link_shows_the_product.py` (8), `link-card.test.ts` (9),
`product-facts.test.ts` (3), and the journey `link-card`, which reads the pages as a chat
does. They fail on the code before D-141.

### 7. The independent review

It found five things to repair, each with a check now: the folder of the icons was not made
readable for the web server's own user; the next photo of a product could have the address of
the one before it; the facts named prices of versions that the page does not show; a long
description stood whole on the card, ten times in the page; and no test tried a shop's own
listing whose shop is suspended or that staff took down.

### 8. What remains

- The four values, for the founder to confirm.
- **When MarkX has a domain:** write `MARKX_SEARCH_ENGINES=allow` into `compose.env` and
  start the web server again (`docs/DEPLOYMENT.md`).
- **UNKNOWN:** how each chat draws the card. The tags are the ones their documents name; no
  link was sent through a real chat, because the live site does not have this version.

**Where:** `apps/api/markx/images/cards.py` (new), `images/router.py`,
`catalog/selectors.py` (`public_pages`); `apps/web`: `lib/link-card.ts`,
`lib/product-facts.ts`, `lib/title.ts`, `proxy.ts`, `app/robots.ts`, `app/sitemap.ts`,
`app/manifest.ts`, `app/icon.svg`, `public/`, `assets/brand/`; `infra/production/compose.yaml`.
The cards: `docs/design/screenshots/link-card.md`.

## D-142 A guide for shops, and help that helps (the founder's request of 23 December 2026, third of that day, part 6)

**Asked for by the founder on 23 December 2026, built the same night** as part 6 of
seven. Branch `claude/focused-heisenberg-kkv4kz-part6`, from `main` at `1fc7ea8`.
**Builds on** D-114 to D-118, D-128, D-132, D-134, D-135, D-139 and D-141. No migration.
**Nothing deployed; no account, no paid resource, no money.** No PROVISIONAL value and no
new question: the page says what the rules are and sets none.

### 1. "Selling on MarkX, step by step"

- **A page for everybody** (`/selling`), in Amharic and English, for somebody who has never
  sold online: eleven steps from opening a shop to what may never be sold, in short
  sentences. Each has one picture of the real page with made-up data, fetched only when it
  comes near.
- **It prints on a few pages of A4,** with every picture and the address and day of the
  print. "Print this page" fetches the pictures first.
- **Ways to it:** "Become a seller" (the application, and the sign-in page before it), the
  Seller centre's first page, Help, and the list of public pages.

### 2. Help

Fourteen short answers in place of five: also ordering without an account, the code at the
door, a shop that does not answer, cancelling, "Did you get this order?", paying for a
digital product, Telegram and its code, a lost Telegram account, and questions about one's
data.

### 3. Every number is the rule's own

- `GET /api/v1/help` gives the numbers, each read where the rule itself reads it: a
  setting, the fee rule in force, or the constant in the code. No sentence has a number
  written into it, but for the "six digits" of the codes; tests compare whole sentences.
- **A sentence about something that is switched off is not there:** single persons as
  sellers, the visit of a shop, orders and collection as a guest, the free months once
  their last day has passed, the fee and its cap, the hours when the whole day counts, a
  reminder or a warning that would never come, emails where none are sent. While shops need
  an invitation, both pages say so.
- **A button that is named stands on its page in the same words;** a test ties each name to
  its button in both languages.
- The pictures are drawn by `node e2e/selling-guide.mjs draw`. Whoever changes one of those
  pages draws them again.

### 4. The existing tests that were changed

| Where | What changed |
| --- | --- |
| `tests/api/test_d118_open_applications.py` | The answer of `/help` has more numbers; it checks that a change of one moves no other |
| `link-card.test.ts` | One more public page |
| `every-page-a11y.mjs`, `page-weight.mjs` | The guide is checked too, and Help weighed |

None checks less than before.

### 5. New tests

`tests/api/test_d142_the_guide_and_help_say_what_is_so.py` (6), `guide.test.ts` (8), and the
journey `selling-guide`. They fail on the code before D-142.

### 6. The independent review

It took each sentence to the code, and found nine that were false or half true, five that
did not follow a switch or a number, three faults in the Amharic, and claims in this
record that said too much. All are repaired. The important ones: a returned order that the
buyer did get costs the fee; a Telegram account is taken off by a link only with a confirmed
address; only the part of the shop that does not answer ends; and an item made to order
cannot be accepted in Telegram. The tests compared single numbers and noticed too little;
they compare whole sentences now.

### 7. What remains

- **For the founder or a lawyer to add,** because the code knows nothing of it: what a shop
  has to give back and when, a guarantee, the law on selling at a distance, taxes and
  receipts, and terms of use. The guide promises none of it.
- The support contact (`support.contact`) is still empty. Help says so. One answer (a lost
  Telegram account) and one step of the guide (a new code) send people to MarkX.
- The pictures show the numbers of the day they were drawn. The page says that the numbers
  in the text are the ones in force.
- A native speaker's look at the Amharic.

**Where:** `apps/api/markx/help/router.py`, `help/schemas.py`, `billing/founding.py`
(`offered`); `apps/web`: `lib/guide.ts`, `app/[lang]/(shop)/selling`, `(shop)/help`,
`components/PrintButton.tsx`, `public/guide/`, `e2e/selling-guide.mjs`. The pages:
`docs/design/screenshots/selling-guide.md`.

## D-143 Somebody looks from outside (the founder's request of 23 December 2026, third of that day, part 7)

**Asked for by the founder on 23 December 2026, built the same night** as part 7 of
seven. Branch `claude/focused-heisenberg-kkv4kz-part7`, from `main` at `e9d95bb`.
**Decides the first half of F-18:** the founder decided it with this request. A separate
monitor and the Telegram group for staff stay open. No migration. **Nothing deployed; no
account, no paid resource, no money.** No PROVISIONAL value: every number is the founder's.

### 1. GitHub looks at the live site

- **Every half hour** GitHub opens the home page, `/api/v1/healthz/ready` and
  `/api/v1/healthz/worker`, and reads the last day of the certificate. It only reads
  (`.github/workflows/outside-check.yml`, `.github/scripts/outside_check.py`).
- **When something fails it looks again after five minutes.** When it fails again, one
  issue is opened in this repository, "MarkX does not answer", in English and Amharic: what
  failed, since when, and what to do first (`docs/runbooks/deploy.md`, "When the site does
  not answer"; for a certificate that has ended, `tls-certificates.md`). When other things
  fail than before it says that there, too. When all is well it says so and closes the
  issue. A certificate that ends in less than fourteen days has an issue of its own.
- **One place has 40 seconds:** a site that sends a byte now and then has not answered.
- **Never two open at once.** An issue is known by an unseen mark in its text, and only
  when GitHub's own robot wrote it: everybody can write one in a public repository.
- **The address stands in one place,** `MARKX_SITE` in the workflow.
- **It may read the code and write issues, nothing else;** it runs on `main` only and never
  in a copy of the repository; it has no password and no token but the one GitHub gives
  each run.
- A red run means that the check itself is broken. A site that does not answer is said by
  the issue.

### 2. The ready-made actions

Every action in every workflow is the newest version and is named by its exact commit:
`checkout` 7.0.1, `setup-node` 7.2.0, `upload-artifact` 7.0.2, `download-artifact` 8.0.2,
`setup-uv` 10.4.2. The checks themselves are the same. A test refuses an action that is
named in another way.

### 3. New tests

`tests/deployment/test_d143_somebody_looks_from_outside.py` (21): the check against a small
site of its own that answers, fails and comes back, and against a stand-in for GitHub's
issues. Never the live site. No existing test changed; the certificate that the tests make
(`tests/standins/smtp.py`) can end on a chosen day now.

### 4. The independent review

It found six things to repair, and the check of the repairs two more, each with a test or
in the runbook now. The important ones:
the check looked for "MarkX" on a home page that says it in Amharic, and would have raised
an alarm at every look; a worker that failed hid a whole site that failed later; a site that
sends a byte now and then kept the check waiting until it was cut off without an alarm; and
a certificate that has ended was told as a server that does not run.

### 5. What remains

- **F-18, second half:** a separate monitor (GitHub itself can fail or be late), and the
  Telegram group for staff.
- **Who hears of an issue:** GitHub sends an email to whoever watches the repository. The
  founder has to switch that on once ("Watch", "All activity" or "Issues").
- GitHub switches the clock off when nobody has worked in the repository for 60 days, and
  writes before it does.

**Where:** `.github/workflows/outside-check.yml`, `.github/scripts/outside_check.py`,
`.github/workflows/ci.yml` and `journeys.yml` (the versions), `docs/runbooks/deploy.md`.

## D-144 The last look at all seven parts together (the founder's request of 23 December 2026, third of that day)

**Asked for by the founder on 23 December 2026:** after the seven parts, somebody who had
built none of them read everything from `570df14` on as one change, with only the
founder's message and the code. Branch `claude/focused-heisenberg-kkv4kz-part8`, from
`main` at `6a40a73`. No migration. **Nothing deployed; no account, no paid resource, no
money.** One PROVISIONAL value, P-144-1, and no new question.

### 1. What one part did not know of another, and is repaired

- **"Hidden" was not what happens (D-139, D-142).** When nobody confirmed a price, the
  price and the way to order go; the product's page stays. The messages, the emails, the
  Seller centre and the staff's list said that buyers cannot see the product. They say now
  that it is off sale and that buyers can no longer order it.
- **A product that is off sale everywhere for that reason has no photo on a link's card,**
  and no list for search engines names it, until a shop confirms (D-141). Its page names
  MarkX's own picture meanwhile.
- **"MarkX has it now" needs a shop that sells it (D-140).** The page of a product was
  enough before. Now somebody has to be able to order it at that moment.
- **A number among somebody's words is left out of the message too** that tells them the
  answer; the message is kept longer than the request's number (D-140).

### 2. PROVISIONAL value, one

| Id | Value | Why |
| --- | --- | --- |
| P-144-1 | A product that nobody sells now because of old prices keeps its page, without a price and without "Buy" | It has been so since D-029; a buyer who comes from a saved link reads that no shop sells it now. Another rule would change search, pages and saved lists |

### 3. The existing tests that were changed

| Where | What changed |
| --- | --- |
| The tests of D-139, `notifications.test.ts`, the journey `prices-confirmed` | The new words |
| `every-page-a11y.mjs` | One page more: "What buyers look for" |
| `selling-guide.mjs` | It also checks the two pages that lead to the guide |

None checks less than before.

### 4. New tests

`tests/api/test_d144_the_parts_together.py` (3). They fail on the code before D-144.

### 5. What else was looked at

Every old test and journey that the seven parts changed was compared line by line: none is
weaker. Every point of the founder's message was looked up in the code. All tests and all
journeys ran once more on the whole.

**Where:** `apps/api/markx/catalog/visibility.py` (`off_sale_for_old_prices`),
`catalog/selectors.py`, `images/cards.py`, `offers/reminders.py` (`can_be_ordered`),
`search/requests.py`, `notifications/texts.py`, `email_texts.py`; the messages of the web.

## D-145 The front door runs with the settings of the code, and what the last night left (the founder's request of 24 December 2026, part 1)

**Asked for by the founder on 24 December 2026** as part 1 of four and a last check: the
first real shops, run by one person with a phone. Branch
`claude/optimistic-pascal-qubj9i`, from `main` at `b357404`. **Changes** D-091, D-103 and
D-133 (when nginx's settings reach the front door), D-137 (which pictures leave the public
store), D-139 (what happens when the bot was blocked) and D-140 (what may follow "not yet").
One migration (`0046`: three empty columns; no row changes). **Nothing deployed; no account,
no paid resource, no money.** Five PROVISIONAL values, P-145-1 to P-145-5, and no new question.

**The founder accepted on 24 December 2026, as they are, the 25 values that were PROVISIONAL
until now: P-137-1 to P-137-5, P-138-1 to P-138-4, P-139-1 to P-139-7, P-140-1 to P-140-4,
P-141-1 to P-141-4 and P-144-1.** They are decided and need no more confirming.

### 1. The front door (nginx)

- **After every deployment, every rollback and every automatic return** it runs with the
  settings that lie in `infra/production/nginx` on the server at that moment, whatever kind
  of settings changed.
- **They are tried first,** by nginx itself, in a container of their own with the real
  certificate and hostname and no port. When nginx refuses them, `deploy.sh` stops before the
  build, the backup, the database or any running part, and says what nginx said.
- **What passed is kept as a copy** in `/etc/markx/proxy-settings`, under a name made from
  its content, and the front door reads that copy. The same settings are the same name, so
  the front door is not touched; others are another name, so it is started again. Newer code
  that already lies on the server does not reach it when the server is started again.
- **It is replaced last,** once the API, the worker and the website of the release are well.
  A release that never gets well leaves it as it was. Settings that nginx accepts and that
  still leave the front door unwell are a failed deployment; the automatic return uses the
  same ones, so correct them and deploy again (`docs/runbooks/deploy.md`).
- **`deploy.sh status`** says whether it runs with the settings of the code, with others, or
  that nobody can tell (a front door that was started before this version).

### 2. The image builder's memory

After a deployment that was verified, `docker builder prune` cuts what the builder remembers
to about 3 GB. The parts used longest ago go first. It is the only thing that is ever pruned:
no image, container, volume, backup, setting or code.

### 3. The pictures of a suspended shop

- **While staff have a shop suspended,** the public copies of its listings' photos, of its own
  photos of shared products and of its logo are out of the public store, as those of a listing
  that staff took down (D-137). The private originals and the rows stay. The shop still sees
  them on its listings' pages and its settings, staff the photos.
- **They come back when staff reinstate it,** at the same address with the same bytes.
- **A listing that the shop had ended itself keeps its photos,** because buyers see them in
  their orders. A picture that is added meanwhile never becomes public before that.
- The daily job finds the shops that were suspended before this version, and what a store that
  did not answer left halfway. A backup names each picture where it lies.

### 4. Smaller things

1. **An owner who blocked the bot** gets the warning about prices (D-139) by email, when the
   address is confirmed, once, inside the limits of D-122 and D-130. Telegram is asked first
   each time, so it goes there again once the bot is allowed.
2. **The message about prices in Telegram** begins with the shop's public name.
3. **After "Not yet"** staff may still answer "MarkX has it now", under "Answered". Whoever
   was signed in and heard "Not yet" is told, once.
4. **The bills page** says about a returned sale what the guide says: it costs nothing, unless
   MarkX staff find that the buyer did get the goods.
5. **Fourteen older texts** take their number of minutes, days or photos from the rule. A test
   finds a new one that has it written in.
6. **The public pictures store:** the instructions give everybody the role "Storage Legacy
   Object Reader": whoever has a picture's address may open it, and nobody but MarkX may list
   them. Checked in Google's own document ("Make all objects in a bucket publicly readable").
7. **Pillow** 13.1.0 is not out (13.0.0 is the newest on 24 December 2026). Its exception stays
   until 15 January 2027.

### 5. PROVISIONAL values, five

| Id | Value | Why |
| --- | --- | --- |
| P-145-1 | The builder keeps about 3 GB | Named by the founder |
| P-145-2 | A suspended shop's own photos of shared products go too | D-137 counts what a shop offers of a shared product as a listing |
| P-145-3 | A shop that is closed while it is suspended does not get its pictures back | The careful way: they come back when the shop is active again |
| P-145-4 | A number left with a request goes 90 days after the first answer, whatever was said later | The careful way for a number |
| P-145-5 | "MarkX has it now" goes to everybody who asked for the same, those who heard "not yet" included, also when staff answer a newer request | Nobody is forgotten who heard "not yet" |

### 6. The existing tests that were changed

| Where | What changed |
| --- | --- |
| `test_launch_script.py` | The role of the public pictures store; two checks more |
| `digital-pay.test.ts`, `guide.test.ts` | The made-up answers have the new numbers; one check more |
| `test_d142_the_guide_and_help_say_what_is_so.py` | The answer of `/help` has seven more numbers, and each is compared with its rule |
| `test_d139_a_shop_is_told_...py` | The staff's list "Shops to call" says one number more: within how many days a product goes |
| The journeys `taken-down` and `asked-for` | One step more each |
| The journey `staff-ends-digital` | It looks for "for 7 days" on the page itself, not in the file of messages |
| The rehearsal of a restore (`one_of_everything.py`) | It has a suspended shop's logo too, in the private store |
| The rehearsal of a deployment | Twelve checks more for the front door, four for the builder |

None checks less than before.

### 7. New tests

`tests/api/test_d145_what_the_last_night_left.py` (17),
`tests/deployment/test_d145_the_front_door.py` (12), `rules.test.ts` (4). They fail on the
code before D-145, but for four that say who gets no email.

### 8. The independent review

It found nothing wrong for buyers, money, stock or sign-in. Repaired, with a
test: a shop that was suspended before this version got its pictures back by closing. The rehearsal of a
deployment had found one more before it: a release that failed could leave the front door
stopped, because it was replaced together with the rest.

### 9. What remains

- **Texts that keep their number:** checkout ("usually within 30 minutes") and taking a
  Telegram account off, on the account page (7 and 30 days), because both pages are full; the
  short answers for something that was refused (366 days, 90 days, seven days), which are
  words without a place for a number; and one text that no page shows (`orders.problemSent`).
- **Going back to a release before this one while a shop is suspended:** that release expects
  each shop's logo in the public store, so its backups say "incomplete" until this version
  runs again (`docs/runbooks/rollback.md`).
- A native speaker's look at the Amharic.

**Where:** `infra/production/deploy.sh` (`take_proxy_settings`, `proxy_settings_state`,
`cut_build_cache`), `compose.yaml`, `rehearsal/rehearse.sh`, `launch.sh`;
`apps/api/markx/images/copies.py`, `sellers/service.py`, `backup/references.py`,
`offers/reminders.py`, `notifications/delivery.py`, `texts.py`, `search/requests.py`,
`help/router.py`; `apps/web/src/lib/rules.ts`;
`migrations/versions/20261225_0900_pictures_of_a_suspended_shop.py`. Pictures:
`docs/design/screenshots/taken-down.md`, `asked-for.md`.

## D-146 MarkX tells its staff what came in, and each morning what waits (the founder's request of 24 December 2026, part 2)

**Asked for by the founder on 24 December 2026** as part 2 of four. Branch
`claude/optimistic-pascal-qubj9i-part2`, from `main` at `f4f806c`. **Builds on** D-064,
D-070, D-092, D-098, D-102, D-122, D-130, D-139 and D-145. One migration (`0047`: three new,
empty tables; no row changes). **Nothing deployed; no account, no paid resource, no money.**
Seven PROVISIONAL values, P-146-1 to P-146-7, and no new question.

### 1. At once, in Telegram

- **A shop applied, or came back with what was missing; a problem with an order was reported;
  the buyer of a digital product asked MarkX for help.** Each goes to the members of staff
  whose role opens that list (C.4, D-070): applications to the super administrator and
  operations, the other two to whoever handles cases.
- **By day only,** 8:00 to 20:00 in Addis Ababa, and at most one message an hour: what comes in
  meanwhile is in the next one, a line for each, ten at most and then a number.

### 2. Each morning at 8:30: "What waits for you"

- **Each list that has something in it,** how many, and since which day the oldest waits, the
  most urgent first; and how many of these are new since the last message. What came in at
  night stands there. When nothing waits, no message.
- **In Telegram; by email** to a member of staff without Telegram, or who blocked the bot, when
  the address is confirmed: a notice of D-130, inside the limits of D-122. The email has the
  numbers and no shop's name.
- **One place counts** (`apps/api/markx/ops/waiting.py`): fourteen lists, each with its page
  and the capability that opens it. Only what waits for *staff* counts: an application that
  waits for the shop's papers, a report that staff looked at this week, or a parcel that is
  not late, waits for somebody else. The page of accounts counts both a lost Telegram account
  to take off and a recovery code that a second member of staff must approve (P-119-21).

### 3. What it never says or does

- At most the shop's public name, the order's code and numbers: never a person, a phone
  number, an address, or words that somebody wrote. The code that writes the words refuses
  anything else. MarkX's own record of the message holds a number.
- Its buttons are links to the lists, behind the staff's own sign-in. None decides anything.
- **About a shop, an order, words or an account of the reader's own** it says that another
  member of staff must decide, by the same rule that would refuse it (D-098).

### 4. Nothing twice, nothing to somebody else

- What is told, and that it was, is one transaction. A message that may have reached Telegram
  or the mail server is not sent again (as D-139).
- Who the reader is, what the role opens and what still waits is asked again at the moment of
  sending. Whoever is switched off, blocked or has another role gets nothing, or only what
  the new role opens. A message that is not sent by 20:00 is dropped: the morning has it.
- **An outage of Telegram costs nobody the message.** One that Telegram certainly did not take
  is tried again, after the first six attempts every ten minutes, until 20:00. What comes in
  meanwhile joins the message that waits, and the hour of P-146-3 begins when it went out.
- The three tables keep only which event, which member of staff and when: numbers, no words.
  They grow by a few rows a day and are not pruned.

### 5. PROVISIONAL values, seven

| Id | Value | Why |
| --- | --- | --- |
| P-146-1 | The day's message at 8:30, Addis Ababa | Named by the founder |
| P-146-2 | Nothing between 20:00 and 8:00 | Named by the founder |
| P-146-3 | At most one message at once in an hour | Named by the founder |
| P-146-4 | When nothing waits, no message | Named by the founder |
| P-146-5 | The order: problems, operations, applications, dispatch, account recovery, requests about data, reports, shops to call, people to call, bills, new staff, products to approve, reviews, asked for | A buyer or a shop who waits for a decision stands before what only grows better with an answer |
| P-146-6 | Of the dispatch board only partner couriers' and late parcels count; of the bills only drafts | The others wait for the shop |
| P-146-7 | Whoever becomes staff after 8:30 gets the first day's message tomorrow | "Once a day at 8:30" |

### 6. The existing tests that were changed

| Where | What changed |
| --- | --- |
| `tests/worker/test_worker.py` | The list of the worker's jobs has two more; staff hear in it that a shop is to be called |
| `tests/db/test_protection.py` | The three new tables are among those the reading role may read: which shop or order, which member of staff, and when |
| `tests/conftest.py` (`email_on`) | Switches email on for the new module too |
| `notifications.test.ts` | Two messages more |

None checks less than before.

### 7. New tests

`tests/api/test_d146_markx_tells_its_staff.py` (35). They fail on the code before D-146.

**The independent review** found no way for a message to say too much or to come twice. It
found, and this part repairs: an outage of Telegram of a quarter of an hour at 8:30 ended the
day's message; the recovery codes that wait for a second member of staff were not counted;
"your own" was missing for dispatch, reports, reviews, products to approve and accounts; an
unprintable sign in one shop's name held back the whole message; nine rules had no test.

### 8. What remains

- The seven values, for the founder to confirm.
- **F-18:** the Telegram group for staff stays open. These messages go to each member of staff,
  not to a group, and say nothing about what is broken; that is the operations watch's.
- Whoever runs MarkX alone gets both messages only when their own account has Telegram, or a
  confirmed address.
- Whoever takes Telegram off their account between the writing and the sending of a message
  (seconds; in an outage of Telegram, until it is over) reads that one only in MarkX.
- A native speaker's look at the Amharic.

**Where:** `apps/api/markx/ops/waiting.py`, `ops/staff_news.py`, `ops/staff_events.py` (new),
`ops/models.py`, `notifications/staff_texts.py` (new), `notifications/delivery.py`,
`email_texts.py`, `telegram_bot/keyboards.py`, `sellers/service.py`, `orders/service.py`,
`worker/jobs.py`, `worker/outbox.py`. The bot's words: `docs/design/screenshots/staff-messages.md`.

## D-147 A shop puts up its products in one sitting (the founder's request of 24 December 2026, part 3)

**Asked for by the founder on 24 December 2026** as part 3 of four. Branch
`claude/optimistic-pascal-qubj9i-part3`, from `main` at `4cd6856`. **Builds on** D-102, D-107,
D-113, D-114, D-115, D-124, D-133 and D-142. One migration (`0048`: three new columns, empty for
every row). **Nothing deployed; no account, no paid resource, no money.** Three PROVISIONAL
values, P-147-1 to P-147-3, and no new question.

### 1. One language is enough, Amharic or English

- A shop's own product needs a title and a description in one of the two. The form and the page
  on which it is corrected begin with the language of the page; the other is folded away.
- **Both rows of `product_translations` are always there,** as before: a missing language holds a
  copy of the other one, and a copy is known by being equal. So every list, search and order goes
  on as it was, also after a return to an older version. Words that are the same in both are one
  text: a form shows it in the page's own field, whatever its letters. English words
  added to an Amharic text, or Amharic ones to an English text, are its translation, and what was
  there stays; anything else is a correction, and both follow, so that no old name is left for
  whoever reads the other language.
- Which language words are in is decided by the letters most of them have (`written_in` in
  `core/ethiopic.py`, `lib/words-lang.ts`). Where it is not the page's, the page says so to a
  screen reader (`lang`), for a product's name and description on the pages that show them; not in the
  checkout and the search box's suggestions, which stand on the pages that are full.
- **The address:** from the name when it has Latin letters; else a short one that MarkX makes,
  `p-` and seven letters and digits. No address changes with the name.
- What may never be sold is refused in whichever language is given; search finds the product on
  both sites.

### 2. The photos show at once

Small, in their order, as soon as they are chosen; choosing again adds to them, because a
phone's camera gives one at a time. "Make it the first" and "Take it out" are buttons; what they
did is read out, and the keyboard stands on those words. Each photo is made smaller when it is
chosen, one after another.

### 3. What was typed is not lost

The words and numbers are kept on that phone, for that shop, with each letter
(`lib/listing-draft.ts`): until the product is published, for 24 hours after the last one
(P-147-1), and until somebody signs out there. A list of names says which fields are kept; a
photo, a file, the private link of a digital product and the yes to the list of things never sold
are not among them. Nothing is kept once the product is published, or once somebody has signed out
in any tab.

**Never twice.** Each form has a number of its own, which goes with the product and stays with what
was typed (`products.listing_key`, as `proposal_key` of D-128, in place of the look by title and
price of D-124). MarkX makes one product of it, however often it is sent, also at the same moment,
and whatever was changed in between. The page asks for it by that number before it sends the
photos again, which cost the shop's data. When it had arrived, the page says so. When other words or
another price stand in the form by then, it asks: open the one that arrived, or publish what stands
there as another product. Nothing the shop wrote is thrown away.

### 4. The next one from the one before

After "published": "Make another like this one" and "Add another product"; the first also beside
each product under "My listings", except one that MarkX took down. It copies the category,
condition, words, price, delivery and warranty (also the handmade mark, and the days of one made
to order); not the photos, the number of pieces, a file or a private link.

### 5. "Your first steps"

At the top of the Seller centre, for whoever may change the shop's page (owner and managers): a
product with a photo; the shop's picture, address and working hours; Telegram, for anybody who
answers its orders; the shop's sign with its QR code. Each is asked of what is there
(`sellers/first_steps.py`); the sign is done once its QR code or a card with it is saved from the
shop's own page.
The box goes with the last step or when the shop closes it.

### 6. PROVISIONAL values, three

| Id | Value | Why |
| --- | --- | --- |
| P-147-1 | What was typed stays 24 hours after the last letter | Named by the founder |
| P-147-2 | "Your first steps" also stand for shops that were approved before | There are few, and each can close the box |
| P-147-3 | Without Telegram on this server that step is not there; the sign's only once buyers can open the shop | Each step leads somewhere |

### 7. What stays

At most 60 new products in an hour; the list of things never sold, confirmed for every product;
at least one photo; "Try again" never publishes one twice.

### 8. The existing tests that were changed

| Where | What changed |
| --- | --- |
| `account-and-seller-pages.test.ts` | The search by title and price for a product whose answer was lost is gone: the API knows the form's number, which `test_d147_one_sitting.py` proves for a changed price, title, two at once, another shop and the hour's limit; the page's test checks when it says "it had arrived" and when it asks |
| `browser.test.ts` | An upload also tells the status of the answer |
| `guide.test.ts` | The new sentences and the buttons they name |
| `own-listing`, `browsing`, `digital-download`, `lost-and-changed` | The fields are called "Title" and "Description" |
| `account-and-seller-centre` | The shop's numbers come first once it has closed "Your first steps"; before that the journey checks that the box stands at the top |

None checks less than before.

### 9. New tests

`tests/api/test_d147_one_sitting.py` (10), `src/lib/one-sitting.test.ts` (16) and the journey
`e2e/one-sitting.mjs`: a new shop, in Amharic only, on a 360-pixel phone, puts up three products,
the second and third made from the one before. They fail on the code before D-147.

**The independent review** looked four times. It found, and this part repairs: an old name left in
the other language after a copy or a correction, and in the first repair of it a name lost when its
translation was added; ways in which a phone that goes away, or an answer that breaks off, could
publish a product twice or throw the next one away, until the number of the form took the place of
guessing; "Try again" while photos were still being read; words kept after publishing or after
signing out in another tab; and the sign ticked by a link. The journey goes through them.

### 10. What remains

- The three values, for the founder to confirm.
- What is older than a day is never shown again, and leaves the phone when a page of the Seller
  centre is next opened there.
- One form at a time is kept for a shop; a second one takes its place.
- A name in Latin letters that is corrected to an Amharic one on the Amharic page counts as its
  translation: letters alone cannot tell. The page shows both names after "Save" for that reason.
- A native speaker's look at the Amharic.

**Where:** `apps/api/markx/offers/listings.py`, `offers/schemas.py`, `catalog/service.py`,
`core/slugs.py`, `core/ethiopic.py`, `sellers/first_steps.py` (new); `apps/web/src/components/seller/`
(`ListingForm`, `ListingWords`, `PhotoPicker`, `FirstSteps`, `SignTaken`, `OldDrafts`),
`src/lib/listing-draft.ts`, `words-lang.ts`. Pictures:
`docs/design/screenshots/one-sitting.md`.

## D-148 The staff area on a phone (the founder's request of 24 December 2026, part 4)

**Asked for by the founder on 24 December 2026** as part 4 of four. Branch
`claude/optimistic-pascal-qubj9i-part4`, from `main` at `5f68638`. **Builds on** D-064, D-070,
D-098, D-124 and D-146. No migration. **Nothing deployed; no account, no paid resource, no
money.** Three PROVISIONAL values, P-148-1 to P-148-3, and no new question.

### 1. The first page: "Today"

- **What waits, list by list,** with its number and since which day the oldest waits, the most
  urgent first, each one tap away. `/admin/today` asks `ops/waiting.py`, where the daily message
  of D-146 is counted, so the two never differ; the lists have the same names. When nothing
  waits, the page says so. About something of the reader's own it says that another must decide.
- **The first goal,** for the super administrator alone (the blueprint, 7.1, marks 11 and 12):
  active shops, of 30; products on sale with a photo, of 500; orders delivered and paid, of 50.
  Three numbers and nothing else. The goals stand in one place, `apps/api/markx/admin/goals.py`.
- **A list that could not be read never says that nothing waits:** the staff's lists show the
  error page with "Try again" then, and a role that may not open one reads that.

### 2. The menu

- **Six groups with plain names:** Orders and problems, Shops, Products, Money, People and
  accounts, The site. The 27 pages keep their names and addresses.
- **On a phone** a bar at the bottom, as in the Seller centre: Today, Orders, Shops, Products,
  More; the one that is open is marked. "More" has every page in its groups, the role and
  "Sign out". A role without one of the three has the next group in its place.
- **On a wide screen** the groups stand beside the page, the open one in sight, with the role and
  "Sign out" always below them.

### 3. The look

"Today", the applications and one of them, problems, the orders desk, listings, "Asked for",
"Shops to call", bills and one of them have the look of the rest of MarkX (D-124). Every other
staff page keeps its own. Every page fits 320 pixels in both languages, 360 also with letters twice
as large, and nothing has to be pushed sideways. No staff page had a table; long names break
inside their cards.

### 4. What did not change

Who may open or do what (C.4, D-070, D-098). Every page and every call keeps its own check, and
each role sees its own lists and pages only, the same as before.

### 5. PROVISIONAL values, three

| Id | Value | Why |
| --- | --- | --- |
| P-148-1 | The goals: 30 shops, 500 products, 50 orders | Named by the founder |
| P-148-2 | What counts: a shop that is approved and neither suspended nor closed; also while its orders pause for a bill; a shop's product that buyers see with a photo and can order now, once however many versions it has (the same product in two shops is two); an order handed over and paid, by what the shop recorded, without an open problem | The marks speak of offers and of real orders |
| P-148-3 | The groups, and what the bar opens: the orders desk, the applications, the products | The founder's own example, with a group for people |

### 6. The existing tests that were changed

| Where | What changed |
| --- | --- |
| `menu.test.ts` (staff) | The same pages for each role, now in their groups; it also checks the bar, and that each page belongs to exactly one place of it |
| `admin-queues`, `staff-journey` | Staff land on "Today"; the menu's order; "Today" and the list of problems say the same number |
| Ten journeys and `phone.mjs` | After signing in, staff stand on `/admin` itself |
| `every-page-a11y` | One page more |

None checks less than before.

### 7. New tests

`tests/api/test_d148_today.py` (4), `staff-pages.test.ts` (36) and the journey
`e2e/staff-on-a-phone.mjs`. They fail on the code before D-148.

**The independent review** found nothing wrong in who may see or do what. It found, and this part
repairs: the goal's products counted versions and what is sold out; lists that could not be read
said that nothing waits, as before; "Sign out" and the open page out of sight in the long menu of
a wide screen; two pages too wide with a very long name or very large letters; and landmarks and a
focus ring in that menu.

### 8. What remains

- The three values, for the founder to confirm.
- After signing in, staff stand on "Today", also when a message's button led to a list: that
  list is then one tap away.
- A native speaker's look at the Amharic.

**Where:** `apps/api/markx/admin/goals.py` (new), `admin/router.py`, `admin/service.py`;
`apps/web/src/app/[lang]/admin/(desk)/` (`menu.ts`, `layout.tsx`, `page.tsx`, `more/`),
`components/admin/AdminNav.tsx`, `components/NavLinks.tsx`. Pictures:
`docs/design/screenshots/staff-on-a-phone.md`.

## D-149 The last check of all four parts together (the founder's request of 24 December 2026)

**Asked for by the founder on 24 December 2026** as the last check after D-145 to D-148. Branch
`claude/optimistic-pascal-qubj9i-part5`, from `main` at `abc6b1f`. No migration. **Nothing
deployed; no account, no paid resource, no money.** No PROVISIONAL value and no new question.

### 1. What was done

On a fresh copy of `main`, somebody who had not built any of it read everything since `b357404`
as one change; every test and every journey ran once more; the main ways were walked in both
languages: a new shop in Amharic only, a buyer, a guest, staff on a phone.

### 2. What it found, and this repairs

- **"Products to approve" led to the wrong list.** On "Today" and in the staff's messages it
  opened "Products", which begins with the approved ones. It opens "Product proposals" now, where
  staff decide.
- **The language of a product's name** (D-147) was not marked in the buyer's list of orders, in
  the shop's field for a licence key, and on the staff's pages for products, proposals, pictures
  and reviews. It is now, for a screen reader. Still without it: checkout and the search
  suggestions (D-147), the choices of "duplicate of", a version that has no name of its own, "Order
  again", the title of "another like this one" and the page for sharing a product.
- **The list of values still to confirm** (below, "Decisions that need the founder") did not name
  those of D-147 and D-148.
- **Pictures** of the guide's step, "Add a listing" and "Bills" still showed the pages as they
  were before D-145 and D-147; they are taken anew.

One part disturbs no other apart from the first point, and no test checks less than before.

### 3. "Look from outside" (D-143)

GitHub's own clock started it, and it passed, but **far less often than the half hour it is asked
for:** once in its first thirteen hours, on 24 December 2026 at 12:21 (UTC), where some
twenty-five were asked for. The line in the file is right; GitHub starts such runs when it has
room and may leave some out. Until a separate monitor looks (F-18), a fault can stay unseen for hours.

### 4. Tests

The test of the staff's lists also checks that this list opens on what waits. New checks: the
names' language on the buyer's list of orders and on two staff pages; the journey `admin-queues`
goes from "Today" to the proposals with one press.

**Where:** `apps/api/markx/ops/waiting.py`; `apps/web/src/components/SellerOrderActions.tsx`,
`src/app/[lang]/(shop)/orders/page.tsx`, `src/app/[lang]/admin/(desk)/`.

## D-150 Small things the last report left (the founder's request for the night of 24 December 2026, part 1)

**Asked for by the founder on 24 December 2026** as part 1 of four and a last check: the last
things between MarkX and its first real customers. Branch `claude/compassionate-sagan-mr6ze9`,
from `main` at `3a1d974`. **Changes** D-145 (who is called again), D-147 (the short address, the
language of a name), D-148 (where staff stand after signing in) and D-111 (the launch script's
closing words). One migration (`0049`: two empty columns; no row changes). **Nothing deployed; no
account, no paid resource, no money.** One PROVISIONAL value, P-150-1, and no new question.

**The founder accepted on 24 December 2026, as they are, the 18 values that were PROVISIONAL
until now: P-145-1 to P-145-5, P-146-1 to P-146-7, P-147-1 to P-147-3 and P-148-1 to P-148-3.**
They are decided and need no more confirming.

### 1. What changed

1. **A message's button leads to its list,** also when staff have to sign in first: Telegram, the
   password and the code, then that list. Only a page of the staff area counts as such a place
   (`apps/web/src/lib/staff-next.ts` names them, and a test compares the names with the
   folders); anything else leads to "Today".
2. **"Product proposals" leaves none out:** the one that waits longest first, twenty on a page,
   and on to the next ones. "It is a duplicate of" offers the whole shared catalogue by name, and
   no shop's own listing, which it could not be.
3. **Called again, once:** a guest who left only a number and was called about "Not yet" stands
   under "To call" again when staff answer "MarkX has it now". The page says when they were called
   before. It counts on "Today" and in the staff's messages like any other call. The number still
   goes 90 days after the first answer (P-145-4).
4. **The language of a product's name** is said to a screen reader in the search suggestions, in
   "Order again", on the page for sharing a product, in the choices of "duplicate of", for a
   version without a name of its own, in the title of "another like this one", in what a form says
   about a product that had arrived, on a shop's page of its own photos, for another shop's offer
   in an order, and at checkout, which had room. For the suggestions and "Order again" the API says
   which language it is, because the pages have little room.
5. **One name on the Amharic pages: ማርክኤክስ** (P-150-1): 379 places wrote it so, 39 wrote
   "MarkX". The bot's messages in Amharic follow. The logo, MarkX's own card in a chat and the
   icon's name on a phone stay "MarkX". A test finds a new one.
6. **A short address** (`p-` and seven signs) for a shop's own product whose name has fewer than
   three Latin letters. Addresses that exist stay.
7. **The launch script's closing words** say one of four things about the alarms: on, and they
   reach a Telegram chat; off; set, but Telegram does not take them; or that Telegram could not be
   asked. Telegram is asked each time, with "typing", which is no message to anybody
   (`python -m markx.ops.notify check`). Neither the words nor the log say which chat.
8. **MarkX describes itself** on its card and to search engines by what is sold here: anything
   legal, new, used, handmade or made to order. The other words are the ones it had.
9. **Pillow** 13.1.0 is not out (13.0.0 is the newest on 24 December 2026). Its exception stays
   until 15 January 2027.

### 2. PROVISIONAL value, one

| Id | Value | Why |
| --- | --- | --- |
| P-150-1 | ማርክኤክስ on the Amharic pages and in the Amharic messages | Most places wrote it so |

### 3. The existing tests that were changed

| Where | What changed |
| --- | --- |
| `test_notification_delivery.py` | The Amharic messages begin with ማርክኤክስ, the English ones with MarkX |
| `test_d146_markx_tells_its_staff.py` | The same, in one expected message |
| `test_search.py` | A suggestion also says its language, or that it is the page's |
| `test_launch_script.py` | The note about the alarms is among those that need an Amharic twin |
| The journey `admin-queues` | Whoever has to sign in again would come back to the page they asked for |
| The journeys `asked-for`, `one-sitting`, `staff-on-a-phone` | One step more each |
| The rehearsal of a deployment | Two checks more: the closing words without a chat, and with one |

None checks less than before.

### 4. New tests

`tests/api/test_d150_small_things.py` (12), `staff-next.test.ts` (26) and
`small-things.test.ts` (9) and `review-words.test.ts` (3). They fail on the code before D-150,
but for one that says who is not called again.

**The independent review** found nothing wrong for buyers, shops, money, privacy or sign-in.
Repaired: a call that was made from a page with the old answer used up the second call; a
Telegram channel would have been called "not arriving"; one message in Amharic had grown from
one SMS to two. To keep the order's page within its weight, the form for a review gets the 23
refusals it can meet and no longer all 344.

**After the merge** the check "Security" failed once on `main`: GitHub's machine lost its
connection while it fetched the secret scanner, before anything was scanned. The download is
tried again now, up to five times; the scanner is still taken only when its checksum is right.
`tests/deployment/test_d150_a_download_is_tried_again.py` runs the step's own commands against
a server that breaks the first connections.

### 5. What remains

- "It is a duplicate of" writes the whole shared catalogue into each proposal: heavy on a phone
  once there are a thousand shared products.
- Whoever changes the language on the staff's sign-in page still lands on the list in the
  language of the button.
- A native speaker's look at the Amharic.

**Where:** `apps/api/markx/search/requests.py`, `catalog/selectors.py`, `catalog/service.py`,
`core/ethiopic.py`, `ops/notify.py`, `orders/service.py`; `apps/web/src/lib/staff-next.ts` (new),
`src/proxy.ts`, `src/components/ShopWords.tsx`, `src/app/[lang]/admin/`;
`infra/production/launch.sh`;
`migrations/versions/20261226_2100_called_again_when_markx_has_it.py`. Pictures:
`docs/design/screenshots/asked-for.md`, `staff-on-a-phone.md`.

## D-151 Staff change their own password and authenticator (the founder's request for the night of 24 December 2026, part 2)

**Asked for by the founder on 24 December 2026** as part 2 of four: staff change their own
keys, before real customers come. Branch
`claude/compassionate-sagan-mr6ze9-part2`, from `main` at `d29aec5`. **Builds on** D-101, D-119,
D-127, D-130, D-148 and D-150. One migration (`0050`: one new, empty table). **Nothing deployed;
no account, no paid resource, no money.** Two PROVISIONAL values, P-151-1 and P-151-2, and no new
question.

### 1. "My sign-in"

- **A page for every member of staff,** beside "Sign out" (on a phone under "More").
- **A new password** needs the old one and a code from the authenticator, and is typed twice.
- **A new authenticator** needs the password and a code from the old one. It counts only once a
  code from the new one was typed; until then the old one works.
- **The new key stands there once:** behind a button that opens the authenticator app on the
  same phone, as text with a copy button, and as a QR code for another phone. It is kept nowhere
  on the phone. The day is in the name of the new entry, so that it is not taken for the old one.

### 2. After each change

Every other sign-in of that person ends, the ordinary ones too. They are told in MarkX, in
Telegram and, where the address is confirmed, by email. The audit log says that it happened, and
holds no key, code or link. Wrong tries count as at the staff sign-in, on the same counter; wrong
codes from the *new* authenticator are counted apart, so that they do not close the old way in.
The same press sent again after a lost answer changes nothing twice.

### 3. Somebody who lost the authenticator

- **Another super administrator** makes a link on "Staff": reads the name and the end of the
  number, and confirms. It works once. The link alone opens nothing: the person signs in with
  their own Telegram account, as staff do, and types their staff password first. It ends when it
  is used, with its time, when a newer one is made, and when whoever made it is no super
  administrator any more. The person is told that it was made.
- **For the only super administrator** whoever runs the server uses
  `deploy.sh staff-authenticator` (`docs/runbooks/staff-authenticator.md`). It asks twice, writes
  the audit log and shows the link on that screen only. It refuses when there is another one.

### 4. What did not change

Who may do what, and how staff sign in: Telegram, the password, the code.

### 5. PROVISIONAL values, two

| Id | Value | Why |
| --- | --- | --- |
| P-151-1 | A new key waits 15 minutes for its first code | Long enough on one phone; a key left open does not wait for ever |
| P-151-2 | A link for a lost authenticator works for 24 hours | Two people have to find each other |

### 6. The existing tests that were changed

| Where | What changed |
| --- | --- |
| `test_d130_the_owner_is_told.py` | Three notices more are among those that also go by email |
| `test_protection.py` | The new table is among those the reading role may not read |
| `menu.test.ts` (staff) | "My sign-in" belongs to "More", for every role |
| The journey `admin-queues` | "My sign-in" is the last link of each role's menu |
| The journey `staff-on-a-phone` | One link more beside the page, "My sign-in", which it names; one page more that has to fit |
| `every-page-a11y` | Two pages more |

None checks less than before.

### 7. New tests

`tests/api/test_d151_staff_change_their_own_keys.py` (33),
`tests/deployment/test_d151_staff_authenticator.py` (1), `staff-keys.test.ts` (6) and the journey
`e2e/staff-keys.mjs`. They fail on the code before D-151.

**The independent review** found no way into a staff account without its password. Repaired, each
with a test: one answer that was given before the limit on wrong tries was asked; a new password
now also ends a key or a link that was begun with the old one; the page took the keyboard back to
the heading while the code was typed; the command's second question could be answered with
nothing for an account without a number. A link does not come back with an account or a role that
is given back, and the daily job takes the key off one that nobody finished in time.

### 8. What remains

- **A forgotten staff password** has no way back yet; only the old one changes it. Two super
  administrators who both lost the authenticator are not helped by the command either.
- **UNKNOWN:** which authenticator apps open from the button. Where none does, the page says how
  to paste the key.
- A native speaker's look at the Amharic.

**Where:** `apps/api/markx/teams/staff_keys.py`, `teams/staff_authenticator.py` (new),
`teams/router.py`, `admin/router.py`, `admin/service.py`, `accounts/service.py`,
`notifications/security.py`, `texts.py`, `email_texts.py`;
`migrations/versions/20261227_0900_staff_change_their_own_keys.py`;
`apps/web/src/components/admin/StaffKeys.tsx`, `AuthenticatorLink.tsx`, `LostAuthenticator.tsx`,
`components/CopyOnce.tsx`, `lib/staff-key-words.ts` (new); `infra/production/deploy.sh`.
Pictures, with a made-up key and link: `docs/design/screenshots/staff-keys.md`.

## D-152 One visit to Google Cloud (the founder's request for the night of 24 December 2026, part 3)

**Asked for by the founder on 24 December 2026** as part 3 of four: some steps before real
customers need the founder's own Google account, and the founder has only a phone. Branch
`claude/compassionate-sagan-mr6ze9-part3`, from `main` at `b02f244`. **Builds on** D-096, D-105,
D-111, D-122, D-143 and D-145 (point 9). No migration. **Nothing deployed; no account, no paid
resource, no money; the real Google was never asked.** Four PROVISIONAL values, P-152-1 to
P-152-4, and no new question. It answers F-32, and parts of F-18 and F-19.

### 1. One line in Cloud Shell, five steps

`infra/production/google_visit.py`, started as `docs/runbooks/one-visit-to-google-cloud.md` says. It
asks before every step, in Amharic and English, with the price, and each step can be left out,
done later or done twice. A step that fails puts back what it can, says one line for the
architect, and the next step is offered.

1. **The pictures store.** The narrower role first, then the wider one away; then a new picture is
   opened and the lists are asked for as a stranger would, three times in a row. When the picture
   does not open, the old role comes back.
2. **A monitor that does not wait for GitHub.** Google's uptime check opens the home page and
   `/api/v1/healthz/ready` every five minutes from three parts of the world, and sends an email
   when it fails twice in a row. A test alert proves that the email arrives; when it does not, the
   monitor is taken away again.
3. **The key that opens the backups.** Into Secret Manager, read back and compared; the server
   itself tries to read it there and must be refused, and the rights of its account are read too.
   Then, only after a yes, it is shown once: 17 groups of four, large, one at a time, on a page of
   the terminal that is wiped and cannot be scrolled back to. Eight groups are typed back. Only
   then, after another yes and one more comparison, it leaves the server. The signer's public key,
   without which no restore begins, goes to Secret Manager too, and to the architect.
4. **A test restore in Cloud Shell**, with the newest backup and the code of the release that runs
   on the server; key and signer come from Secret Manager when they are there. The drill reaches Google through an address of its own that passes on questions
   about the backup bucket and nothing else. The result is entered on the server.
5. **New secrets.** The bot token and the app password are typed unseen, tried on the server
   before anything is started with them, and put back when Telegram or the mail server refuses.
   The whole change is one command there, which ends what it began when the phone is cut off.

### 2. What it is careful with

- **A secret is never on a command line,** in a file that stays, or on the screen but for the key.
  Every printed line goes through one place that knows the secrets of the visit.
- **What was there is kept.** What the visit made carries the label `markx=visit`; only that is
  ever removed.
- **Nothing stays** in Cloud Shell or on the server.

### 3. The cost, as Google's own pages say it (read on 24 December 2026; they carry no date)

The monitor makes about 52,600 looks a month; 1,000,000 are free. Secret Manager: 6 secrets are
free. Cloud Shell is free. Reading the backup out of its store may cost 0.02 to 0.12 US dollars
for each GB; how Google counts Cloud Shell is UNKNOWN.

### 4. PROVISIONAL values, four

| Id | Value | Why |
| --- | --- | --- |
| P-152-1 | An alert when the newest look failed from more than one of three regions for 10 minutes | Google's own sample for a look every five minutes; one region alone is often the region's trouble |
| P-152-2 | The looks come from Europe, the USA and Asia | Three is the least Google allows |
| P-152-3 | On paper the key is 16 groups of 0-9 and A-F and one more that is made from them; 8 of the 17 are typed back | No small and capital letters to mix up; the last group shows a wrong sign also years later |
| P-152-4 | The key's copy lies in `europe-west3`, where the rest of MarkX is | One place to look |

### 5. Tests

`tests/deployment/test_d152_google_visit.py` runs the script as the founder would, against
stand-ins for `gcloud`, the server and Google's answers (`tests/standins/google_visit.py`). **Every
single call of every step fails once,** refused before it did anything and done with its answer
lost; each time the state after it, the line for the architect, the next step and a second try
are checked. `tests/standins/a_real_drill_visit.py`, a step of CI, runs step 4 with a real backup,
the real drill and the real entry in the database. No existing test changed.

**The independent review** found seven things to repair, each with a test now. The important ones:
what is put back is tried again, one trouble or a lost phone no longer stops the rest, and the
pictures never stand without a role; the signer's public key was kept on the server alone; a site
that does not start again is said loudly; and a bot token that Telegram no longer takes is not
called "as before".

### 6. What remains

- **The first run on the real Google.** What has never met it: every answer of `gcloud`, the
  connection to the server, Google's refusals to a stranger and to the server, and the emails.
- The drill's staff sign-in with the secrets copy (BK-5) is not part of the visit.
- A native speaker's look at the Amharic.

**Where:** `infra/production/google_visit.py`, `google_visit_server.py` (new),
`docs/runbooks/one-visit-to-google-cloud.md` (new), `.github/workflows/ci.yml`.

## D-153 The rules of MarkX, in the founder's own words (the founder's request for the night of 24 December 2026, part 4)

**Asked for by the founder on 24 December 2026** as part 4 of four: MarkX has no page for its
terms, its privacy notice or returns; a lawyer will read them, and the founder must be able to
put them there from a phone, without a new version. Branch
`claude/compassionate-sagan-mr6ze9-part4`, from `main` at `5dcbefd`. **Builds on** D-114, D-118,
D-119, D-120, D-124, D-142 and D-148. One migration (`0051`: three new, empty tables). **Nothing
deployed and nothing published; no account, no paid resource, no money.** Four PROVISIONAL
values, P-153-1 to P-153-4, and no new question.

### 1. Four texts

Terms for buyers, terms for shops, the privacy notice, returns: `/rules/buyers`, `/shops`,
`/privacy`, `/returns`, in both languages, each with its version, the day from which it holds and
every version before it. **Until a text is published there is no page, no link and no question.**

### 2. Writing and publishing, in the staff area

- **"Rules of MarkX":** every member of staff reads the drafts; the super administrator writes.
  Lines with "# " are headings, "- " points of a list, "**" makes bold; two buttons put the signs
  there. The preview is drawn by the same code as the page.
- **"Publish"** takes only what was saved, asks once more, and needs both languages, each in its
  own letters, a day that is not over and at most a year ahead, and **no gap for the
  lawyer**. The audit log keeps who published which version, and when.
- **A published version never changes.** The database itself refuses to change or remove one, or a
  line that says who accepted it, as it does for the audit log.
- **A correction before its day:** a newer version may hold from the same day or an earlier one.
  The one it replaces before its day came never holds: its page says so, and no link leads to it.
- **Two people at once:** whoever saves second is told, and nothing is written over.
- **Nothing written is lost:** what is not saved stays on the phone until it is saved or the person
  signs out (`lib/rule-draft.ts`), whatever happens to the page or the session. While something is
  not saved, nothing can be published.

### 3. Where it is linked, and who is asked

- **Links:** at the foot of the pages for buyers and visitors, in Help, on "Selling on MarkX",
  where somebody applies. The Seller centre and the staff area have no foot.
- **Whoever makes an account** reads one sentence with the terms and the privacy notice: with an
  email address, with Telegram on the page and in the bot, by SMS. The versions that were
  shown are written down, and nothing where nothing was shown. When a version changed while the
  page was open, the account is not made and the page says so.
- **A shop that applies** accepts the terms for shops. **A shop that is there already** is asked on
  every screen of the Seller centre until its owner accepts, and goes on selling (P-153-1). Staff
  see on the shop's page which version it accepted, and when.

### 4. The first drafts

In `apps/api/markx/rules/drafts/`, eight files, made only from what the code does. A test holds the
numbers in them to the settings and constants they came from, and the two languages to each
other. Where a law or a choice is missing stands "[FOR THE LAWYER: …]". They stand in the staff
area until somebody saves a draft, and print on A4 in both languages.

### 5. Page weight

The account page, checkout, an order, and a shop's overview and store page stood at the limit. Each
now carries only the refusals it can get (`lib/checkout-errors.ts`, `page-errors.ts`,
`account-words.ts`), and the refusals of writing the rules stand with the editor alone. With all
four links at the foot the fullest account page is 209.8 KB, checkout 204 and an order 204.5.

### 6. PROVISIONAL values, four

| Id | Value | Why |
| --- | --- | --- |
| P-153-1 | A shop that is there already goes on selling while it is asked | The founder's own; no shop loses a sale over a page it has not read yet |
| P-153-2 | Each new version for shops asks every shop again; an account is not asked again | A buyer's account has no such question yet; the lawyer may want one |
| P-153-3 | A version can hold from the day on which it is published, and at most a year ahead | The first one may; whether a change needs days before it is for the lawyer. A slip in the year must not wait for ten years |
| P-153-4 | Only the owner of a shop accepts, not a manager | It binds the business |

### 7. The existing tests that were changed

| Where | What changed |
| --- | --- |
| `test_protection.py` | Two tables more that nobody may change, three more that the reading role may not read |
| `menu.test.ts` (staff), the journeys `admin-queues` and `staff-on-a-phone` | One page more for every role, "Rules of MarkX" |
| `link-card.test.ts`, `title.test.ts` | One public page more, with a title of its own |
| `account-words.test.ts` | The list leaves out what only the staff area and the pages for signing in can come back with; a new test names those functions and sees that no route or form of the account calls them |
| `every-page-a11y` | The new pages |

None checks less than before.

### 8. New tests

`tests/api/test_d153_the_rules_of_markx.py`, `rule-text.test.ts`, `rule-draft.test.ts`,
`checkout-errors.test.ts`, `page-errors.test.ts` and the journey `e2e/rules.mjs`. They fail on the code before D-153.

### 9. What remains

- **The lawyer, and the founder's "Publish".** The drafts are no legal advice and make no promise.
- **With Telegram** the version that holds when the account is made is written down; it differs from
  the one in the bot's message only when a version begins to hold in the minutes between.
- **The repository is public,** so the first drafts can be read there by whoever looks for them.
  What the founder writes in the staff area cannot.
- An account that is there already is not told about a new version (P-153-2). A guest who orders
  reads the links at the foot and no sentence.
- A native speaker's look at the Amharic.

**Where:** `apps/api/markx/rules/` (new), `accounts/passwords.py`, `telegram_sign_in.py`,
`sellers/service.py`; `migrations/versions/20261227_1500_the_rules_of_markx.py`; `apps/web`:
`app/[lang]/(shop)/rules`, `app/[lang]/admin/(desk)/rules`, `components/RuleText.tsx`,
`RulesSentence.tsx`, `admin/RuleEditor.tsx`, `seller/AskForRules.tsx`, `lib/rule-text.ts` (new).
Pictures, with example texts: `docs/design/screenshots/rules.md`.

## D-154 The four parts read once more as one change (the founder's request for the night of 24 December 2026, the last check)

**Asked for by the founder on 24 December 2026:** a new helper, with only the request and the code,
reads D-150 to D-153 as one change; every test and journey runs again on a fresh copy; the main
ways are walked on the pages in both languages. Branch
`claude/compassionate-sagan-mr6ze9-part5`, from `main` at `9fb1001`. **No migration, no new
PROVISIONAL value, no new question. Nothing deployed.**

**Found right:** no part disturbs another, no old test became weaker, every point of the request is
done or named as not done.

**Repaired:**

1. **A shop that accepts the terms in the Seller centre is told that it did.** One line stands where
   the question stood, read out by a screen reader, until the next screen. Neither comes back, not
   with the back button either.
2. **The first draft of the privacy notice** also says that MarkX writes down which rules somebody
   was shown or accepted, and never deletes that. It says of the backups only what holds before and
   after the visit to Google Cloud (D-152), and has three gaps more for the lawyer: where the key
   lies, the trying out of a backup, and the services for SMS and against robots.
3. **The fullest pages are weighed once more after the rules are published** (`e2e/rules.mjs`), with
   the four links at the foot of checkout, a guest's too, and of the account, and with the question
   in the Seller centre. The scales also see that it is the page that was meant.
   A guest's checkout, never weighed before, stood at 170.0 KB of script, the limit: the price has a
   file of its own now (`lib/price.ts`), so both checkouts no longer carry the names of the months
   and are almost 1 KB lighter.
4. **The page for the visit to Google Cloud** says first that the newest version must be on the server.
5. **Pictures** of the staff area's "More", of the question before publishing in Amharic, and of the
   description that a sent link shows.

**Existing tests that were changed:** `account-and-seller-centre.mjs` takes its scales from
`phone.mjs`, where `rules.mjs` finds them too; they weigh as before.

**Named, not done:** when the rules change while somebody fills in a form for an account or a shop,
the refusal is right, but the form is empty after the page was loaded again. It is rare.

**Where:** `components/seller/AcceptRules.tsx`, `AskForRules.tsx`, `lib/price.ts` (new), `e2e/rules.mjs`, `phone.mjs`,
`apps/api/markx/rules/drafts/privacy.*.md`, `docs/runbooks/one-visit-to-google-cloud.md`.

## D-155 Small things before the first thirty shops (the founder's request of 25 December 2026, part 1)

**Asked for by the founder on 25 December 2026** as part 1 of four and a last check: open the way
for the first thirty shops. Branch `claude/zen-faraday-pw4a2c`, from `main` at `3c2779d`.
**Changes** D-146 and D-148 (what waits), D-153 (a form whose rules changed, who is told) and D-125
(five parts). One migration (`0052`: one new, empty table). **Nothing deployed; no account, no paid
resource, no money.** One PROVISIONAL value, P-155-1, and no new question.

**The founder accepted on 25 December 2026, as they are, the 11 values that were PROVISIONAL until
now: P-150-1, P-151-1, P-151-2, P-152-1 to P-152-4 and P-153-1 to P-153-4.** They are decided and
need no more confirming.

### 1. What changed

1. **A shop that was closed while its application waited waits no more.** It is not counted on
   "Today", in the morning message or in the message about what came in, and is not on the list of
   those that wait, nor when MarkX had asked it for papers. "Seller applications" has a second view,
   "Closed shops", the one that applied last first, which says how each one ended; before, staff had no list of
   them. Its page offers no decision that would be refused. An applicant's earlier shops are shown
   as before. `sellers.selectors.waits_for_review` is the one rule.
2. **The other lists of "What waits for you"** were looked at in the same way. One counted something
   that nobody could decide: an accepted invitation to the staff whose person was blocked since, or
   joined through another invitation. It counts no more. No other list counts something that
   nobody can decide any more; a courier's parcel counts from the moment its shop accepted the
   order, as before (P-146-6), though staff send it once the shop has packed it.
3. **When MarkX's rules change while a form stands open,** for an account (email, SMS, Telegram) or
   for a shop, the page says so, shows the version that holds now, and keeps everything that was
   typed. For a shop the box is empty again: a yes is for one version. The question in the Seller
   centre does the same. What was typed is lost only when the connection also breaks in the
   moment in which the page is read again.
4. **Everybody with an account is told once** when a version of the terms for buyers or of the
   privacy notice is published: in MarkX's own messages, from which day it holds, with the way to
   that very version. Also whoever registers between the publishing and its day, who was shown the
   version before. The job `rules.tell_everybody` goes through the accounts, and `rule_tellings`
   keeps how far it came, in the same transaction as the messages. A version that another one
   replaced before its day is told to nobody more.
5. **The API tests run in five parts.** The times of the test files were measured again, on `main` at
   `3c2779d`: five parts of about ten minutes each.
6. **Pillow** 13.1.0 is not out (13.0.0 is the newest on 25 December 2026). Its exception stays until
   15 January 2027.

### 2. PROVISIONAL value, one

| Id | Value | Why |
| --- | --- | --- |
| P-155-1 | Nobody has to accept a new version, no order waits for it, and it is told in MarkX's own messages alone, not in Telegram or by email | The founder's own; the lawyer may want more |

### 3. The existing tests that were changed

| Where | What changed |
| --- | --- |
| `test_worker.py` | One job more in the list of all jobs |
| `test_protection.py` | The new table is among those the reading role may not read |
| `test_d125_tests_in_parts.py` | One test more: five parts, and the guard misses each of them |
| `notifications.test.ts` | Two messages more that need words, and where they lead |
| The journeys `fair-bills` and `rules` | One step more; two steps more |

None checks less than before.

### 4. New tests

`tests/api/test_d155_small_things.py` (11) and `closed-and-changed.test.ts` (3). They fail on the
code before D-155.

### 5. What remains

- A native speaker's look at the Amharic.

**Where:** `apps/api/markx/rules/telling.py` (new), `sellers/selectors.py`, `ops/waiting.py`,
`ops/staff_news.py`; `migrations/versions/20261228_0900_everybody_is_told_of_new_rules.py`;
`apps/web/src/lib/rules-changed.ts` (new), `app/[lang]/admin/(desk)/sellers/`. Pictures:
`docs/design/screenshots/rules.md`, `fair-bills.md`.

## D-156 A shop applies in one sitting (the founder's request of 25 December 2026, part 2)

**Asked for by the founder on 25 December 2026** as part 2 of four: the founder will stand in shops in
the market and help each owner to open a shop on the owner's own phone. Branch
`claude/zen-faraday-pw4a2c-part2`, from `main` at `aacf3d2`. **Builds on** D-062, D-075, D-107,
D-127, D-128, D-133, D-147 and D-148; **changes** D-133 (how many pixels a photo may have). One
migration (`0053`: one empty column). **Nothing deployed; no account, no paid resource, no money.**
Four PROVISIONAL values, P-156-1 to P-156-4, and no new question.

### 1. A photo of a paper

- **Made smaller on the phone,** to 3,000 pixels: about 250 for each inch of an A4 page. The phone reads
  it through a picture of the page, which needs half the memory of the way of D-107 (50 megapixels:
  190 MB, not 370, measured in Chromium). Products' photos go as before, with that as a second way.
- **A camera's own photo is taken as it is** when the phone cannot make it smaller: up to 210
  megapixels and 65 MB. A JPEG as a camera writes it is read at a smaller scale, some lines at a time:
  one of 200 megapixels needs less than 50 MB on the server. Only a file written exactly as a camera
  writes it counts as one; a JPEG in several passes, any other picture and anything unusual keep the
  limits of D-133. nginx lets that much through on this one address. It keeps the file on its disk until the
  API reads it, which takes one above 21 MB at a time (`core/uploads.py`): whoever sends one over a slow
  network keeps nobody else waiting.
- **Too many pixels** are called that, for every photo on MarkX (`image_too_many_pixels`).

### 2. One page for the application

- **A box for each paper that MarkX asks for, and for the account,** on the shop's first page while it
  applies; "Documents" and "Payout account" lead there meanwhile. The photo is sent as soon as it is
  chosen, and stands there with "Sent", or with "Try again". Nobody chooses which paper it is.
- **A photo can be replaced until the application goes out.** The one before it is kept and stands on
  no list any more (`seller_documents.replaced_at`). After it went out, another photo stands beside the first,
  as before.
- **The day on which a paper ends** is asked for the identity card and the licence, beside the photo,
  and stays when a better photo takes the place of that one.
- **A paper that has no box,** because staff asked for another one, is sent in a box of its own that
  stands there once staff have asked.
- **The button that sends it** works as soon as nothing is missing. Then the page says what happens
  next, and that MarkX tells the shop in Telegram; or, where the owner has not connected it, the way
  to do so; or that the answer comes to the messages on MarkX, where this server has no bot.
- **What was typed stays on the phone** until it has arrived, for 7 days, and goes when somebody signs
  out: the first form, the legal details, a day that did not arrive, and the account but for its number
  (`lib/typed-kept.ts` names the fields).

### 3. The staff's page of one application

Each paper opens on the page with one press, and can be made larger. Beside it stands what the shop
wrote, below it "Right", or "Not right" with the reason. The account stands among them. The
approval is as before; where staff ask for papers again, the reasons they gave are there already.
The shop opens its own papers on the page too.

### 4. What did not change

Which papers MarkX asks for, who may see them, and that every link and every look is written down.

### 5. PROVISIONAL values, four

| Id | Value | Why |
| --- | --- | --- |
| P-156-1 | A photo of a paper keeps 3,000 pixels on its longer side, at a JPEG quality of 85 | Small print stays easy to read; it is also the most that MarkX keeps |
| P-156-2 | A camera's JPEG may have 210 megapixels | The largest cameras of phones make 200 |
| P-156-3 | A photo of a paper may weigh 65 MB, and the API reads one above 21 MB at a time | It has to fit into the API's memory beside the other files that arrive |
| P-156-4 | What was typed stays on the phone for 7 days | An owner may have to fetch a paper from home first |

### 6. The existing tests that were changed

| Where | What changed |
| --- | --- |
| `test_proxy_upload_routes.py` | Two locations take files, not one; the memory all of them may need together is held to the same 300 MB; one test more |
| `small-repairs.test.ts`, `account-and-seller-pages.test.ts` | The page of an application asks the API for its papers, account and details too; a box stands where the way to another page stood |
| `fair-bills.test.ts` | The unpaid bill stands above the boxes |
| The rehearsal of a deployment | A paper of 25 and of 60 MB reaches the API and one of 70 MB does not; every other upload is refused above 21 MB as before |
| The workflow of the journeys | Their throwaway database takes more than thirty staff sign-ins of one address in a quarter of an hour (`scripts/room_for_staff_sign_ins.py`): all journeys come from one, and passed thirty with the new one. `test_auth_staff.py` holds the limit now, which no test did |
| `email-link.test.ts` | A form with a password may stand in the shape that the forms of the Seller centre share |
| The journey `seller-dashboard` | The papers and the account go through the boxes; a paper opens on the page and not in a new tab |

None checks less than before.

### 7. New tests

`tests/api/test_d156_a_shop_applies_in_one_sitting.py`, `application-boxes.test.ts` and the journey
`e2e/apply-in-one-sitting.mjs`, which runs in Chromium, WebKit and Firefox and on the small, slow phone.
They fail on the code before D-156.

**The independent review** found six things to repair, each with a test or a step of the journey now:
which JPEG counts as a camera's own was read too loosely; a slow large photo kept others waiting; the
day of a paper was lost with its photo, or when the phone's wheel of days passed another one; a paper
without a box could not be sent; and the keyboard lost its place after a photo or a decision.

### 8. What remains

- **UNKNOWN:** whether every phone's own window offers the camera beside the photos: that is the
  phone's to decide, and no real phone was tried.
- A native speaker's look at the Amharic.

**Where:** `apps/api/markx/core/images.py`, `core/uploads.py` (new), `sellers/service.py`;
`migrations/versions/20261228_1400_a_paper_can_be_replaced.py`; `infra/production/nginx/`; `apps/web`:
`components/seller/ApplicationBoxes.tsx`, `ApplicationForms.tsx`, `SellerForm.tsx`, `components/admin/PaperCheck.tsx`, `components/PaperPhoto.tsx`,
`lib/typed-kept.ts` (new), `lib/shrink-photo.ts`. Pictures: `docs/design/screenshots/applying.md`.

## D-157 Somebody reads all the Amharic (the founder's request of 25 December 2026, part 3)

**Asked for by the founder on 25 December 2026** as part 3 of four: every Amharic word of MarkX was
written by an AI, and somebody whose mother tongue it is must read them all before real customers
come. Branch `claude/zen-faraday-pw4a2c-part3`, from `main` at `f4e0c59`. **Builds on** D-061, D-127,
D-148, D-151 and D-153. One migration (`0054`: two empty tables). **Nothing deployed; no account, no
paid resource, no money.** Three PROVISIONAL values, P-157-1 to P-157-3, and no new question.

### 1. The list of the texts

- **`apps/api/markx/amharic/texts.json` holds every Amharic text** that a buyer, a shop or staff can
  meet, each with its English and where it is met: some 3,350, about 23,000 words. The pages have most of
  them; the rest are the messages by Telegram, email and SMS, the bot's words, the notice at checkout and
  the descriptions of the settings. The names that staff give stand in the database and are read there: the
  categories, the delivery zones and areas, and a product's details, such as its colour.
- **Two tools write it, nobody by hand.** One asks the TypeScript compiler which page reads which text
  (`apps/web/scripts/where-texts.mjs`), the other reads the messages and the API's own code
  (`apps/api/scripts/amharic_texts.py`). A test fails when a text was changed and the list was not, and
  when an Amharic text stands in the code in a way that the tools do not know.
- **Not in it:** the four rule texts (D-153), what only whoever runs the server sees, and lists of words
  that something is compared with.
- The bot's answers in both languages are written as an Amharic and an English text now; what it sends
  is the same, letter for letter.

### 2. Reading

- **"Amharic to read"** in the staff area, for every role; and `/reading` for somebody without an
  account, with a link. Chapters of about 15 minutes, in the order in which people meet the texts: what
  a visitor and a buyer reads, the messages, the pages of a shop, what MarkX says when something is not
  possible, the staff area.
- **"Right", or a better text below it.** The next unread text comes at once. An answer that did not arrive
  says so where it stands, or at the top of the page when the reader has gone on; it stays on the reader's
  phone until MarkX has it, and so does what is only written. What stands in curly brackets must still be there: the page says so while it
  is written, and the API checks it again.
- **What was read belongs to the text itself,** by its Amharic and English: a pair that stands in several
  places is read once, and when a later version changes a text only that one is unread again. A taken
  correction is finished for good once MarkX has it: should the older words ever come back, they are read anew.
- **The link** is made by the super administrator, shown once, and works until it is ended, at most 60
  days. Its token becomes a cookie that goes to `/api/v1/reading` alone, and no other route looks at it.

### 3. Deciding

- The super administrator sees the old and the new text one above the other, "Take it" or "Leave it", and
  may think again. Of several corrections of one text one is taken. Nothing on MarkX changes by it.
- `infra/production/deploy.sh amharic-corrections` prints the taken ones; `scripts/take_amharic.py` puts
  them where the texts stand and refuses what does not fit: `docs/runbooks/amharic-corrections.md`.

### 4. PROVISIONAL values, three

| Id | Value | Why |
| --- | --- | --- |
| P-157-1 | A reader's link works for at most 60 days | The founder's own number, named as provisional |
| P-157-2 | A chapter is counted at 8 seconds for each text and 120 Amharic words a minute, 15 minutes in all | A guess until somebody has read some: 43 chapters |
| P-157-3 | Every member of staff may read and propose; only the super administrator makes links and decides | As with the rules (D-153) |

### 5. The existing tests that were changed

| Where | What changed |
| --- | --- |
| `menu.test.ts`, the journeys `admin-queues` and `staff-on-a-phone` | The staff area has one page more, for every role: 29, not 28 |
| `test_protection.py` | The two new tables stand among those that nobody reads for figures |
| The journey `every-page-a11y` | Looks at the new staff pages too |

None checks less than before.

### 6. New tests

`tests/api/test_d157_somebody_reads_all_the_amharic.py`, `tests/unit/test_d157_the_list_of_the_amharic.py`
(which corrects every one of the texts in a copy of the code, and reads it again),
`tests/deployment/test_d157_amharic_corrections.py`; in the web app `reading.test.ts` and
`where-texts.test.ts`; and the journey `amharic-reading.mjs`, in Chromium, in the engines of Safari and
Firefox, and on the small, slow phone.

## D-158 A forgotten staff password (the founder's request of 25 December 2026, part 4)

**Asked for by the founder on 25 December 2026** as part 4 of four. Branch
`claude/zen-faraday-pw4a2c-part4`, from `main` at `a2ed470`. **Builds on** D-119, D-127, D-130 and D-151,
whose link it widens. One migration (`0055`: one column). **Nothing deployed; no account, no paid
resource, no money.** Two PROVISIONAL values, P-158-1 and P-158-2, and no new question.

### 1. The link says what was lost

- **Another super administrator** chooses beside the name: the authenticator, the password, or both.
  Nothing is chosen beforehand. For both they first say that they have spoken with the person; the record
  of actions keeps that.
- **The person** signs in with their own Telegram account, as before. Who forgot the password gives a
  code from the authenticator and types a new password twice. Who lost both sets up a new authenticator
  and a new password in one step: nothing counts before the first code from the new one is right.
- **A link opens only what it was made for.** The staff sign-in says who can help.
- **The rest is as in D-151:** the limits on wrong tries, one link at a time, 24 hours, its end with the role
  of whoever made it, the end of every other sign-in, the messages, the record of actions.

### 2. The command for the only super administrator

- It asks what was lost, and for both whether whoever runs it has spoken with the person.
- **It works through a pipe:** every question is a line, every answer is a line, and an answer that is
  missing is a no. `deploy.sh` asks Docker for a terminal only where there is one.
- **It can send the link straight to that person's own Telegram account** through MarkX's bot, behind a
  button: then it stands on no screen, and neither in the database nor in a log. When Telegram does not
  take it, the link opens nothing any more.

### 3. PROVISIONAL values, two

| Id | Value | Why |
| --- | --- | --- |
| P-158-1 | A link for both needs somebody to say that they have spoken with the person | Neither the password nor a code shows then who it is |
| P-158-2 | The command may send the link through MarkX's bot | It then passes through Telegram, and through no hand and no screen |

### 4. The existing tests that were changed

| Where | What changed |
| --- | --- |
| `test_d151_staff_change_their_own_keys.py` | The command's new questions are answered, and five more ways to answer them wrongly make no link |
| `test_d151_staff_authenticator.py` | The case with a terminal runs in a real one; a second case goes through a pipe |
| `staff-keys.test.ts` | One test more, for the words at the sign-in |
| The journey `staff-keys` | Says what was lost before the question; two parts more |
| All journeys (`e2e/phone.mjs`) | They let a page end reading itself again, ten seconds at the most, before they leave it: WebKit writes "Load failed" on a page that is being left. What a page says itself still counts |

None checks less than before.

### 5. New tests

`tests/api/test_d158_a_forgotten_staff_password.py`, which also runs the command as a program of its own and
answers question by question.

## D-159 The last check of D-155 to D-158 (the founder's request of 25 December 2026)

**Asked for by the founder on 25 December 2026**: after the four parts somebody who had only the request
and the code read everything since `3c2779d` as one change, on a fresh copy of `main` at `ec7fe60`; every
test and every journey ran there once more. Branch `claude/zen-faraday-pw4a2c-part5`. No migration, no new
value, no new question. **Nothing deployed.**

### 1. What it repairs

- **A photo of a gate with too many pixels** is told so on the account page. D-156 gave that refusal words
  of its own, and the list of this page did not have them: it said "Something went wrong". The test that
  holds the list to the API's code did not see the function in which the refusal is worded now; it looks at
  every such function, and at every list.
- **`docs/DEPLOYMENT.md`** says how large a file nginx lets through since D-156.
- **What MarkX decided about an application** comes to Telegram in words of its own, with a button to the
  shop's page: approved, not approved, something more is needed. The page of D-156 promises that MarkX
  tells the shop there; the message said only that there is a new one. The reason stays on MarkX. The guide
  for shops says it too.
- `rollback.md` says what an older release does on the database of D-155 to D-158.
- `ARCHITECTURE.md`, `SETUP.md`, the list of what is never deleted, and two changed checks in the lists of
  D-156 and D-158.

### 2. What was changed among the existing tests

`account-words.test.ts` reads one function more, and has one test more. None checks less. New:
`tests/api/test_d159_the_last_check.py`.

## D-160 Small things: a visit that speaks at once, two Telegram numbers, the names of details (the founder's request of 25 December 2026, evening, part 1)

**Asked for by the founder on 25 December 2026** as part 1 of three and a last check, "the first fifty
orders reach their buyers". Branch `claude/inspiring-meitner-ct7ure`, from `main` at `9718a5f`.
**Changes** D-152 (the line and what it loads), D-151 and D-158 (the page of a link), D-101 and D-150 (the
staff sign-in) and D-157 (a name that staff gave). No migration. **Nothing deployed; no account, no paid
resource, no money; the real Google was never asked.** No PROVISIONAL value and no new question.

**The founder accepted on 25 December 2026, as they are, the ten values that were PROVISIONAL until now:
P-155-1, P-156-1 to P-156-4, P-157-1 to P-157-3, P-158-1 and P-158-2.** They are decided and need no more
confirming.

### 1. The visit to Google Cloud speaks at once

- **The line says a word before it loads anything,** and then loads two files of about 110 KB, not the
  whole repository of 184 MB; a file that breaks off on the way is loaded again, and the line says so. The first knows the second by its SHA-256: when they do not fit, because a new
  version is just arriving, nothing begins, and the visit says to paste the line again in five minutes.
- **Before the first question to Google** it says that Google may ask for permission, and to press
  "Authorize". When the account that is open cannot see MarkX's project, it says which one is open and
  gives the address where another one is chosen.
- **Whatever takes longer than ten seconds says that it is still working,** one call that does not come back
  and many short ones in a row; never while the founder is asked something.
- **The test restore** fetches the code of the server's release for itself, only `apps/api` and `infra`: 14
  MB. At the end the two files are gone too.

### 2. Two Telegram numbers on one phone

- **The staff sign-in says with which account somebody is signed in,** and that it must be the Telegram
  account of the staff account. One press signs out, shows Telegram and nothing else, and leads back to the
  same place. After a wrong password or code the words name the account too.
- **The page of a link** (D-151, D-158) has the Telegram sign-in on it. When the link does not work for the
  account that is open, it says which one that is and that the link may belong to another one; the
  link stays in the tab, so that it works after the change without being opened again.
- **A Telegram account that has no account on MarkX** makes none on these two pages, as long as MarkX asks
  before it makes one (D-120), as it ships.
- **All of it reads the same for everybody.** MarkX does not say whether an account belongs to its staff.

### 3. The names of a product's details

- **"Catalogue setup" corrects the Amharic and the English name** of a detail and of each of its choices,
  such as "Colour" and "Black". Products, filters and carts have the new name within a minute; an order keeps the
  words it was placed with. Only what was changed is sent, and the record of actions keeps both.
- **A correction that the founder took** and that stands there now is finished at once (D-157).

### 4. Pillow

13.1.0 is not out (13.0.0 is the newest on 25 December 2026). Its exception stays until 15 January 2027.

### 5. The existing tests that were changed

| Where | What changed |
| --- | --- |
| `test_d152_google_visit.py` | The pasted line is the new one, in both languages of the runbook |
| `staff-next.test.ts` | Whoever is signed in also has the way to another account, which keeps the page they came for |
| `staff-keys.test.ts` | Two tests more |
| The journey `setup-and-account` | Presses "Add an option" by its name: a detail's card has more than one fold now |

None checks less than before.

### 6. New tests

`tests/deployment/test_d160_the_visit_speaks_at_once.py`, which runs the pasted line itself in a shell;
`tests/api/test_d160_names_of_details.py`; the journey `e2e/two-numbers.mjs`. They fail on the code before D-160.

### 7. What remains

- **UNKNOWN:** the first run of the visit on the real Google (D-152); whether Google's page for choosing an
  account leads back to Cloud Shell in every phone's browser.
- A native speaker's look at the Amharic.

**Where:** `infra/production/google_visit.py`; `apps/api/markx/catalog/service.py` (`correct_names`);
`apps/web`: `components/admin/AnotherAccount.tsx` (new), `LostAuthenticator.tsx`, `components/TelegramSignIn.tsx`,
`app/[lang]/admin/sign-in`, `new-authenticator`, `(desk)/setup`. Pictures:
`docs/design/screenshots/two-numbers.md`.

## D-161 The rider gets a link (the founder's request of 25 December 2026, evening, part 2)

**Asked for by the founder on 25 December 2026** as part 2 of three: when a shop sends an order with its
rider, the rider got nothing from MarkX. **Follows** the blueprint's S-15. Branch
`claude/inspiring-meitner-ct7ure-part2`, from `main` at `242028c`. **Builds on** D-044, D-048, D-099,
D-102, D-107, D-108 and D-134. One migration (`0056`: one new, empty table). **Nothing deployed; no
account, no paid resource, no money.** Four PROVISIONAL values, P-161-1 to P-161-4, and no new question.

### 1. The link

- **Made with "Send with a rider",** by the shop or by staff, for every parcel that somebody brings to a door. It
  stands first on the shop's page of the order until somebody has opened it. An order that is collected, and a
  digital one, have none. A parcel that was on its way before this version has none either; its shop can make one.
- **Passed on with one press,** with what the phone itself offers for sharing. Telegram, WhatsApp, SMS and "Copy"
  stand below by name; they open the app itself, so that the link goes through no website.
- **In the bot,** "On its way" is followed by a message that the shop forwards to its rider. The words name the shop
  and the order, in both languages, and never the buyer.
- **It ends** with the delivery, after 72 hours, with a newer link, and when the shop ends it.

### 2. What the rider sees

One page, in Amharic first, for a phone of 320 pixels, dark on white and large: what to take along; the shop
and its number; the area, the landmark, the note and the photo of the gate; the buyer and how to call; what is
to be paid, by which way and to whom. It weighs 180 KB and asks for the delivery itself once it stands there.
It gives out nothing that the shop does not see, and not the handover code.

### 3. The two answers

- **"Handed over"** takes the six digits that the buyer says, and does exactly what it does when the shop types
  them. Wrong codes count together with the shop's: five, and then staff give the buyer a new code.
- **"It did not work"** with one of four reasons is the shop's own "Delivery failed". The shop is told at once,
  in MarkX and in Telegram; also when the rider handed it over.
- **Pressed again after a lost answer,** nothing is done or counted twice: a link that has done its work says how the
  delivery stands, and a wrong code that comes with the number of the same press is not counted again.
- **The history** says "by the rider", for the buyer, the shop and staff.

### 4. What keeps it safe

- The token stands after the "#" of the address, which no browser sends to a server, and comes to the API in
  the body of a call: it is in no log. It is derived from the server's secret, as the handover code: no table holds
  it, and the outbox keeps only which link and for whom.
- Only roles that may see how to reach the buyer have the link (C.3). For staff it is shown when they ask, and
  written down; so is every look at the photo of a gate.
- Once the delivery has ended, or the link, nothing about the buyer is given out. A link that was replaced, ended or is
  over gets the same answer as one that never was.
- Every action takes the locks of the others: the seller order, its shipment, then the link.
- Search engines are asked to stay away.

### 5. PROVISIONAL values, four

| Id | Value | Why |
| --- | --- | --- |
| P-161-1 | A link works for at most 72 hours | The founder's own number |
| P-161-2 | The rider writes down no payment | The founder's own; the money belongs to the shop |
| P-161-3 | Staff who may send a parcel can see its link and pass it on, which is written down; only the shop ends it and makes another | A rider whom MarkX's staff found is told by them. Behind the link stands the photo of the gate too, which staff do not see otherwise (D-107) |
| P-161-4 | The rider sees both numbers that the buyer gave, and not the point on the map | The second number is there for the delivery; the map was not asked for |

### 6. The existing tests that were changed

| Where | What changed |
| --- | --- |
| `test_protection.py` | The new table is among those that nobody reads for figures |
| `notifications.test.ts` | Two messages more |
| `guide.test.ts` | The guide names one button more |
| The journey `every-page-a11y` | Looks at the rider's page too |

None checks less than before.

### 7. New tests

`tests/api/test_d161_the_rider_gets_a_link.py`, `rider.test.ts` and the journey `e2e/rider-link.mjs`, in Chromium, in
the engines of Safari and Firefox and on the small, slow phone. They fail on the code before D-161.

### 8. What remains

- **UNKNOWN:** how each phone's own window for sharing looks, and whether every phone opens Telegram, WhatsApp and
  SMS by their own addresses: no real phone was tried. "Copy" is there for the others.
- The draft of the privacy notice says that the rider sees it, and for how long. A text that the founder has saved or
  published already does not change by itself.
- A native speaker's look at the Amharic.

**Where:** `apps/api/markx/rider/` (new), `delivery/rider_links.py` (new), `telegram_bot/rider_link.py` (new),
`orders/service.py`, `images/gate_photos.py`; `migrations/versions/20261230_1500_the_rider_gets_a_link.py`; `apps/web`:
`app/[lang]/rider`, `components/rider/`, `components/seller/RiderLink.tsx`, `components/admin/StaffRiderLink.tsx`,
`lib/rider-words.ts` (new). Pictures: `docs/design/screenshots/rider-link.md`.

## D-162 How far MarkX is, on the founder's phone (the founder's request of 25 December 2026, evening, part 3)

**Asked for by the founder on 25 December 2026** as part 3 of three: the gate before real customers has twelve marks
(the blueprint, Part One, 7.1), and "Today" showed two of them. Branch `claude/inspiring-meitner-ct7ure-part3`, from
`main` at `0140e0b`. **Builds on** D-134, D-138, D-146, D-148, D-152, D-153 and D-157. One migration (`0057`: one new,
empty table and one new, empty column). **Nothing deployed; no account, no paid resource, no money.** Four PROVISIONAL
values, P-162-1 to P-162-4, and no new question.

### 1. The page

"Before real customers", for the super administrator only, linked from the first goal on "Today" and under "More". The
twelve marks stand there in plain words, each "Done", "Not done" or "Not known", and each that is not done has its next
step in one sentence, with the page to open where there is one.

### 2. What MarkX says itself, and nobody can tick

| Mark | What is read at that moment |
| --- | --- |
| 2 | Whether the site has a name of its own, whether its email comes from that name, whether people can sign in with Google |
| 3 | Which of the four rules are published |
| 5 | The day of the last test restore on another machine that passed |
| 6 | Whether alarms reach Telegram, whether the "are you a person" check is on, whether there is a second active super administrator |
| 7 | How many Amharic texts are read, which corrections wait, and which were taken and are not in this version yet |
| 9 | The audit's open items: closed in the code (D-134) |
| 11, 12 | The shops, the products with a photo and the orders, counted as on "Today" |

**Alarms** reach Telegram when it is set up and Telegram has taken one; from now on MarkX notes when it did, for its own
alarms and for the test alarm of `deploy.sh alert-test`. When a newer one was tried and not taken, the mark says no;
before the first one that is noted it says "not known". **Email** counts only when all its settings are there.

### 3. What the founder says

The legal check, the lawyer, the changed secrets, the key, the watch from outside, the phones, the test data and the most
wanted products. One press opens a short note; the name and the day stay beside it. It can be taken back after a
question, and both stand in the record of actions with the note. Nothing is deleted. Whoever has an older page open takes
back only what they have read.

### 4. What the page never shows

No setting's value, no chat's number, no address and nothing about a buyer: only yes, no, numbers and days. A note that
looks like a password, a key or a phone's or a chat's number, also with gaps, is refused in words, and what was typed
stays. That helps against a slip; the line under the field says what does not belong there.

### 5. PROVISIONAL values, four

| Id | Value | Why |
| --- | --- | --- |
| P-162-1 | A mark is "Not done" when MarkX itself reads a no; "Not known" when only something is unsaid or cannot be read; "Done" when everything in it is yes | Nothing looks done that is not |
| P-162-2 | The eight things of section 3 are the founder's to say; every super administrator may, and may take back what another said | It is always written down who did |
| P-162-3 | A test restore counts only when it was made on another machine than the server, however long ago; its day stands there | Mark 5 asks for a separate machine |
| P-162-4 | Mark 9 is read as closed from the code, not from a new audit | D-134 closed the three items |

### 6. The existing tests that were changed

| Where | What changed |
| --- | --- |
| `test_protection.py` | The new table is among those that nobody reads for figures |
| `menu.test.ts`; the journeys `staff-on-a-phone` and `admin-queues` | The staff's menu has 30 pages instead of 29 |
| The journey `every-page-a11y` | Looks at the new page too |

None checks less than before.

### 7. New tests

`tests/api/test_d162_before_real_customers.py`, `launch.test.ts` (a word for everything the API can say) and the journey
`e2e/before-customers.mjs`. They fail on the code before D-162.

### 8. What remains

- What the page says about the live site is UNKNOWN until this version runs there.
- MarkX cannot see the watch from outside or who reads the Telegram group; the founder says so.
- A native speaker's look at the Amharic.

**Where:** `apps/api/markx/admin/launch.py`, `admin/models.py` (new), `ops/service.py`, `ops/notify.py`;
`migrations/versions/20261231_0900_before_real_customers.py`; `apps/web`: `app/[lang]/admin/(desk)/before-customers`,
`components/admin/LaunchSay.tsx`, `lib/launch.ts` (new). Pictures: `docs/design/screenshots/before-customers.md`.

## D-163 The last check of D-160 to D-162 (the founder's request of 25 December 2026, evening)

**Asked for by the founder on 25 December 2026:** a fresh copy of `main` (`aac6be2`), read as one change by somebody new,
with every test and every journey run once more and the main ways walked on the pages in both languages. Branch
`claude/inspiring-meitner-ct7ure-part4`. No migration. **Nothing deployed.** One PROVISIONAL value, P-163-1.

### 1. What was repaired

- **Another link opened in the same tab** works also on a slow phone. Next.js writes the address of a page back once
  more just after it opened; a link opened in that moment is now kept at once, from what the browser itself says. It
  holds for every page that is opened with a link of its own (D-122, D-127, D-135, D-151, D-161). The journey of the
  rider on the small, slow phone found it, on `main` after the merge of D-162.
- **A parcel that is sent once more** goes with whoever is named this time. The name and the number of the rider before
  do not stay, and the new link is offered to nobody of an earlier try.
- **The API keeps an idle connection for 75 seconds** instead of 5: longer than nginx (60) and Node (5), which send the
  next press on one of them. A press in the very moment in which the API ended one came back as an error. The journey on
  the small, slow phone met it once. On the server it holds from the next deploy on.

### 2. PROVISIONAL value

| Id | Value | Why |
| --- | --- | --- |
| P-163-1 | When a parcel is sent again and no name or number is typed, none stands there, also when the same rider goes | A missing number is asked for; a wrong one is trusted |

### 3. Tests

`tests/api/test_d163_the_last_check.py`, `tests/deployment/test_d163_idle_connections.py`, four cases in `email-link.test.ts` and one step more in the journey
`e2e/rider-link.mjs`. All three repairs fail in them on the code before D-163; the cases in which nothing was wrong pass there
too.

One existing test was changed: in `test_d151_staff_change_their_own_keys.py` two tests ask for an authenticator code once
and use that very code again. Before, each call took the code of its moment, and when the half minute ended between two
calls the "used" code was a new one. They check the same, and now also across the turn of the half minute.

**Where:** `orders/service.py` (`_dispatch`); `apps/web`: `components/EmailLinks.tsx`, `lib/email-link.ts`;
`apps/api/Dockerfile`, `infra/production/compose.yaml`, `infra/production/nginx/nginx.conf`.

## D-164 The rider finds the door, and small things (the founder's request of 26 December 2026, part 1)

**Asked for by the founder on 26 December 2026** as part 1 of four and a last check, "nobody misses an order". Branch
`claude/stoic-einstein-9r6l6k`, from `main` at `f2f44c6`. **Builds on** D-107, D-108, D-134, D-161 and D-163. One migration
(`0058`: three new, empty columns). **Nothing deployed; no account, no paid resource, no money.** Three PROVISIONAL values,
P-164-1 to P-164-3, and no new question.

**The founder accepted on 26 December 2026, as they are, the eight values P-161-1 to P-161-3, P-162-1 to P-162-4 and
P-163-1.** They are decided and need no more confirming. **P-161-4 is changed by him:** the rider sees both numbers and,
since now, the point on the map.

### 1. The place on the map

- **One button, "Use the place where I am now",** where a buyer types an address, on the account and at checkout, and where
  a guest does. One line says when to press it. The phone is asked only after that press. Nobody types or reads a number.
- **While the phone looks,** nothing goes on without it: whoever saves or reviews then is led back, or presses "Go on without
  it". A point does not stay when another area is chosen.
- **It can be taken away again:** before the address is saved, and afterwards on the saved address. An order keeps the
  point that it was placed with, as it keeps the rest of its address.
- **"Open the map"** stands on the shop's page of an order from the moment the landmark does, and on the rider's page as
  long as the link works. It opens the phone's own map: on Android whatever is set up there, on an iPhone Apple's,
  elsewhere OpenStreetMap, as for a shop's own place.
- Whoever only has the link of an order sees no place, as before. The role for figures does not read it.

### 2. What a buyer reads is exact

- Beside the photo of the gate stands who can see it, and until when; MarkX's staff too, when they help with the delivery.
- After "It did not work" the buyer reads that the rider said so: in MarkX, in Telegram and on the page of the order. The
  shop and staff read the same. When the shop says it, the words name the shop alone.
- The draft of the privacy notice says all of this, and that the map's own app gets the point. A text that the founder has
  saved or published already does not change by itself.

### 3. The same rider once more

One press writes the rider of before, with name and number, into the form; the ordinary button sends the parcel. Staff have
the same. In the bot one button sends it with the same rider, and no name stands there. **The history keeps who the rider was
each time,** for the shop and for staff. Of a parcel from before this version only the last one is known.

### 4. The shop's page, and the staff's history

Both numbers that the buyer gave have a button to call. In the staff's history everybody who acted is named in the language
of the page.

### 5. Pillow

13.1.0 is not out (13.0.0 is the newest on 26 December 2026). Its exception stays until 15 January 2027.

### 6. Page weight

The browser's own client of the API is a small one of MarkX's own now, instead of `openapi-fetch`, which the server side keeps;
a test holds the two to the same requests. The forms for an address carry only what they show of the areas. So every page is
1 to 2 KB lighter than before, with the new button: the fullest account page 208.7 KB, the checkouts 202 and 204.

### 7. PROVISIONAL values, three

| Id | Value | Why |
| --- | --- | --- |
| P-164-1 | A point that is more than 150 m off by the phone's own word is not taken; the phone may look for 20 seconds after its first rough answer | A wrong point sends the rider to a wrong door; no point does not |
| P-164-2 | The press for the same rider fills in the form and sends nothing; in the bot it sends | The number is seen before the link goes to it |
| P-164-3 | On a computer the map is OpenStreetMap | As for a shop's own place |

### 8. The existing tests that were changed

| Where | What changed |
| --- | --- |
| `test_d161_the_rider_gets_a_link.py` | After "It did not work" the buyer's message is the one that names the rider, and none names the shop |
| `test_protection.py` | The two new columns with a rider are among those that nobody reads for figures |
| `notifications.test.ts` | One message more |
| The journeys `setup-and-account` and `account-and-seller-centre` | Press "Save address" by its name: the form has a second button now |

None checks less than before.

### 9. New tests

`tests/api/test_d164_the_rider_finds_the_door.py`, `place.test.ts`, `the-door.test.ts`, cases in `browser.test.ts`,
`zones.test.ts` and `guest-checkout.test.ts`, and the journey `e2e/the-door.mjs`, in Chromium and in the engines of Safari
and Firefox. They fail on the code before D-164.

**The independent review** found no way for a place or a rider's name to reach somebody it is not for, and nothing wrong with
orders. It found, and this part repairs: an address could be saved while the phone was still looking, and went without its
point; at checkout a form that held only the point was passed over; the time ran while the phone's owner still read the
question; the draft of the privacy notice did not say that a placed order keeps its point.

### 10. What remains

- **No page asks a buyer for a second number.** The API takes one, and the shop's page shows it when it is there.
- **UNKNOWN:** how exact each phone's own answer is in Addis Ababa, and whether every phone opens its map from inside
  Telegram's own browser: no real phone was tried.
- A native speaker's look at the Amharic.

**Where:** `apps/api/markx/orders/received.py`, `orders/service.py` (`_track`, `delivery_failed`), `orders/selectors.py`,
`rider/service.py`, `accounts/service.py`, `telegram_bot/`; `migrations/versions/20261231_1500_who_the_rider_was_each_time.py`;
`apps/web`: `components/PlaceNow.tsx`, `SameRider.tsx`, `RiderThen.tsx`, `lib/place.ts` (new), `lib/api/browser.ts`. Pictures:
`docs/design/screenshots/the-door.md`.

## Decisions that need the founder

**F-01 to F-08 have PROVISIONAL answers (D-083), given at the founder's
request on 18 November 2026: the engineer's guess, which the founder must
confirm or change before MarkX goes live. F-09 and F-10 (raised in D-086)
were decided on 18 November 2026: see D-087 and D-088. F-11 to F-13
(D-089, SMS), F-14 and F-15 (D-090, file storage), F-16 to F-18 (D-091,
deployment), F-19 and F-20 (D-094, backups) and N-1 (D-092, notification
channels) are open and have no provisional answer: the code does the most cautious thing until the founder
decides. F-21 (D-098, staff conflict of interest) has a PROVISIONAL answer
(P-098-1, no override) that the founder must confirm or change. D-099
(order life-cycle hardening) sets seven PROVISIONAL values, P-099-1 to
P-099-7, listed in D-099, and raises F-22, which has a PROVISIONAL answer
(P-099-7). F-23 (raised 20 November 2026, product editing by staff whose
own shop proposed the product) is OPEN with no provisional answer. SI-1
(sign-in with Telegram for everyone, SMS off as a backup) was decided on
21 November 2026: see D-101, which sets eight PROVISIONAL values and rules,
P-101-1 to P-101-8, and raises F-24 and F-25, which the founder decided on
23 December 2026: with a code (F-25, D-130), and taken off for good by its
owner (F-24, D-135). D-103 (server readiness) sets three PROVISIONAL values, P-103-1 to
P-103-3, and leaves certificate renewal off until F-17 is decided. D-105 (backups) sets six PROVISIONAL values, P-105-1 to P-105-6, D-106 (five Release 1 features) five, P-106-1 to P-106-5, and D-107 (five more Release 1 features) seven, P-107-1 to P-107-7. D-108 (guest checkout C-07 and limits for new accounts AD-13, decided by the founder) sets eight, P-108-1 to P-108-8, and raises F-27 to F-29. F-27 and F-28 were decided by the founder on 25 November 2026 (D-109, which makes P-108-1 the founder's 30 days and sets one PROVISIONAL value, P-109-1); F-29 is OPEN (a recommendation given). D-111 (ready to launch on the Google Cloud server) sets five PROVISIONAL values, P-111-1 to P-111-5, and raises F-31 to F-33 (OPEN; recommendations given). D-112 (three fixes from the first launch on markx-server) sets one, P-112-1, and raises no question. D-113 (white and green, a photo for every product, no empty sub-city; the founder's request) sets six, P-113-1 to P-113-6, and raises no question. D-114 (a shop's own listings of anything legal, made to order, the category tree and the list of things never sold; the founder's request) sets seven, P-114-1 to P-114-7, and raises no question. D-115 (digital items: a file MarkX keeps, a licence key or the shop's own link, released when the shop records the payment; the founder's request) sets eleven, P-115-1 to P-115-11, and raises no new question; two points in it are UNKNOWN until a lawyer reads them. D-116 (MarkX's fee: 3% of every completed sale, capped per order and billed monthly; the founder's decision, which replaces D-088's zero fees) sets eight, P-116-1 to P-116-8, and raises F-34; one point in it, whether a bill must be a tax invoice, is UNKNOWN until an accountant or lawyer reads it. F-34 was decided by the founder on 8 December 2026 (3 months free, then 3%): D-117 builds it, sets five PROVISIONAL values, P-117-1 to P-117-5, and raises no new question; two points in it are UNKNOWN (Samson Mobile's approval day, and whether D-116's fee already runs on the server). D-118 (the dark green header and its side menu; anyone signed in may apply to sell; the founder's request) sets two, P-118-1 and P-118-2, and raises no question. D-119 (email and password for everyone, Telegram second, staff sign-in unchanged; the founder's decision, which replaces SI-1's Telegram only) sets twelve, P-119-1 to P-119-12, and raises F-35 (OPEN; a recommendation given); a native speaker's review of its Amharic is UNKNOWN. Its fixes after the outside review (section 11, 10 December 2026; the founder's rules) change P-119-4 and P-119-8, add ten, P-119-13 to P-119-22, and raise F-36 (OPEN; a recommendation given). F-35 was decided by the founder on 10 December 2026 (ask before a Telegram sign-in makes a new account): D-120 builds it, sets four PROVISIONAL values, P-120-1 to P-120-4, and raises no new question; how the Mini App's own screen shows the question is not built (the Mini App's screens are a known gap), and a native speaker's review of its Amharic is UNKNOWN. F-36 was decided by the founder on 11 December 2026 (a phone number never connects Telegram to an existing account; an invitation link made for the person does): D-121 builds it, sets twelve PROVISIONAL values, P-121-1 to P-121-12, and raises F-37 (decided by the founder on 22 December 2026: D-127); how many accounts made by number have no Telegram account on the server is UNKNOWN, and a native speaker's review of its Amharic is UNKNOWN. D-122 (email before the domain exists: confirming an address, and "Forgot password?" by email; the founder's request) sets thirteen, P-122-1 to P-122-13, and raises F-38 (its option b decided by the founder on 22 December 2026: D-128; option a OPEN, for when the domain exists); whether the emails reach people's inboxes is UNKNOWN until the founder's mailbox is set on the server. D-123 (the new design of the browsing pages; the founder's request) sets seven, P-123-1 to P-123-7, and raises no question, but "Best prices" can mean real deals only once the founder has a rule for what a deal is; a native speaker's review of its Amharic is UNKNOWN. D-124 (the new design of the account, the seller centre, the cart, checkout and the orders; the founder's request) sets eight, P-124-1 to P-124-8, and raises no question; a native speaker's review of its Amharic is UNKNOWN. D-125 (the API tests on GitHub in four parts; the founder's request) sets four, P-125-1 to P-125-4, about GitHub's checks only. D-126 (the checks tell the truth: three tests that failed by bad luck and the journeys' measures; the founder's request) sets none and raises no question. D-127 (nobody joins a team by a typed phone number; F-37, decided by the founder) sets ten, P-127-1 to P-127-10, and raises no question; F-37 is no longer in this list. D-128 (seven small repairs; F-38, option b, decided by the founder) sets three, P-128-1 to P-128-3, and raises no question; F-38 stays in this list for its option (a) only. The founder accepted the values of D-127 and D-128, thirteen in all, on 23 December 2026 (D-130). D-130 (a Telegram link alone opens nothing; F-25, decided by the founder) sets eight, P-130-1 to P-130-8, and raises no question; F-25 is no longer in this list; whether the bot's copy button and new messages look right on a real phone is UNKNOWN. D-131 (fair bills, and an address that comes back; the founder's request) sets six, P-131-1 to P-131-6; how MarkX gives a closed shop back what it owes it waits for the founder (D-131, section 7). D-132 (a buyer of a digital product is not left alone; the founder's request) sets nine, P-132-1 to P-132-9, and names what staff cannot do yet in such a case (D-132, section 3). The founder accepted the values of D-130, D-131 and D-132, twenty-three in all, on 23 December 2026, and decided how a closed shop is paid what MarkX owes it: by hand (D-133). D-133 (the second look before real customers; the founder's request) sets seven, P-133-1 to P-133-7, and raises no question. D-134 (fair reviews, sales that are not lost from the bills, old records and people's data; the founder's request) sets eight, P-134-1 to P-134-8, and raises no question; what the law asks of MarkX about people's data is UNKNOWN until a lawyer says it. D-135 (a Telegram account taken off for good, F-24; staff and a digital order that was said to be paid; decided by the founder) sets seven, P-135-1 to P-135-7, and raises no question; F-24 is no longer in this list. D-136 (the main journeys in other browsers and on a small, slow phone) sets two, P-136-1 and P-136-2, and raises no question. The founder accepted the values of D-133 to D-136, twenty-four in all, on 23 December 2026 (D-137). D-137 (what the second look left; the founder's request) sets five, P-137-1 to P-137-5, and raises no question. D-138 (backups that prove themselves; the founder's request) sets four, P-138-1 to P-138-4, and raises no question. D-139 (a shop is told before its products are hidden; the founder's request) sets seven, P-139-1 to P-139-7, and raises no question. D-140 (who asks for a product gets an answer; the founder's request) sets four, P-140-1 to P-140-4, and raises no question. D-141 (a shared link shows the product; the founder's request) sets four, P-141-1 to P-141-4, and raises no question. D-142 (a guide for shops, and help; the founder's request) sets no value and raises no question. D-143 (somebody looks from outside; the founder's request) sets none, and decides the first half of F-18. D-144 (the last look at all seven parts together; the founder's request) sets one, P-144-1, and raises no question. The founder accepted the values of D-137 to D-144, twenty-five in all, on 24 December 2026 (D-145). D-145 (the front door, and what the last night left; the founder's request) sets five, P-145-1 to P-145-5, and raises no question. D-146 (MarkX tells its staff; the founder's request) sets seven, P-146-1 to P-146-7, and raises no question; the Telegram group for staff (F-18) stays open. D-147 (a shop puts up its products in one sitting; the founder's request) sets three, P-147-1 to P-147-3, and raises no question. D-148 (the staff area on a phone; the founder's request) sets three, P-148-1 to P-148-3, and raises no question. D-149 (the last check of D-145 to D-148) sets none. The founder accepted the values of D-145 to D-148, eighteen in all, on 24 December 2026 (D-150). D-150 (small things the last report left; the founder's request) sets one, P-150-1, and raises no question. D-151 (staff change their own password and authenticator; the founder's request) sets two, P-151-1 and P-151-2, and raises no question. D-152 (one visit to Google Cloud; the founder's request) sets four, P-152-1 to P-152-4, and raises no question. D-153 (the rules of MarkX; the founder's request) sets four, P-153-1 to P-153-4, and raises no question. D-154 (the last check) sets none and raises none. The founder accepted the values of D-150 to D-153, eleven in all, on 25 December 2026 (D-155). D-155 (small things before the first thirty shops; the founder's request) sets one, P-155-1, and raises no question. D-156 (a shop applies in one sitting; the founder's request) sets four, P-156-1 to P-156-4, and raises no question. D-157 (somebody reads all the Amharic; the founder's request) sets three, P-157-1 to P-157-3, and raises no question. D-158 (a forgotten staff password; the founder's request) sets two, P-158-1 and P-158-2, and raises no question. D-159 (the last check) sets none and raises none. The founder accepted the values of D-155 to D-158, ten in all, on 25 December 2026 (D-160). D-160 (small things; the founder's request) sets none and raises none. D-161 (the rider gets a link; the founder's request) sets four, P-161-1 to P-161-4, and raises no question. D-162 (how far MarkX is, on the founder's phone; the founder's request) sets four, P-162-1 to P-162-4, and raises no question. D-163 (the last check) sets one, P-163-1, and raises no question. The founder accepted P-161-1 to P-161-3, P-162-1 to P-162-4 and P-163-1, eight in all, on 26 December 2026, and changed P-161-4 (D-164). D-164 (the rider finds the door; the founder's request) sets three, P-164-1 to P-164-3, and raises no question.** Treat this list as part of the launch
checklist. Each item says what the code does, what the engineer recommends
(now the provisional answer) and why, what it blocks, and whether the
founder's approval is required. When the founder decides one, it becomes a
`D-` entry above, this item is removed, and its `PROVISIONAL` marker in the
code and its line in `tests/unit/test_provisional_decisions.py` go.

### F-01 Where sellers' identity documents are stored

- **Provisional answer (D-083):** Cloudflare R2, private and encrypted. Not created: the founder must create the account and confirm before going live.

- **Today (D-090):** the adapters exist for Amazon S3 and Cloudflare R2 (and
  MinIO for laptops and tests), chosen by `MARKX_FILE_STORAGE_PROVIDER`, and a
  real server refuses to start without one of `s3` or `r2`. **No account or
  bucket exists, nothing was configured, and no document has ever left a
  laptop.** Deciding F-01 is now configuration, not code: create the two
  buckets (private for documents, public for pictures), a key scoped to
  them alone, and set the `MARKX_STORAGE_*` values on the server. Copying
  any existing file needs the founder's written approval
  (`scripts/copy_files_to_object_storage.py --execute --founder-approved`).
- **Recommendation:** a private, S3-compatible bucket at Cloudflare R2:
  server-side encryption on, no public access, reached only through the
  existing five-minute signed links. (Written before D-090: "the adapter
  interface does not change, so it is one new class". It is now built.) The blueprint already records R2 as an alternative with
  10 GB free and no download fees (F.6, marked [V]). If the founder would
  rather keep one provider, a private S3 bucket in the isolated MarkX AWS
  account (blueprint M.3) is equally correct and costs a little more.
- **Reason:** documents are the most sensitive data MarkX holds (G.11,
  "Sensitive"). They need a store that is private by default, encrypted, and
  separate from the public image bucket. Either option satisfies that; R2
  keeps the bill near zero while the pilot is small.
- **Blocks:** not development. **It blocks any real seller applying**, and so
  the controlled launch.
- **Founder's approval required: yes.** It is a paid account, a choice about
  where Ethiopian personal data lives, and the same question as blueprint O,
  question 1.

### F-02 Whether a transfer of ownership drops the seller to Level 0

- **Provisional answer (D-083):** yes, back to Level 0, business documents kept. Applies when transfer is built; confirm before going live.

- **Today:** transfer is not built (D-022). Nothing depends on the answer.
- **Recommendation:** yes, drop to Level 0 on transfer, and keep the business
  documents (licence, TIN certificate, shop photo) accepted, because they
  belong to the business and not to the person. The new owner then supplies
  one identity document and staff restore Level 2. Offers vanish from buyers'
  pages automatically while the level is below `sellers.min_level_to_publish`,
  so no extra mechanism is needed.
- **Reason:** Level 1 means "the owner's identity was checked" and Level 2
  builds on it (C.6). After a transfer that sentence is no longer true, and
  the badge would be claiming something nobody verified. Trust is the product
  (D.3).
- **Cost the founder should weigh:** the store goes dark to buyers until staff
  finish the re-check. If that is unacceptable, the alternative is to keep the
  level for a fixed grace period (seven days is a reasonable figure) with the
  re-check due inside it, and drop to Level 0 if it passes unanswered.
- **Blocks:** neither development nor launch, as long as transfer stays
  unbuilt. It blocks building transfer.
- **Founder's approval required: yes**, but not urgently.

### F-03 Whether an Ethiopian TIN always has exactly ten digits

- **Provisional answer (D-083):** ten digits, as today. Confirm against a real licence before going live.

- **Today:** the application form accepts exactly ten digits and rejects
  everything else (`_TIN` in `markx/sellers/service.py`). That came from the
  engineer, not from the blueprint, and it is recorded as a known limitation
  in `docs/DEVELOPMENT_STATUS.md`.
- **Recommendation:** the founder checks one or two real licences and confirms
  the length. If it turns out to vary, relax the rule to 9 to 13 digits and
  let staff reject a wrong number at review, where the licence document is in
  front of them anyway.
- **Reason:** a format rule that is stricter than reality turns a legitimate
  seller into "you cannot apply", and the founder would only learn of it as a
  seller who gave up. The real control is the staff check against the
  document, which happens either way.
- **Blocks:** not development. **It can block real pilot sellers** if ten is
  wrong.
- **Founder's approval required: yes**, and it is the cheapest of these to
  answer: one glance at a real TIN.

### F-04 Whether every used item needs Level 2, or only used phones

- **Provisional answer (D-083):** every used item, as today. Confirm before going live.

- **Today:** every offer with condition `used` needs Level 2, in every
  category (D-025). The blueprint says it of used phones.
- **Recommendation:** keep it as it is for the pilot. The launch wedge is
  phones, so the wider rule costs nothing today, and it is stricter rather
  than looser. Narrow it later, if a category needs it, by making the minimum
  level a setting per category.
- **Reason:** counterfeits and stolen goods are the risk the rule exists for
  (D.22, H.4), and nothing about a used laptop makes it safer than a used
  phone. Widening a restriction is safe; relaxing one needs evidence.
- **Blocks:** neither.
- **Founder's approval required: not to continue.** A decision is wanted
  before MarkX opens categories beyond phones and accessories.

### F-05 Whether a rejected applicant needs a fresh invitation

- **Provisional answer (D-083):** yes, as today. Confirm before going live.

- **Today:** yes. An invitation is used once (D-019), so a rejected applicant
  cannot reopen an application without staff issuing another one.
- **Recommendation:** keep it. Staff can issue a new invitation in one
  request, so an applicant who was rejected for a fixable reason (a blurred
  photo, a name mismatch) is let back in deliberately rather than
  automatically.
- **Reason:** onboarding is invite-only precisely so that staff decide who is
  in the queue (D.3). An invitation that survives rejection lets an applicant
  loop through the queue unchecked, which is the cheap abuse path here.
- **Note:** staff ask for better documents with "request documents" instead of
  rejecting, which keeps the application open. Rejection should be used when
  the answer is no, not when a document is poor.
- **Blocks:** neither.
- **Founder's approval required: no.** It follows from the blueprint's
  invite-only rule. It is written here so the founder can overrule it.
- **Note of 9 December 2026 (D-118):** the founder decided that anyone
  signed in may apply to sell, so invitations are off by default. While
  they are off, a rejected applicant may apply again and staff review the
  new application like any other (PROVISIONAL P-118-2). This rule applies
  whenever a super administrator switches invitations on again.

### F-06 What happens to a seller's two offers when products are merged

- **Provisional answer (D-083):** the survivor's offer stays. Applies when the merge path is built; confirm before going live.

- **Today:** merging a product that has any offers is refused with a clear
  message (D-026). Merging a product with no offers works and is tested.
- **Recommendation:** when the merge path is built, map each variant of the
  duplicate onto a variant of the survivor, move the offers, and where one
  seller ends up with two offers for the same variant and condition, **keep
  the offer that was already on the surviving product** and remove the other.
  Write an audit entry holding both prices and notify that seller so they can
  re-list if they preferred the other terms.
- **Reason:** the survivor's page is the one buyers are already looking at, so
  keeping its offer changes nothing a buyer has seen. Keeping the cheaper of
  the two instead would silently move a price the seller set, and MarkX never
  changes a seller's price without being told to. Removing rather than
  deleting keeps the price history and any order that points at the offer.
- **Blocks:** not development now. It blocks tidying duplicates once sellers
  are live, so it is wanted before the pilot catalogue collects them.
- **Founder's approval required: yes**, because the rule decides which of a
  seller's listings survives.

### F-07 Who may lift a staff takedown of a listing

- **Provisional answer (D-083):** the three moderating roles, as today. Confirm before going live.

- **Today:** any staff member who may take a listing down (super
  administrator, operations, catalogue) may also lift the hold, with a
  reason, through `POST /admin/offers/{id}/restore` (D-032). The seller
  then lists the item again with today's price and stock; nothing is
  published by the restore itself. A hold never expires on its own.
- **Recommendation:** keep it as it is for the pilot, and read the audit log
  for `offer.staff_restore` now and then. Narrow it later (to operations and
  the super administrator only, or to two different staff members) if a
  catalogue curator ever lifts a takedown operations made.
- **Reason:** the three roles that moderate listings are the three that know
  why a listing came down. A second-approver rule is right for money (C.5)
  and heavy for a relist.
- **Blocks:** nothing.
- **Founder's approval required: no.** It is written here so the founder can
  overrule it.

### F-08 How long search logs and rate-limit counters are kept

- **Provisional answer (D-083), implemented:** 180 days and one day, as settings, deleted daily by `retention.prune`. Confirm or change the periods before going live.

- **Before D-083:** kept for ever. `search_queries` gains one row per first
  page of a search (bounded per address by D-059); `rate_limit_counters`
  gains one row per address and window. Nothing deleted either, because
  deleting data needs the founder's written approval (`AGENTS.md`); the
  founder's request of 18 November 2026 gave it, provisionally.
- **Recommendation (PROVISIONAL — FOUNDER MAY CHANGE BEFORE LAUNCH):** keep
  search queries 180 days (enough for two seasons of the zero-result
  report; they hold no name or phone number, but may hold a signed-in
  buyer's id), and delete rate-limit counters a day after their window ends.
  A worker job would do both, and its first run would be reported.
- **Reason:** blueprint H.2 asks that retention periods are set; both tables
  otherwise grow without limit once real traffic arrives.
- **Blocks:** nothing before launch.
- **Founder's approval required: yes**, because it deletes rows.

### F-11 Which SMS provider (blueprint O.23)

- **Today:** none. The adapter is ready (D-089). Since SI-1 (D-101) SMS is
  switched off (`MARKX_SMS_PROVIDER=off`) and people sign in with Telegram;
  a provider is needed only to switch SMS back on as the backup.
- **What the founder decides:** the provider, from its price per message,
  sender-name approval for "MarkX" (and how long it takes), delivery
  reports, a test account, where it processes numbers (blueprint section M:
  nothing leaves Ethiopia with a local provider), and its API documentation.
- **Then the engineer:** writes its `SmsWireFormat` and tests from that
  documentation, configures the four `MARKX_SMS_*` values on the server, and
  tests one real message to the founder's own phone with the founder's
  permission.
- **Founder's approval required: yes** (cost, contract, personal data).

### F-12 What a delivery record keeps about the number, and for how long

- **Today (D-089):** a keyed hash of the number only, and records are never
  deleted. That is the most protective choice and loses nothing yet: support
  can find a number's records by hashing the number they are given.
- **Options:** (a) keep the hash only (today); (b) also keep the masked
  number (`+2519••••4567`) for support screens; (c) keep the whole number,
  like `otp_challenges` does. Separately, a retention period (for example 90
  days, then a daily job deletes older records), as F-08 did for search logs.
- **Blocks:** nothing before launch; retention should be set before real
  traffic.
- **Founder's approval required: yes** (personal data; deleting rows).

### F-13 SMS counting and cooldown details

- **Today (D-089):** the daily budget counts messages, not segments (a login
  code is one segment, so they agree today); the cooldown is 60 seconds and
  is not started by a message the provider certainly refused; the alert
  thresholds are 20% of at least 5 messages in an hour, and 15 minutes
  without a final status.
- **Options:** count segments in the budget once longer SMS notifications
  exist (each segment is billed); a longer cooldown, or a growing one after
  each resend. All are settings or a small change.
- **Founder's approval required: no** for the thresholds; **yes** for the
  budget's unit, which is a spending rule.

### N-1 Which channel carries order alerts: Telegram, SMS or both

- **Today (D-092):** both are built and tested against fakes, **neither is
  connected**. No bot exists (`MARKX_TELEGRAM_PUSH_PROVIDER` is `none` on a
  real server); no SMS provider is chosen (F-11) and
  `notifications.sms_enabled` is OFF. Every alert is in the in-app list
  only. **This is a launch blocker:** a seller who does not keep the
  dashboard open misses new orders, and an unanswered order expires in 30
  business minutes.
- **What the founder decides:** (a) Telegram only (free per message; needs
  the bot, and each seller links Telegram once); (b) SMS only (reaches every
  phone; each alert costs one or two messages; needs F-11 and a budget);
  (c) both, SMS as the fallback for people Telegram cannot reach (what the
  code does when both are on, `notifications.sms_only_without_telegram`), or
  SMS to everyone. Also: the daily notification SMS budget (200 by default)
  and whether buyers get SMS too or only sellers (today: every order alert
  in `texts.ORDER_TEXTS`, buyers included).
- **Then the engineer:** for Telegram, the bot's webhook and linking button
  on the web, `MARKX_TELEGRAM_PUSH_PROVIDER=bot_api`, re-reading the Bot API
  documentation; for SMS, F-11's wire format; then one real alert to the
  founder's own phone with permission, and the activation steps in
  `docs/DEPLOYMENT.md`.
- **Also open:** the duplicate-or-loss trade-off (D-092: Telegram may repeat
  after a crash, SMS may be lost after a crash, never repeated), retention of
  delivery records (with F-12), and a native speaker's review of the Amharic
  texts (blueprint I.3).
- **Founder's approval required: yes** (cost, accounts, personal data).

### F-14 How the stored files are protected against loss (blueprint F.6)

- **Today (D-094):** the backup service copies every stored object of both
  buckets, encrypted, into each backup set, with the database dump of the
  same moment, and restores them into new buckets with every checksum
  verified. **Tested against MinIO only; not connected** (it needs F-16's
  destination). Nothing else protects a file deleted or changed in a live
  bucket between two sets.
- **Still to decide:** whether to also turn on object versioning (S3) or a
  second scheduled copy (R2 has no versioning) on the live buckets, which
  would protect files changed between two nightly sets. Each costs storage.
- **Founder's approval required: yes** (a paid setting and where copies of
  personal documents may live; together with F-16).

### F-15 The pictures' own domain (blueprint F.6)

- **Today (D-090):** a real server refuses to start unless
  `MARKX_PUBLIC_MEDIA_BASE_URL` is an `https://` address on a host other
  than the site's. The web app needs the same origin in `MARKX_MEDIA_ORIGIN`
  (its security policy) at build time.
- **Options:** a subdomain such as `media.markx.et` on the CDN in front of
  the public bucket (R2's custom domain, or CloudFront for S3). The private
  bucket must never get a public domain.
- **Founder's approval required: yes** (DNS and the CDN account).

---

### F-16 Where the backup sets are kept off the server (blueprint H.2, F.13)

- **Today (D-094):** the backup service is built for any S3-compatible
  bucket (Amazon S3 or Cloudflare R2), refuses anything that is not off the
  server on staging and production, and is tested against MinIO. **No
  provider, account or bucket is chosen or created; MarkX has no off-server
  backup.**
- **Since D-096 (PROVISIONAL, to confirm here):** staging and production
  require S3 Object Lock in COMPLIANCE mode on the backup bucket, at least
  30 days, and refuse to start without it; the server's key cannot delete.
  This costs storage for the lock period. Cloudflare R2's own bucket locks
  are NOT VERIFIED with this code: test them before choosing R2.
- **To decide:** the provider (AWS S3 or Cloudflare R2), the bucket's
  location (backups hold personal data: blueprint O.1), confirming the
  object lock, its mode and its period (P-096-1 to P-096-4), and the
  spending. Also whether the blueprint's weekly copy to an
  encrypted drive the founder holds is kept (a second destination).
- **Blocks:** the controlled launch should not start without an off-server
  set, a passed drill and an alert channel (F-18). **Founder's approval
  required: yes** (a paid bucket; where copies of personal data live).

### F-17 The site's domain, its certificate and whether Cloudflare is in front

- **Today (D-091):** the proxy answers on one hostname (`MARKX_SITE_HOSTNAME`)
  with a certificate from `/etc/markx/tls`; the examples use
  `markx.example.invalid`. Nothing is registered.
- **Options:** Let's Encrypt with certbot on the server (the challenge path
  is ready), or Cloudflare in front with an origin certificate (blueprint
  M.2: Proposed), which also needs the real-address snippet and a firewall
  that admits Cloudflare only (`docs/runbooks/tls-certificates.md`). Whether
  `www.` exists and redirects. Whether HSTS later includes subdomains.
- **Founder's approval required: yes** (the domain, DNS, a Cloudflare
  account). Together with F-15 (the picture domain).
- **Since D-103:** the install step, renewal with certbot on a timer and the
  watch's expiry alert are built and rehearsed. Deciding F-17 is then
  configuration: `MARKX_TLS_RENEWAL=certbot` and `MARKX_ACME_EMAIL` for
  Let's Encrypt, or `none` with a Cloudflare origin certificate installed
  by `deploy.sh certificate install` (`docs/runbooks/tls-certificates.md`).

### F-18 An outside uptime monitor and error tracking (blueprint F.12)

- **Today:** `/api/v1/healthz/ready`, `/healthz/live` and `/healthz/worker`
  exist for a monitor; none is set up, and a failed nightly dump shows only
  as an unhealthy container. No error tracker.
- **Options:** a free uptime monitor polling the three endpoints and the
  certificate's expiry, alerting the founder's Telegram group; an error
  tracker on a free tier with personal data removed before sending.
- **Since D-105 (built, off):** the backup service calls an outside
  heartbeat address after each verified set (`MARKX_BACKUP_HEARTBEAT_URL`);
  the container watch and `deploy.sh alert-test` send to the staff Telegram
  group (`MARKX_ALERT_TELEGRAM_CHAT_ID`). **To decide:** which monitor
  receives the heartbeat (and alerts by a second channel, such as e-mail),
  and the alert group; then `deploy.sh alert-test --send-heartbeat` and a
  test alert confirmed on the phone. PROVISIONAL P-105-1, P-105-2.
- **Since D-143, the first half is decided by the founder (23 December 2026):** GitHub looks
  at the live site every half hour and opens an issue in the repository when it does not
  answer or its certificate ends soon. It is asked for every half hour; GitHub starts it far
  less often (D-149, section 3).
- **Since D-152 the monitor is decided too (24 December 2026):** Google's own uptime check,
  every five minutes, with an email to the founder. It is switched on in the visit to Google
  Cloud. **Still to decide:** the Telegram group for staff, where the heartbeat goes, and error
  tracking.
- **Founder's approval required: yes** (accounts; error tracking sends data
  out).

### F-19 Who holds the backup recovery key, and where (D-094)

- **Today:** the backups are encrypted to a recovery key whose private half
  never goes on the server. No real key has been made.
- **To decide:** who holds it (the founder, and a second trusted person for
  when the founder is unavailable: blueprint H.6), in which two separate
  places (for example a password manager with emergency access, and an
  encrypted USB key or a sealed printed copy in a safe), and the yearly
  rotation. **Losing every copy makes every backup unreadable, for ever.**
  Keeping it beside the server's passwords would not protect against losing
  both.
- **Since D-105:** the **secrets copy** (`deploy.sh escrow-secrets`: the
  application keys, the database passwords, the certificate key, encrypted
  to the recovery key) is kept in the same two places as the recovery key,
  and a copy is also kept, locked, in the backup bucket (PROVISIONAL
  P-105-5). The runbook says how to keep it from a phone only. Also to
  decide: which staff member signs in at each monthly drill (it needs their
  password and the code on their phone at that moment).
- **Since D-152 the two places are decided (24 December 2026):** Google's Secret Manager in the
  founder's own account, and paper; then the key leaves the server. **Still to decide:** a
  second trusted person, and the yearly rotation.
- **Founder's approval required: yes.**

### F-20 How long backups are kept (D-094)

- **Today:** staging and production refuse to start the backup service
  without `MARKX_BACKUP_RETENTION_DAYS` (0 keeps everything) and
  `MARKX_BACKUP_RETENTION_MIN_SETS`; a laptop keeps 7 days and 3 sets. The
  newest complete set is never deleted. The blueprint says 30 days (H.2);
  that is not chosen here.
- **Since D-096:** retention no longer runs on the server. It is `prune`,
  run away from the server with its own delete key (PROVISIONAL P-096-5:
  by hand, monthly, at the drill), and it cannot remove anything before
  its object lock ends.
- **To decide:** the days and the minimum number of sets, with the legal
  retention of the personal data in them (the founder's own checks) and
  the storage cost; who runs retention and how often (P-096-5).
- **Founder's approval required: yes.**

### F-21 What happens when no other member of staff can act on a conflicted case (D-098)

- **Today (PROVISIONAL P-098-1):** a member of staff is refused any staff
  action on a store they belong to, an order they placed, or a review or
  report they wrote, and there is no override. If nobody else can act, the
  case waits (a dispute's decision date passes; a takedown or report stays
  open).
- **To decide:** whether that is acceptable for the pilot (for example by
  making sure two people hold each staff role), or whether a second
  person's approval, or the founder's, should be able to unblock it. No
  override is built until the founder decides.
- **Founder's approval required: yes.**

### F-22 Whether staff may close a stalled delivery or release its stock (D-099)

- **Today (PROVISIONAL P-099-7):** a part out for delivery or after a
  failed handover past its time limit is reported to staff and stops taking
  one of the buyer's open-order places, but keeps its status and its stock
  until the shop records the handover or the return. Staff follow it up
  with the shop; they have no button to end it or release its stock.
- **To decide:** whether staff should be able to record "the goods are back
  at the shop" (releasing the stock) or "lost" on a shop's behalf, and with
  what evidence; and the six time limits and caps P-099-1 to P-099-6.
- **Founder's approval required: yes.**

### F-23 May staff edit a product their own shop proposed? (OPEN)

**OPEN.** "May a staff member edit the text, variants, aliases or pictures
of a product their own shop proposed? Today they can. Editing is not
deciding, but product pages are shared by every seller."

- **Today (checked in the code, 20 November 2026):** the D-098 check
  (`_refuse_own_proposal` in `markx/catalog/service.py`) refuses such a
  staff member only for approving, archiving and merging the product.
  Changing its text (`update_product_text`), adding variants
  (`add_variant`), adding or removing aliases (`add_alias`,
  `remove_alias`) and adding catalogue pictures (`add_catalogue_image` in
  `markx/images/service.py`) have no such check; removing a picture checks
  only the shop that took it, and a catalogue picture has none. Every
  change is in the audit log.
- **To decide:** whether these edits should also be refused for a member
  of the proposing shop (as decisions are), allowed but shown to another
  member of staff, or left as they are. Nothing is changed until the
  founder decides.
- **Founder's approval required: yes.**

### F-26 May the seller bot show what was ordered? (D-102)

- **Today (P-102-6):** no. An order in the bot shows its code, state,
  number of items and minutes left. To see the products, the seller taps
  "Open in MarkX".
- **Why:** the rule for everything that leaves the server (D-092): a
  Telegram message sits on Telegram's servers. A seller deciding in the
  bot whether to accept would decide faster knowing what was ordered.
- **Options:** (a) keep it as it is; (b) show the product names and
  quantities (the buyer's name, number and address never); (c) (b) plus
  the price.
- **Engineer's recommendation:** (b) before launch: the products are the
  store's own public listings, and a seller who cannot see them will open
  the website for every order anyway.
- **Founder's approval required: yes** (what leaves MarkX).
- **Decided (21 November 2026):** the founder chose product names only,
  never any buyer detail, in both languages, shortened when long. Built in
  D-104 section 1.

### F-27 How long a signed-in account counts as new (D-108, P-108-1)

- **Today:** 0 days, the founder's choice of 24 November 2026: no signed-in
  account has the new-buyer limits (ETB 50,000 at the door, one open order);
  every guest has them. Operations set `risk.new_account_days` in the admin
  settings screen; it takes effect at once, audit-logged.
- **To decide:** when to switch it on, and for how long; whether a completed
  order should end it sooner (today it does not, P-108-8).
- **Engineer's recommendation:** 30 days once real buyers arrive. At the
  launch every account is new, so for the first month nobody could buy a
  flagship phone or a laptop at the door: weigh that against the pilot.
- **Founder's approval required: yes.**
- **Decided by the founder (25 November 2026):** brand-new signed-in
  accounts get the new-buyer limits for their first 30 days; P-108-1 is 30.
  Whether a completed order should end it sooner was not decided (P-108-8
  stays: it does not). Built in D-109, sections 1 and 2.

### F-28 What a guest may do besides follow the link (D-108)

- **Today:** nothing ("nothing more"): no cancelling, no "the goods are
  right", no problem report, no review, and a lost link cannot be sent
  again (MarkX has no confirmed way to reach a guest).
- **Options:** (a) as today; (b) cancel from the link while the shop has not
  answered, which frees the shop's stock sooner; (c) report a problem from
  the link; (d) send the link to the typed number once SMS returns, which
  could reach a stranger.
- **Engineer's recommendation:** (a) for the pilot; (b) is the first worth
  adding. Not (d).
- **Founder's approval required: yes.**
- **Decided by the founder (25 November 2026):** (b). A guest may cancel
  their own order from the tracking link, but only before the shop answers;
  the held stock is released at once; after the shop answers there is no
  cancel button; every message in English and Amharic. (c) and (d) were not
  chosen. Built in D-109, sections 3 and 4.

### F-29 Guests who share one mobile address (D-108, P-108-4 and P-108-5)

- **Today:** at most 3 open guest orders and 30 guest checkouts an hour per
  network address, the existing limits as the founder asked. How many
  customers share one address on Ethio telecom and Safaricom is UNKNOWN.
- **Risk:** while Telegram is blocked, everyone orders as a guest, and one
  shared address could refuse honest guests for days (an open order counts
  until its problem window ends).
- **Nothing counts these refusals yet:** the request log shows only that
  `/api/v1/checkout/guest` answered 409, not which limit refused it; a
  count per refusal would be a small addition.
- **Engineer's recommendation:** raise P-108-4 at once if Telegram is
  blocked, and add that count before the launch. Operations can change both
  values in the settings screen.
- **Founder's approval required: yes**, for the values.

### F-30 The words of the notice before ordering (C-27; D-110, P-110-1 and P-110-2)

- **Today:** a plain draft by the engineering session, in English and
  Amharic, in `apps/api/markx/orders/notice.py`, marked PROVISIONAL.
- **Needed from the founder:** the final words (and a check that they say
  nothing a lawyer would not allow); the native editor's check of the
  Amharic; whether MarkX has a support contact a guest can use after the
  handover (UNKNOWN today: none is in the code, so the draft offers none);
  and whether each order should record which version of the notice the
  buyer saw (P-110-2, a small migration).
- **Also from the review (D-110 section 5):** R17-1, the production upload
  limit for logos and gate photos, was fixed by D-111 on the founder's
  instruction.
- **Founder's approval required: yes.**

### F-31 The bucket for pictures on Google (D-111, P-111-2)

- **Today:** MarkX keeps public product pictures apart from private
  documents (blueprint F.6; the settings refuse one bucket for both). The
  server has one files bucket. The launch script expects a third bucket,
  `markx-pictures-284929371615`, public, and stops before changing anything
  until it answers, printing the three commands that make it.
- **Recommendation:** make it as printed (europe-west3, uniform access, the
  server's account as object admin, everyone as object viewer). If the
  project forbids public buckets (UNKNOWN), pictures need to be served
  another way (through MarkX itself at a second sslip.io name; not built).
- **Founder's approval required: yes** (a resource and a small cost).

### F-32 Where a restore from Google runs (D-111, with F-19)

- **Today:** a restore and the monthly drill read the Google backup bucket
  with the token of the machine they run on. A recovery machine on Google
  Cloud with read access works; one outside Google cannot, because MarkX
  uses no key anywhere. The recovery key itself is in
  `/root/markx-recovery/` on the server after the launch, and must leave it.
- **Recommendation:** decide F-19 (who holds the recovery key) first; then
  either a small recovery machine on Google, made only for drills, or a
  read-only key for one off-Google machine (a key the founder approves).
- **Answered on 24 December 2026 (D-152):** in the founder's own Cloud Shell, which costs nothing
  by itself, with the founder's right to read and no key.
- **Founder's approval required: yes.**

### F-33 Cookies on a shared domain (D-111)

- **Today:** at 35-234-81-91.sslip.io, any other sslip.io site can set
  cookies for `sslip.io` that browsers send to MarkX (sslip.io is not on the
  Public Suffix List). MarkX's cookies do not use the `__Host-` prefix,
  which browsers refuse to accept from another site; a planted session
  cookie (session fixation) is possible in principle.
- **Recommendation:** a real domain, which ends this and the certificate
  limit (F-17); or, before real customers on sslip.io, `__Host-` names for
  the session and CSRF cookies (an engineering change of the API and the
  web app together).
- **Founder's approval required: yes** (the domain), or an instruction to
  make the change.

### F-34 Whether founding sellers pay MarkX's fee in their first six months (D-116, P-116-8)

- **Today:** every shop pays MarkX's fee, 3% of each completed sale capped
  per order, from migration 0028 on, founding sellers included. Blueprint
  K.2 says founding sellers pay only the payment provider's cost for six
  months; the founder's decision ("3% of every completed sale") names no
  exemption, so none is applied (PROVISIONAL P-116-8).
- **Recommendation:** no exemption, unless founding sellers were promised
  one. If they were, a 0% rule for each founding shop, ending six months
  after it joined, applies it: the rules table already holds a rule for one
  shop with an end date, though the staff tool makes only the
  marketplace-wide rule today (P-116-2).
- **Founder's approval required: yes**, before the first bill is sent.
- **Decided by the founder (8 December 2026):** 3 months free, then 3%.
  Every shop approved during MarkX's founding period pays no fee on sales
  completed in its first 3 months after approval, then the normal 3%. The
  founding period ends on 31 March 2027 (PROVISIONAL P-117-1), a date staff
  change in Settings; the 3 free months are a setting too. Shops already
  approved, Samson Mobile among them, count from their approval date; past
  orders and bills never change. Built in D-117, which sets five
  PROVISIONAL values, P-117-1 to P-117-5.

### F-35 Asking before a Telegram sign-in makes a new account (D-119)

- **Today:** MarkX cannot tell that an email account and a Telegram
  account it has never seen together belong to one person. Signed out, a
  person with an email account who continues with Telegram before
  connecting it gets a second, new account; so does a person who uses
  MarkX with Telegram and then uses "Create an account". Every path
  through the account page keeps one account (tested), and the pages say
  what to do where each case can start (D-119, section 4). A second
  account made this way keeps the Telegram account and its number, or the
  email address, for ever (D-093, D-101): neither can then be added to the
  first account, and no staff tool moves them.
- **Recommendation:** a website Telegram sign-in that would make a new
  account asks first ("No MarkX account uses this Telegram account yet:
  make a new account, or sign in with your email address and connect
  Telegram there"); and a staff tool, logged and under the
  not-your-own-shop rule, that frees an email address or a Telegram
  account from an account that has never ordered or sold, so the person
  can add it to their first account. The first changes D-101's sign-in for
  new Telegram users by one step.
- **Founder's approval required: yes**, before many people have both
  kinds of account.
- **Decided by the founder (10 December 2026):** when someone continues
  with Telegram, on the website, through the bot or in the Mini App, and no
  MarkX account is connected to that Telegram account, MarkX asks first:
  "Create a new account" or "Sign in with email and connect Telegram".
  Nothing is created until they choose; the email way connects Telegram
  under every existing rule. Built in D-120. The staff tool of the
  recommendation was not part of the decision and is not built.

### F-36 Adding a shop's team member by phone number (D-119, section 11)

- **Today:** a shop's owner adds a manager by typing their phone number
  (`/seller/{id}/members`); MarkX adds the account that has that number,
  or makes one with it. If the number was recycled and its old account
  keeps the old owner's Telegram account (rule 2a of D-101), the old owner
  joins the shop's team, not the person the owner meant. Found while
  searching for other ways a number could reach the wrong person (D-119,
  section 11); it is a shop owner's action, not staff help, and older than
  D-119, so it is not changed here.
- **Options:** (a) the person to be added accepts while signed in (a link or
  a code from the owner), and the number is never the proof; (b) keep the
  number, and show the owner the account's name before it is added; (c) as
  today.
- **Engineer's recommendation:** (a), before a shop has a team in
  production.
- **Founder's approval required: yes** (shop teams, account ownership).
- **Decided by the founder (11 December 2026):** signing in with Telegram
  never connects to an existing account just because the phone number
  matches, even for an account that never had Telegram. The only ways to
  connect Telegram to an existing account are signing in to that account
  first (with email and password) and then connecting Telegram, or an
  invitation link made for that person; everything else asks first, as F-35
  decided. Built in D-121, which sets twelve PROVISIONAL values, P-121-1 to
  P-121-12. The decision is about Telegram sign-in: the case in "Today"
  above, where the typed number already has an account and that account
  joins the team at once, was raised again as F-37, which the founder decided
  on 22 December 2026: nobody is added by a number any more (D-127).

### F-38 Should an account with an email address wait for the confirmation link, once MarkX has its own domain and mail? (D-122)

- **Decided for now (the founder, 22 December 2026): option (b).** An address
  that is not confirmed yet can be corrected on the account page. Built as
  D-128. What is left of this question waits for the domain.
- **Today:** "Create an account" with an email address signs the person in
  at once, before they have opened any email (D-119). So (1) the page must
  say when an address already has an account (P-119-9), which tells anyone
  who asks that this person uses MarkX; and (2) someone can make an account
  with another person's address: the owner of the address then cannot use it
  for their own, and may be sent confirmations they did not ask for (at most 15
  a day for one inbox). A mistyped address can be corrected since D-128. Nobody
  gets into anybody's account by any of these.
- **The option that is left:** (a) making an account first sends a link, says
  the same whether or not the address has an account, and the account is made
  when the link is opened.
- **Engineer's recommendation:** (a), after MarkX has its own domain and mail,
  not before: while emails come from a personal mailbox some may land in the
  spam folder and at most 399 go out in 24 hours, and with (a) those people
  could not make an account.
- **What it blocks:** nothing now.
- **Founder's approval required: yes** (how people make an account).

### F-39 May the API's check on GitHub run longer than 30 minutes? (D-124)

- **Why it was asked:** GitHub stopped the job "API (lint, types, migrations,
  tests)" after 30 minutes (`timeout-minutes` in `.github/workflows/ci.yml`),
  and a stopped check counts as failed. Before the founder's request of
  11 December 2026 the job took 19 to 21 minutes; with the tests of parts 1 to
  3 it took between 25 and more than 30, because GitHub's machines differ in
  speed. On `main` after part 3 it was stopped twice, with 92 and 87 per cent
  of the tests done and none failed; the same files had passed every check on
  the pull request. Making the tests faster was tried first: nearly all of the
  time goes into building shops, listings and orders through the API before
  each test, and one lasting connection for that saves about 5 per cent.
- **Decided by the founder on 22 December 2026:** every test stays. The API's
  tests are divided into parts that run at the same time (D-125, a second
  session's work). Only if that is not on `main` yet when part 4 is ready, part
  4 raises the limit of this one check from 30 to 60 minutes.
- **What was done:** the four parts were on `main` (`17cfd43`, pull request
  #33) before part 4 was. No limit was raised.

## Open questions carried over from session 1

1. **The blueprint's file name.** It is committed as
   `MARKX_MASTER_BLUEPRINT.md`, as instructed. Its own first lines still say
   its file name is "All In One MarkX master Blue Print.md". The content was
   not edited, to keep it byte-identical to the upload. On 18 November 2026
   the founder confirmed that "All In One MarkX master Blue Print.md" is the
   blueprint's correct name; the repository's copy keeps its file name until
   the founder asks for anything else.
2. **Blueprint section O, questions 1 to 6** are still open: where production
   personal data may live, AWS credits and region, acceptance of the Proposed
   decisions, and the founder's time. F-01 above is the same question as O.1
   and is the one that now has a deadline.
3. **A licence for the code**, if any. None is granted today.
