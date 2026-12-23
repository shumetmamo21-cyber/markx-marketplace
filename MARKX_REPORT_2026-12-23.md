# MarkX: report on the three-part task of 22 December 2026

Written on 23 December 2026. Repository `shumetmamo21-cyber/markx-marketplace`.
Started from `main` at `ef363b2`, as you said.

**In one minute**

- All three parts are built, reviewed, checked and merged, in order: D-126, D-127, D-128.
- `main` is now at `8ab42c2`, and all of its checks pass.
- Nobody can join a team by a typed phone number any more.
- Nothing was deployed. No money, no new account, nothing deleted, no server touched.
- **13 PROVISIONAL values wait for your yes or no before going live** (10 in Part 2, 3 in Part 3). They are listed below.

| Part | Pull request | Merged as | Checks before the merge | Checks of `main` after it |
| --- | --- | --- | --- | --- |
| 1. Checks that tell the truth (D-126) | [#36](https://github.com/shumetmamo21-cyber/markx-marketplace/pull/36) | `c8b13e7` | 13 of 13 passed: [CI](https://github.com/shumetmamo21-cyber/markx-marketplace/actions/runs/51231309613), [journeys](https://github.com/shumetmamo21-cyber/markx-marketplace/actions/runs/51231309685) | all passed: [CI](https://github.com/shumetmamo21-cyber/markx-marketplace/actions/runs/51233925228), [journeys](https://github.com/shumetmamo21-cyber/markx-marketplace/actions/runs/51233925164) |
| 2. Nobody joins a team by a typed number (D-127) | [#37](https://github.com/shumetmamo21-cyber/markx-marketplace/pull/37) | `d469f7e` | 13 of 13 passed: [CI](https://github.com/shumetmamo21-cyber/markx-marketplace/actions/runs/51254680148), [journeys](https://github.com/shumetmamo21-cyber/markx-marketplace/actions/runs/51254680048) | all 13 passed: [CI](https://github.com/shumetmamo21-cyber/markx-marketplace/actions/runs/51257357957), [journeys](https://github.com/shumetmamo21-cyber/markx-marketplace/actions/runs/51257357964) |
| 3. Small repairs (D-128) | [#38](https://github.com/shumetmamo21-cyber/markx-marketplace/pull/38) | `8ab42c2` | 13 of 13 passed: [CI](https://github.com/shumetmamo21-cyber/markx-marketplace/actions/runs/51266386528), [journeys](https://github.com/shumetmamo21-cyber/markx-marketplace/actions/runs/51266386571) | all 13 passed: [CI](https://github.com/shumetmamo21-cyber/markx-marketplace/actions/runs/51269248396), [journeys](https://github.com/shumetmamo21-cyber/markx-marketplace/actions/runs/51269248465) |

Each was merged with a normal merge, pinned to the commit that was checked. The branches are kept.

Three API tests need an administrator's rights. GitHub skips them, as it did before this task; here they ran and passed.

While GitHub checked Part 2, I already prepared Part 3 on my machine. It went to GitHub only after `main`'s checks had passed, and its branch starts from that `main`.

---

## Part 1: checks that tell the truth (D-126)

Only tests changed. No page, no rule of MarkX, no table.

**What changed**

1. **Two simultaneous orders.** The test did not know one true refusal. Now it does, and it also checks that the refusal fits what really happened.
2. **The forged dump.** The test failed when a pipe broke on a busy machine. The planted program now cannot break it, and the test also proves whether that program ran.
3. **The weekly message.** Two numbers made by chance could contain `0911`. They are compared exactly now, and the search for phone numbers is wider than before.
4. **The journey admin-queues** always makes a key that is long enough.
5. **The older accessibility checks** wait until the page has its title.
6. **14 older journeys** measured a page's width in a way that always says "it fits" on a phone. They measure rightly now. **No page was too wide,** so no page had to be repaired.

**How often each repaired test ran and passed**

| Test | Ran | Passed | The old one |
| --- | --- | --- | --- |
| Two simultaneous orders | 548 | 548 | failed 20 of 20 times when the unlucky order of events was made on purpose |
| The same, three orders of events made on purpose (new) | 300 | 300 | |
| Weekly message | 200 | 200 | |
| Weekly message, with `0911` in the numbers | 200 | 200 | failed 20 of 20 |
| Weekly message, with a real number planted: it must be found | 100 | 100 | |
| Forged dump, on a busy machine | 320 | 320 | failed 9 of 80 |
| Title missing for a third of a second | 100 | 100 | failed 100 of 100 |
| Key of admin-queues | all 1,000,000 numbers | all | too short for 10,000 of them |
| The 14 journeys | 94 | 91 | the other 3 stopped for something else, see below |

The 3 runs that stopped were all `shop-screens`: twice it did not wait for a photo that loads late, and once it met MarkX's own limit of 10 reports an hour. Neither has to do with this repair, so I left both alone.

**PROVISIONAL values:** none.

**Existing tests that were changed.** You approved all of them by name. None was removed.

| Test | Why |
| --- | --- |
| `test_two_simultaneous_orders_cannot_pass_the_open_order_limit_together` | point 1 |
| `test_a_forged_dump_cannot_run_a_program_on_the_recovery_machine` and its helper | point 2 |
| `test_the_weekly_message_goes_once_to_every_trading_store` | point 3 |
| `e2e/admin-queues.mjs` | points 4 and 6 |
| `e2e/a11y.mjs` | point 5 |
| `digital-download`, `email-account`, `email-links`, `guest-checkout`, `invitation-link`, `own-listing`, `seller-dashboard`, `setup-and-account`, `shop-screens`, `side-menu`, `telegram-choice`, `telegram-connection`, `telegram-sign-in` | point 6, one line each |

**New tests.** 6 for the API and 8 for the website. Three small ones also pass on the old code: they only keep the checks from getting weaker. All the others fail there.

**The review** found nothing that checks less than before. It found two more ways to fail by chance (a title that goes just between the wait and the look, and a week that turns while the test runs). Both are repaired.

**Smaller wishes, not done:** say which single refusal is right for each order of events; wait less than 10 seconds for a title; two small additions to the test that reads the journeys.

---

## Part 2: nobody joins a team by a typed phone number (D-127, F-37 option a)

**What happens now**

1. A shop's owner or manager makes a link for one role. For MarkX's staff a super administrator does. No number is typed, and no account is made from one.
2. The person opens it, signs in or makes an account, sees who invites them and for which role, and accepts or declines.
3. The one who made the link sees who accepted, and confirms with one tap. Before that the person can see and do nothing.
4. A link works for one person, ends after 72 hours, and can be cancelled.
5. Everyone who is a member or staff today stays. The first staff account is still made by hand on the server. The links of D-121 stay only for accounts that were already made from a number. Nothing was deleted.
6. A new member of staff chooses their own password and authenticator now. Nobody else sees them, not even the administrator.
7. The Team page offers only what would not be refused, and says why otherwise.

**Proof**

- No way in without both steps: one independent review looked for one and found none.
- All 3,179 API tests and all 722 website tests pass. A new journey walks through both teams in a real browser, in English and Amharic, also when answers are lost on the way.
- When two people act at the same moment (the last place, one link, confirm and cancel), exactly one wins: 9 tests, 50 runs. Without the lock on the shop 15 of the 50 fail, and without the lock on the invitation 15 others, so the tests do look.
- The Staff page weighed 216 KB before this change, over the limit of 210. It weighs 196 now.
- Pictures of all 14 pages, on a phone and on a computer, in both languages: [the gallery](https://github.com/shumetmamo21-cyber/markx-marketplace/blob/main/docs/design/screenshots/teams.md).

**PROVISIONAL values: please confirm or change each before going live**

| Id | Value now |
| --- | --- |
| P-127-1 | The link alone is not enough: the person can do nothing until its maker confirms |
| P-127-2 | The link, the acceptance and the confirmation all end 72 hours after the link was made |
| P-127-3 | Only the maker confirms. Anyone who may invite to that team may cancel |
| P-127-4 | One person may look at or answer links 60 times an hour |
| P-127-5 | Whoever took somebody off a shop's team can put them back with one tap for 10 minutes |
| P-127-6 | An open link holds a place in the shop's team |
| P-127-7 | An invitation is deleted 30 days after it ended. Who invited whom stays in the audit log |
| P-127-8 | Only the maker sees who accepted: the name, and the phone number (for staff its last 4 digits), or an email address if it is confirmed. The person is told so before accepting. Both sides must have a name |
| P-127-9 | An invitation to the staff needs a fresh Telegram sign-in: at most 30 minutes before setting up the authenticator, 60 before accepting |
| P-127-10 | When somebody leaves a team or stops managing it, their open links end at once |

**Existing tests that were changed.** You allowed this for tests that add a person by number. For every old rule that went, a test of the new rule stands in its place. None was removed without that.

| Where | Why |
| --- | --- |
| `tests/factories.py`, and `e2e/phone.mjs` for the journeys | New helpers for the only way into a team |
| `test_seller_team.py` | Adding a manager by number is now letting one in by a link, with the same checks and more |
| `test_d121_number_never_connects_telegram.py` | The accounts its links are for are made directly in the database, because no page makes them any more |
| `test_seller_isolation.py` | Another shop now also attacks the four new routes |
| `test_admin_tools.py`, `test_staff_conflict.py`, `test_checkout.py`, `test_offers.py`, `test_seller_documents.py`, `test_d119_email_sign_in.py`, `test_d119_review_fixes.py`, `test_telegram_linking.py`, `test_telegram_recycled_number.py` | The person they need in a team joins by a link. Their own checks are as they were |
| `test_phone_digits.py`, `test_phone_digit_limits.py` | No number is typed there any more. They check the account made by hand instead |
| `account-and-seller-pages.test.ts`, `invitation-link.test.ts`, `notifications.test.ts` | The new words and messages |
| Journeys `invitation-link`, `admin-queues`, `account-and-seller-centre`, `lost-and-changed`, `seller-dashboard`; `page-weight` and `every-page-a11y` | They let people in by a link. The last two look at one page more |

**The first run on GitHub** stopped twice: one journey still typed a phone number, and the scan for secrets gave a false alarm. The journey now uses a link.

**One thing you should know about the scan for secrets.** It stopped at a made-up value in one of my own new tests. It was not a secret. The scan reads the whole history, and history is not rewritten without your approval, so I wrote one exception for it: this value, in this file, in this one commit. I tried it with the scan's own program: everything else is still found.

**How a number held by an unused account could be freed.** Shops and administrators could make accounts from a typed number until now, and some of them were never used. How many there are on the live server is UNKNOWN: I looked at no server. There are two ways:

1. The person takes the account themselves. Whoever added them makes the older link of D-121, and the person opens it in Telegram. Nothing is deleted.
2. By hand on the server, for one number at a time, with your written approval. The unused account then has to go. There is no button for it, on purpose.

**What the review found, and what was repaired:** it is listed in `docs/DECISIONS.md`, D-127, section 9. The most important: the maker was asked "Is this the person you invited?" about somebody who was only a typed name, and is told so now; every manager of a shop saw who had accepted, now only the maker does; a sign-in from months ago was enough to choose a staff password, now it must be fresh. The check of these repairs left four small things about words and screen readers. They are repaired too, each with a check of its own; I did not start another review.

**Smaller wishes, not done:** a question before "Cancel this invitation"; "Put back" again after the Team page is loaded again; a message to the maker when somebody declines; plainer words for two rare cases; the name of an authenticator app for people who have none.

---

## Part 3: small repairs (D-128)

**What changed**

| You asked | What happens now |
| --- | --- |
| 1. An email address that is not confirmed yet can be corrected | On the account page: "Is this address wrong? Correct it". It needs the password. A link goes to the new address and the old links end. The new address waits until its link is opened; until then the person signs in with the old one. MarkX says the same words whether or not somebody else has the address |
| 2. A message or a suggested product sent again arrives once | Each carries a key now, as an order does. So does a photo of a problem, which is sent from the same place |
| 3. A problem that MarkX has decided | The shop's page is read again and shows the decision, and says that what was sent was not added. The buyer's page does the same |
| 4. "Send my application" | The button is off while something is missing, and says under it what |
| 5. A guest who loads the page again | The link is there again for 30 minutes, in the same tab only, with a button "Remove it from this page". It is also gone when somebody signs out in that tab, or when the order is cancelled. What the tab keeps opens nothing by itself, and holds no name, number, address or link. One limit: if the guest opened the order's own page, it stays in the browser's history, as before. The page says so |
| 6. "Categories" | Every word of the bar stays on one line, also 320 pixels wide in wide letters. The seller centre's bar too |
| 7. The worker's health check | It loads nothing of the application. Before: 1.3 to 2.5 seconds of a processor each time. Now: 0.02 to 0.03. In a container with half a busy processor: over 6 seconds before, 0.1 at most now. A stuck worker is still found after 5 minutes |

Point 1 appears on your live site only when the server sends email (the four settings of D-122). Until then nobody could confirm an address there.

**Proof**

- All 3,249 API tests and all 740 website tests pass. New: 41 API tests (70 runs), 18 website tests, two journeys.
- Two new journeys in a real browser, in English and Amharic, with answers that are really lost on the way and a mail server the journey plays itself.
- Every new test fails on the code before; I tried it there.
- I repeated the new API tests 1,500 times. One failed by chance at first (my own mistake in the test), and does not any more.
- I took 43 rules out one after another. The tests noticed 41. The other two guard the same thing and stand in for each other.
- Checkout: first I took away 2 KB of words that nobody sees there, then I added the link. It weighs 207.4 KB of 210, 0.7 less than before.
- Pictures of all 8 pages, on a phone and on a computer, in both languages (the bar at the bottom only on a phone; a computer has none): [the gallery](https://github.com/shumetmamo21-cyber/markx-marketplace/blob/main/docs/design/screenshots/repairs.md).

**PROVISIONAL values: please confirm or change each before going live**

| Id | Value now |
| --- | --- |
| P-128-1 | A corrected email address becomes the account's only when its link is opened. Until then the old one signs in |
| P-128-2 | A corrected address that nobody confirms is dropped after 7 days |
| P-128-3 | For 30 minutes a guest's own tab gets the link to the order again |

**Existing tests that were changed:** none.

**What the review found, and what was repaired**

1. Correcting an address looked at the password without counting first. One person with one account could have made MarkX slow for everybody. Now it is counted first, 10 an hour, together with changing the password.
2. The email about a corrected address told people to sign in with an address that does not work yet. It says now which one works until then.
3. "The link is removed from this phone" promised too much. The words are true now.
4. Smaller things about a double tap, a cancelled order and signing out on a shared phone.

The one check of these repairs found all of them right, and nothing that got worse.

**Found on the way.** The search box showed suggestions for the words before under the next ones, for a moment. On a slow day that also stopped the older journey "Browsing" on GitHub, on this pull request's first run. I repaired the search box and did not touch that journey.

**Smaller wishes, not done:** what somebody typed to a problem that was decided meanwhile cannot be copied any more; a button that is off is faint; the journey "Browsing" can still stop by bad luck in one very short moment.

---

## What needs you

1. **The 13 PROVISIONAL values** above, before going live. Tell me which you accept and which you want to change.
2. **Someone who speaks Amharic as a first language** should read the new pages once. The two galleries show them.
3. **The next launch on your server is yours to order.** Nothing of this is on the live site yet. When you launch, the database changes run by themselves. This task adds two (`0036` and `0037`); they change and delete no existing row.
4. **The rest of F-38** (an account is made only after the link in the email is opened) waits for your domain, as you decided. Nothing to do now.
5. **Numbers held by unused accounts:** nothing to do now. If somebody complains that their number is taken, give me your written approval for that one number.

## What is UNKNOWN

- How many accounts made from a typed number were never used on the live server.
- Whether the live server sends email now. Correcting an address needs it.
- How fast the live server's processor is. I measured the health check here, not there.
- Safari, Firefox and real phones: I tried Chromium only.
- Whether the Amharic reads naturally to a native speaker.
- Why the browser journey "Browsing" failed once on 22 December, before this task, and once at another step on my machine during Part 1. That step passed 60 times after it.
