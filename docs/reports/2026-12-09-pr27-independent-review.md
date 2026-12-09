# Outside review of pull request #27 (email and password for everyone, D-119)

**Date:** 9 December 2026. **Reviewed:** pull request #27, branch
`claude/loving-euler-8vhbkr-part2`, its latest commit
`ece22dc7877aaa8e8a26348ce02b268b3cb17a8b`, against `main` at `f28a9c8`,
with the complete history. **Read-only:** nothing in the pull request was
changed, commented on or pushed to. **Not merged.** **Part 2 (F-35) was not
started**, as the request says when Part 1 does not merge. No money, no
account, no deployment; no MarkX server was reached.

**Ratings:** DEFECT = must be fixed before merging. NOTE = can wait.
Where something could not be checked, it says UNKNOWN.

## Verdict

**Do not merge yet: 2 DEFECTS.**

1. **D1 — strangers can lock a real person out of email sign-in.** Twenty
   wrong guesses an hour, from four addresses, shut the real owner out for
   the rest of that hour, even with the right password. They also stop the
   owner from using a recovery code that staff gave them. This is the M3
   mistake again (check 3).
2. **D2 — the staff recovery tool can hand someone else's account to a
   person who was given a recycled phone number.** The tool tells staff to
   check "the phone number on the account". It also offers a code even
   when the account can recover itself through its own Telegram. Rule 2a
   of D-101 says a recycled number must never reach another person's
   account (checks 4 and 5).

Everything else asked about passed, with the NOTES below. Every GitHub check on `ece22dc` passed
(CI #220 and Browser journeys #96). The full local suite also passed with
nothing skipped (numbers below). Each NOTE can wait.

**The staff-recovery risk: HIGH** (section "Check 5").

## The two DEFECTS

### D1 Strangers can lock a real person out of email sign-in (check 3, the lesson of M3)

- **What happens.** Wrong passwords are counted in two places
  (`apps/api/markx/accounts/passwords.py:238`, `_failure_buckets`). The
  first count is per email address per network address: 5 wrong passwords,
  then that address waits 15 minutes (P-119-2, P-119-3). This one is safe,
  because a stranger only pauses their own address. The second count is
  per email address from everywhere: 20 wrong passwords in one clock hour
  (P-119-4, `passwords.py:249`). `_refuse_while_paused`
  (`passwords.py:256`) checks both counts **before** the password is
  checked. So once strangers reach 20, **the owner is refused even with
  the right password**, from every address, until the hour ends. The
  setting's own description says so
  (`apps/api/markx/core/settings_store.py:599`: "signing in with that email
  address waits until the hour ends").
- **The same lock blocks the way back in.** Entering a recovery code that
  staff gave the owner (`recover_with_code`, `passwords.py:710`) and
  changing a password with the current one (`passwords.py:545`) check the
  same count. They are refused too.
- **The cost to a stranger.** The stranger only needs the person's email
  address and 20 requests an hour, spread over 4 network addresses (5
  each). This can be repeated every hour. For a person without Telegram,
  nothing else lets them in. "Continue with Telegram", which the refusal
  suggests, works only where Telegram is connected.
- **Evidence.**
  - The PR's own test
    `test_wrong_passwords_for_one_account_from_everywhere_are_limited`
    (`apps/api/tests/api/test_d119_email_sign_in.py:280`) asserts it. After
    three wrong guesses from three addresses, the right password from a
    fourth address gets 429.
  - My demonstration with the **default** settings
    (`test_outsider_locks_the_owner_out_with_default_settings`, in the
    appendix):
    strangers made 5 wrong guesses from each of four networks. The owner's
    right password was then refused (429 `password_sign_in_paused`), from
    their own network and from a sixth.
  - `test_outsider_lock_also_blocks_the_staff_recovery_code`: the genuine
    code staff had just made was refused for the same reason.
- **Why this is the M3 mistake.** D-101 section 5 fixed exactly this for
  staff. Failures there lock only the address they came from, and the count
  across all addresses raises an **alert**, not a lock. Here, that count is
  a lock.
- **What a fix could look like** (not done here; the request was to fix
  nothing). Keep the per-address pause. Turn the account-wide count into an
  alert to the founder, as M3 does for staff, or into extra slowness that
  never refuses the right password. Never let it block a staff-issued
  recovery code.

### D2 The staff recovery tool can hand someone else's account to the holder of a recycled number (checks 4 and 5, rule 2a of D-101)

- **What happens.**
  - The tool's instruction to staff (`admin.accountsCheck`,
    `apps/web/messages/en.json:1451`, and the same in Amharic) says: "ask
    for things only the owner knows, such as their recent orders or the
    phone number on the account".
  - The tool shows the number masked, as `+2519••••7788`
    (`passwords.py:617`). It does not show the orders.
  - A person who was given a recycled number knows that number in full.
    Rule 2a of D-101 exists precisely because a phone number does not prove
    who owns an account.
  - The tool also offers "Make a recovery code" when the account's Telegram
    is connected (`apps/web/src/components/admin/AccountRecovery.tsx:87`;
    the API, `issue_recovery_code`, `passwords.py:632`, does not check it).
    It says so itself ("Connected: they can recover with Telegram
    themselves, without a code"). That is exactly the case in which the
    real owner never needs a code.
- **Evidence.** My demonstration,
  `test_a_recycled_number_holder_passes_the_staff_tools_suggested_check`:
  1. Person A signs in with Telegram with number P and adds an email
     address and a password.
  2. P is given to a stranger, whose own Telegram is refused, as rule 2a
     requires (`phone_on_other_telegram`).
  3. Support staff look up A's email address. The last four digits shown
     match the stranger's number. The tool makes a code.
  4. The stranger enters A's address, the code and a new password. They
     are signed in to A's account, with A's number and address, and A is
     signed out.
- **For an account made with email only, staff have nothing to check
  against.** The address was never confirmed, there is no phone number,
  and the name is whatever was typed. A brand-new account has no orders.
- **Why DEFECT.** The request says recovery "can never reach another
  person's account, including with a recycled phone number". Through
  Telegram, it cannot (checked). Through staff, the tool itself points
  staff at the one fact a recycled-number holder has.
- **What a fix could look like** (not done here).
  - Remove the phone number from the staff instruction, and say that it
    proves nothing.
  - Refuse a code when the account has a Telegram account bound to it
    (connected or not), since that person recovers themselves.
  - Write down, in a runbook, what proof is accepted for an email-only
    account, for example the number and contents of a recent order, with
    the tool showing staff what to compare them against.

## Check by check

| # | Check | Result |
| --- | --- | --- |
| 1 | Registration: one account per email, compared without capitals or surrounding spaces; nothing lets a second account take an address in use | **Pass.** The address is trimmed and lower-cased (`parse_email`); the database refuses upper case and duplicates (`ck_users_email_lower_case_format`, `uq_users_email`, migration `0031`); only two places set an address (`register`, `add_email`), both lock the address and refuse one in use; registering while signed in is refused. See NOTE N3 for addresses that are not confirmed |
| 2 | Passwords stored like staff passwords, never logged or shown, minimum length; unknown email and wrong password: same answer, about the same time | **Pass.** The same Argon2id hasher as staff (`core/security.py`, `hash_password`); minimum 10 (P-119-1); no log line in `passwords.py`; audit entries mask the address and never hold a password; validation errors never echo values (`core/http.py:181`); the web forms post the password in the body only. Same answer: 401 `email_password_invalid`, the same body, one Argon2id check against a stand-in hash (`passwords.py:442-450`). **Timing measured** on this machine, 40 tries of each, one after the other: median 98.0 ms for a wrong password, 98.8 ms for an unknown address, a difference of 0.8 ms (0.9%) |
| 3 | Limits per account, per address, per network; an outsider cannot lock a real person out | **DEFECT D1.** The limits per address (60 an hour, P-119-5) and per network (300, P-119-6) are there and tested; the per-account limit locks the owner out |
| 4 | Telegram recovery only by the person's own connected Telegram; codes single-use and expiring; never another person's account, recycled numbers included | **Telegram: pass.** A password without the old one only within 30 minutes of a sign-in by Telegram or the Mini App (`needs_current_password`), and those sessions belong only to the account bound to that Telegram account; a recycled number is refused (`phone_on_other_telegram`, unchanged). **Codes: pass** (one open per account, used once, 30 minutes, five tries, a new one ends the old). **Staff path: DEFECT D2** |
| 5 | Staff recovery: proof asked, logged, not-your-own-shop, could a stranger talk staff into it | Logged: yes (`account.recovery_lookup`, `account.recovery_code_issued`, `account.password_recovered`; never the code). Not-your-own-shop: yes (`refuse_conflict` with the account's shops and its own account; never a staff account). Proof: only the on-screen sentence; nothing for email-only accounts. Could a stranger talk staff into it: **yes. Risk HIGH** (below; DEFECT D2) |
| 6 | Connecting accounts never attaches another person's address or Telegram, never makes a second account by accident | **Pass** for adding an address (`email_in_use`, `email_already_added`) and for connecting Telegram (a Telegram account bound elsewhere is refused, D-093/D-101); an email account signing in with its connected Telegram stays one account and takes the confirmed number only if nobody has it. A signed-out person who takes the other way can still make a second account: NOTE N1 (that is F-35) |
| 7 | Staff powers: never through email sign-in; staff still need Telegram, password and code | **Pass.** Email and recovery sessions are customer sessions; `staff_step_up` refuses them (`service.py:779`, `staff_telegram_required`); staff routes need a staff session; no code for a staff account. NOTE N7 |
| 8 | Sessions: a new one at each sign-in, the request-forgery checks, other sessions ended on a password change | **Pass.** Sign-in ends the previous session and starts a new one; a recovery ends every session; a password change ends every other session and any open code; a Telegram link started by an ended session cannot complete (`telegram_link._complete` rechecks it). Request forgery: demonstrated on the new routes (no app header: 403 `csrf_header_missing`; another site's origin: `csrf_origin_mismatch`; a cookie session without its token: `csrf_token_invalid`) |
| 9 | A real server allows email sign-in, every other safety check unchanged | **Pass.** No switch for email; `markx/core/config.py` is not changed by the pull request; the PR's test starts the founder's launch configuration and the unsafe settings still refuse to start; the production rehearsal passed in CI #220 (169 passed, 0 failed) |
| 10 | New tests fail on the old code for the right reason; no test or check weakened, removed or changed; full suite locally with nothing skipped; every GitHub check passed | **Pass, with NOTE N9.** On the old code (`f28a9c8`) the new API test file cannot load (the recovery-code table does not exist); with only that one import removed, **36 of 36 fail**, each because the feature is missing (the new routes answer 404, `/me` has no email fields, the settings do not exist, the database still requires a phone number). The new web test file cannot load either; with its helper copied in, 16 of 19 fail (the 3 that pass test the helper itself); the changed menu test fails 3 times and the notifications test once. **Locally, on `ece22dc`: 2,509 passed, 0 skipped, 0 failed.** **GitHub, on `ece22dc`: all 8 checks passed** (CI #220, Browser journeys #96). Details below |

## Check 5: the staff-recovery risk, rated HIGH

**What proof staff ask for.** Only what the tool's instruction says. Staff
are told to ask for the person's recent orders or the phone number on the
account. The tool shows neither in a form that can be checked: the number
is masked to its last four digits, and the tool shows no orders. No
runbook describes the proof (`docs/runbooks/` has none).

**Logged, and the not-your-own-shop rule.** Yes to both. Every look-up,
every code and every recovery is in the audit log, with who made the code;
the code itself is never stored or logged. A member of staff is refused
for their own account and for anyone in a shop they belong to, and no code
is ever made for a staff account.

**Could a stranger talk staff into opening someone else's account?** Yes:

- **An email-only account.** MarkX knows nothing confirmed about its owner:
  the address was never confirmed, there is no phone number, and the name
  was typed by whoever made it. A caller who knows the address and the
  name has as good a claim as the owner.
- **An account with a phone number.** The suggested check is passed by
  whoever now holds that number, a recycled number included (D2,
  demonstrated).
- **The owner is not warned in time.** The notice "MarkX support made a
  recovery code" goes to the app. For an email-only account it reaches
  nobody but the person now inside the account. Where Telegram is
  connected it also goes out as MarkX's general message, but the code
  works at once.
- **One success can be permanent.** On an email-only account, the
  newcomer can connect their own Telegram. That Telegram is then bound to
  the account for good (D-101 rule 2a), and it can set a new password
  within 30 minutes of any Telegram sign-in. The owner cannot remove it,
  and no staff tool can (F-24). This was demonstrated:
  `test_after_a_code_takeover_the_taker_can_bind_their_own_telegram_for_good`.
- **A shop can be reached too.** The tool works for accounts that own
  shops. Only the shop's own staff members are refused.
- **Inside MarkX.** Any member of staff who handles cases (super
  administrator, operations, support) can make a code and use it
  themselves. Nothing limits how many, nothing needs a second person, and
  no alert goes out. Only the audit log records it.

**Rating: HIGH**, until the proof is defined and D2 is fixed. Suggestions
for later, not done here: a second member of staff approves a code for an
account that owns a shop; an alert on every code; a day's wait before a
recovered account can change its shop's payment details. **UNKNOWN:** how
many real accounts will be email-only, so how often staff will face this.

## NOTES (can wait)

- **N1. A second account is still possible when signed out (that is
  F-35).** A person with an email account who presses "Continue with
  Telegram" before connecting Telegram gets a second, new account. So does
  a Telegram user who uses "Create an account". The pages warn about both;
  D-119 section 4 and F-35 say so plainly. This is Part 2's subject.
- **N2. Registering tells whether an address has an account**
  (`email_in_use`, P-119-9). This is documented and PROVISIONAL. Only the
  limits slow anyone using it to find addresses: 20 new accounts and 60
  attempts an hour per network address, 300 per network. The bot check is
  off on the founder's server (D-111).
- **N3. Anyone can take an address that is not theirs.** MarkX cannot send
  email, so anyone may register, or add to their account, an address
  belonging to someone who is not on MarkX yet. The real owner then gets
  "already has an account". The staff tool also trusts that unconfirmed
  address. This follows from the founder's choice. When email confirmation
  arrives, a plan is needed for addresses that were never confirmed.
- **N4. An outsider can use up an open recovery code** with five wrong
  tries. Staff then make another. A nuisance, not a way in.
- **N5. Per-address pause and shared mobile addresses.** Many Ethiopian
  phones share one network address (CGNAT). A stranger on the same carrier
  address can trigger the 15-minute pause for the owner from there. This
  is the same trade-off D-101 accepted for staff. UNKNOWN how often it will
  happen.
- **N6. Email sign-in has no bot check.** Registering has one; email
  sign-in does not, and neither does Telegram sign-in. The bot check is
  switched off on the founder's server in any case (D-111). The limits per
  address and per network are the protection.
- **N7. The staff step refuses by a list of what is not allowed**
  (`_NOT_FOR_STAFF`: password, recovery code; `service.py:106`). A future
  sign-in method would be accepted by default. It is safe today: every
  sign-in in the code records its method (every call to `start_session`
  was checked).
- **N8. SMS, if it is ever switched back on.** An account that never had
  Telegram and gained an email address through an SMS session could be
  claimed by a Telegram sign-in with its (recycled) number. That sign-in
  could then set a password without the old one. This is D-101's existing
  SMS caveat; it cannot happen while SMS is off.
- **N9. Existing tests and checks were changed, none weakened or
  removed.** The request said "no test or check ... changed". Strictly,
  seven existing test files and one workflow changed, as D-119 section 10
  discloses. I read every line:
  - The two exact `/auth/methods` answers (`test_sign_in_abuse.py`,
    `test_telegram_sign_in.py`) gained `email` and `password_min_length`.
    They are still exact comparisons.
  - The staff menus (`menu.test.ts`, `e2e/admin-queues.mjs`) gained
    "Account recovery". They are still exact.
  - `notifications.test.ts` gained 4 templates.
  - `e2e/every-page-a11y.mjs` gained 3 pages.
  - `e2e/telegram-sign-in.mjs` uses the new button name the founder asked
    for, "Continue with Telegram", and adds three checks.
  - `.github/workflows/journeys.yml` adds one journey step.

  No assertion was removed or loosened, and no workflow step was removed
  or skipped.
- **N10. The older SMS-code sign-in has the same weakness as D1.** Five
  wrong codes lock that phone number for everyone for 15 minutes
  (`markx/accounts/service.py`, `verify_login_code`, `OtpLock`). It is
  switched off on the founder's server (SI-1) and was not changed by this
  pull request. D-119 section 5 describes its limits as "like the other
  sign-ins' (D-089, D-101)", and this lock is one of those. M3's fix was
  made for staff only. Worth fixing the same way as D1 before SMS is ever
  switched back on.

## What was run, and the results

Everything below ran on 9 December 2026. Nothing reached Telegram, Google,
an email service or any server.

**On GitHub, the pull request's latest commit `ece22dc`** (read from
GitHub's records, not re-run):

- **CI #220** (run 48359809618): passed, all 7 jobs.
  - API: lint, types, migrations, 2,506 tests passed and 3 skipped. The 3
    run only as root, which GitHub's runner is not; they ran here. The
    backup drills also passed.
  - Web app: lint, types, 35 test files passed, built.
  - Containers.
  - **Production stack rehearsal: 169 passed, 0 failed.**
  - Security: secret scan and dependency audits.
  - "What changed".
  - "CI result".
- **Browser journeys #96** (run 48359809526): passed. Every step ran,
  among them the new journey "An email account registers, signs in,
  orders and becomes a seller", the Telegram sign-in journey and every
  page in both languages with the accessibility check. The new journey's
  log ends "email account journey: passed", with no console error.
- The pull request's first commit, `28038a5`, had CI #219 passed and
  Browser journeys #95 failed. `ece22dc` is the fix for that failure.
- 8 of 8 checks passed on `ece22dc`. **The pull request has not changed
  since this review**: its head is still `ece22dc`, last updated 17:44 UTC.

**Here, on `ece22dc`.** This used a copy of the commit, outside the
pull request's branch, and nothing was pushed. The setup matched CI's:
PostgreSQL 17.12, MinIO with its restricted users, PostgreSQL 17's own
tools for the backup tests, CI's "fail rather than skip" switches, and
root, so the root-only tests ran too.

- **The whole API suite: 2,509 passed, 0 skipped, 0 failed, in 32 min
  26 s.** That is 2,506 + 3, exactly CI's total.
- Lint passed; 320 files already formatted; strict types: no issues in
  177 files.
- Migrations up to `0031`; "no new upgrade operations".
- Both API description copies match exactly.
- Web app: lint and types passed; **320 unit tests passed in 35 files,
  0 skipped**.

**Here, on the old code `f28a9c8`.** See check 10 in the table above.

**My 6 demonstration tests on `ece22dc`.** These were written for this
review and not committed to the pull request. Each passed, meaning:

1. Strangers lock the owner out with the default settings (D1).
2. That lock also refuses a genuine staff code (D1).
3. A recycled-number holder passes the staff tool's suggested check and
   gets in (D2).
4. After a code takeover, the newcomer binds their own Telegram for good
   (check 5).
5. The timing above (check 2).
6. The request-forgery checks hold on every new route (check 8).

They are in the appendix
`docs/reports/2026-12-09-pr27-review-demonstrations.md`, for the engineer
who fixes D1 and D2.

**Not run here.** These ran on GitHub only, on `ece22dc`:

- The browser journeys (#96).
- The production rehearsal (CI #220).
- The web app's production build (CI #220).

## Not verified, or UNKNOWN

- **UNKNOWN:** a native speaker's review of the new Amharic texts. I
  checked that each one exists, not how it reads.
- **UNKNOWN:** how many people will share one mobile network address
  (N5, and P-119-5 to P-119-7).
- **UNKNOWN:** how many real accounts will have only an email address,
  so how often staff recovery will be needed (check 5).
- Nothing was tried with the real Telegram bot or a real phone.
  Telegram was played by the test suite, as in every earlier review.

## What was not done

- **Pull request #27 was not merged**, because of D1 and D2.
- **Nothing in it was fixed.** Nothing was commented on it or pushed to
  its branch.
- **`main` is unchanged** at `f28a9c8`.
- **Part 2 (F-35, asking before a Telegram sign-in makes a new account)
  was not started**, as the request says when Part 1 does not merge.
  F-35 itself exists only in the unmerged pull request's
  `docs/DECISIONS.md` (OPEN there); `main` has no F-35 yet. The founder's
  decision on it is in the request, not yet in the repository.
- When D1 and D2 are fixed, the pull request needs a new outside review
  of its new latest commit before it is merged, and then Part 2 can
  start.
