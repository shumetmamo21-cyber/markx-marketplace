"""Deleting what MarkX no longer needs (blueprint H.2; F-08, D-083).

PROVISIONAL: the periods are the engineer's guess, filled in at the founder's
request (D-083). THE FOUNDER MUST CONFIRM OR CHANGE THEM BEFORE MARKX GOES
LIVE. They are settings, so changing them needs no code.

* `search_queries`: one row per first page of a search, for the zero-result
  report. Kept `retention.search_queries_days` (180: two seasons of that
  report). A row holds no name or phone number, but may hold a signed-in
  buyer's id.
* `rate_limit_counters`: one row per bucket and window, useless once its
  window has ended. Kept `retention.rate_limit_counters_days` (1) after the
  longest window could have ended (`ratelimit.LONGEST_WINDOW`), so no count
  that is still being used is deleted.

* `telegram_updates`: the update ids the Telegram webhook has handled
  (D-093), kept `TELEGRAM_UPDATES_KEPT` (7 days). Telegram stops resending
  an update long before then; the rows hold nothing but the id and a time.
* `telegram_link_tokens`: one-time Telegram connection links (D-093), kept
  `TELEGRAM_LINKS_KEPT` (30 days) after they were made. A link lives 30
  minutes at most, so these are all used, replaced or expired; the person's
  settings only ever read the newest. Fixed periods, not settings: neither
  table is a record anyone reads later, and neither holds a token.

* `telegram_sign_ins`: website sign-ins with Telegram (D-101), kept
  `TELEGRAM_SIGN_INS_KEPT` (30 days), like connection links: each lives 30
  minutes at most and holds no token or secret.
  **A code that nobody typed (D-130):** when this job next runs after the time
  of such a sign-in or connection link ran out, the phone number and the
  Telegram account that opened it are taken off. (A number is never kept with
  a sign-in that ended in another way.)
* `telegram_init_data_uses`: keyed hashes of Mini App start-up data already
  accepted (D-101, M4), kept `TELEGRAM_INIT_DATA_KEPT` (2 days): data older
  than an hour is refused for its age anyway (`TELEGRAM_AUTH_MAX_AGE`).
* `telegram_app_visits`: whose Telegram a page was open in (D-202), gone once it may not be open
  any longer (`inside.service.VISIT_HOURS`).
* `known_browsers`: browsers that signed in to an account (D-119, the fix of
  the outside review's D1), kept `auth.known_browser_days` (365, PROVISIONAL
  P-119-15) after their last sign-in there. A row holds a keyed hash of the
  browser's cookie, never the cookie.
* `number_proofs`: a number that Telegram confirmed for an order (D-208), gone when it holds no longer:
  `orders.number.HOLDS` after it was confirmed, and after half an hour when it never was.
* `hidden_shops`, `hidden_writers`: what a browser without an account had hidden (D-216), kept as long as
  its cookie (`auth.known_browser_days`) after it hid something last; that of an account as long as the
  account. A row holds a keyed hash of the cookie, never the cookie.
* `people_refused`: how many people were turned away by which rule (D-208), kept `ops.refused.KEPT` (30
  days). A row says of nobody who it was.
* `account_invitations`: invitation links (F-36, D-121), kept
  `ACCOUNT_INVITATIONS_KEPT` (30 days) after they were made. A link lives
  14 days at most (`auth.invitation_link_hours`), so these are all used,
  refused, replaced or expired. A row holds a keyed hash of the link's
  token, never the token, and the Telegram account that opened it; who
  invited whom, and what came of it, stays in the audit log.

* `team_invitations`: invitation links to a team (F-37, D-127), kept
  `TEAM_INVITATIONS_KEPT` (30 days, PROVISIONAL P-127-7) after they ended.
  The daily job first writes down the ones whose time ran out, which removes
  what a future member of staff chose (the password's hash and the encrypted
  authenticator secret) at once, not after 30 days. A row holds a keyed hash
  of the link's token, never the token; who invited whom, and what came of
  it, stays in the audit log.

* `staff_key_setups`: a new authenticator or staff password on its way (D-151, D-158). Nothing is
  deleted; the daily job takes the encrypted key off one that nobody finished in time.

* `product_questions` (D-172): who asked is taken off after `questions.asker_kept_days` (90,
  PROVISIONAL P-172-5), also out of that person's own messages. The words, and the answer, stay.

* `email_messages`: the delivery record of each email (D-122), kept
  `EMAIL_MESSAGES_KEPT` (30 days, PROVISIONAL P-122-12): long enough to see
  why an email did not arrive. Never the text, the link or the address.
  While email is on, the failures since the last email that went out stay
  until one goes out: they keep the alert `email.failures` open.
* `email_links`: one-time links by email (D-122), kept `EMAIL_LINKS_KEPT` (35
  days, P-122-12): longer than the longest wait before a Telegram account can
  be connected after a new password (`auth.email_reset_telegram_block_days`, 30
  at most), which is counted from the link's use. A row holds keyed hashes
  of the link's token and of the address, never either of them.

* `users.new_email`: a corrected address nobody has confirmed (D-128) is taken
  off the account again after `NEW_EMAIL_KEPT` (7 days, PROVISIONAL P-128-2).
  It may be a mistake, or somebody else's; the account keeps the address it
  had, and it can be corrected again.

* **What signing in and sending leave behind** (D-134, the audit's L4), all
  PROVISIONAL P-134-6. Nothing counts or compares with what is this old: the
  limits look back a day at most, and a message is tried for a few hours.
  - `otp_challenges`: sign-in codes, `CODES_KEPT` (24 hours) after their time
    ended.
  - `sessions`: `SESSIONS_KEPT` (90 days) after they ended: signed out, run out,
    or unused for too long. An account is never handed over with an invitation
    link once somebody has signed in to it (F-36); that is known from
    `users.last_seen_at`, which is written first for an account that lacks it.
  - `sms_messages` and `notification_deliveries`: the records of sent SMS and
    Telegram messages, `SENT_KEPT` (90 days). The email records go sooner
    (above).
  - `notifications`: a person's messages in MarkX, `READ_MESSAGES_KEPT` (12
    months) after they were read. A message nobody has read stays.

* `product_requests.contact_phone`: the number somebody left with a request for a
  product (D-140) is taken off `retention.request_numbers_days` (90, PROVISIONAL
  P-140-3) after staff's answer, and so is one they wrote among their words. The
  request stays, without it.

* `kept_orders` (D-167): the Telegram number and the email address where a buyer without an account
  kept an order are taken off `FORGET_AFTER` (30 days, PROVISIONAL P-167-5) after the order ended,
  or after its link stopped working when it never did. The order stays, without them.
  `order_email_refusals`: that somebody said "This is not mine", `NOT_MINE_FOR` (30 days, P-167-4).

**Never deleted:** orders, bills and everything about money, reviews, a shop's papers with
those that were replaced (D-156), the published rules of MarkX and who accepted which (D-153),
what readers said of the Amharic and their links (D-157), that a message about a kept order was
sent (`kept_order_news`: without number or address, D-167), and the audit log.

The daily job `retention.prune` deletes them all and, when it deleted anything,
records how many rows of each in the audit log, which nothing can rewrite.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any, cast

from sqlalchemy import CursorResult, and_, delete, not_, or_, select, update
from sqlalchemy.orm import Session as DbSession

from markx.accounts import browsers, google_sign_in
from markx.accounts.models import (
    AccountInvitation,
    EmailLink,
    OtpChallenge,
    Session,
    TeamInvitation,
    TelegramAppVisit,
    TelegramInitDataUse,
    TelegramLinkStatus,
    TelegramLinkToken,
    TelegramSignIn,
    TelegramSignInStatus,
    TelegramUpdate,
    User,
)
from markx.amharic import service as amharic
from markx.audit.service import Actor, record_by
from markx.core import ratelimit, settings_store
from markx.core.config import get_config
from markx.core.models import RateLimitCounter
from markx.kept import service as kept
from markx.notifications import email
from markx.notifications.models import (
    EmailRecord,
    Notification,
    NotificationDelivery,
    SmsMessage,
)
from markx.ops import refused
from markx.orders import number
from markx.phones import service as phones
from markx.questions import service as questions
from markx.saying_no import service as saying_no
from markx.search import requests as product_requests
from markx.search.models import SearchQuery
from markx.teams import service as team_invitations
from markx.teams import staff_keys

TELEGRAM_UPDATES_KEPT = timedelta(days=7)
TELEGRAM_LINKS_KEPT = timedelta(days=30)
TELEGRAM_SIGN_INS_KEPT = timedelta(days=30)
TELEGRAM_INIT_DATA_KEPT = timedelta(days=2)
# So long after its time ran out the page still says "expired".
TELEGRAM_CODE_GRACE = timedelta(hours=1)
ACCOUNT_INVITATIONS_KEPT = timedelta(days=30)
# PROVISIONAL (P-127-7, D-127), as the links of D-121.
#   The engineer's guess; THE FOUNDER MUST CONFIRM OR CHANGE IT BEFORE MARKX
#   GOES LIVE.
TEAM_INVITATIONS_KEPT = timedelta(days=30)
EMAIL_MESSAGES_KEPT = timedelta(days=30)
EMAIL_LINKS_KEPT = timedelta(days=35)
NEW_EMAIL_KEPT = timedelta(days=7)
# PROVISIONAL (P-134-6, D-134): the founder's own periods, named as provisional.
#   THE FOUNDER MUST CONFIRM OR CHANGE THEM BEFORE MARKX GOES LIVE.
CODES_KEPT = timedelta(hours=24)
SESSIONS_KEPT = timedelta(days=90)
SENT_KEPT = timedelta(days=90)
READ_MESSAGES_KEPT = timedelta(days=365)


def _deleted(result: Any) -> int:
    return int(cast(CursorResult[Any], result).rowcount or 0)


def prune(db: DbSession, now: datetime) -> int:
    """The scheduled `retention.prune` job. Returns how many rows it deleted."""
    search_days = settings_store.get_int(db, "retention.search_queries_days")
    counter_days = settings_store.get_int(db, "retention.rate_limit_counters_days")
    search_cutoff = now - timedelta(days=search_days)
    counter_cutoff = now - ratelimit.LONGEST_WINDOW - timedelta(days=counter_days)

    # Accounts before their links, as everywhere (`telegram_link`): somebody
    # may be asking for a new link at this very moment.
    corrections = _deleted(
        db.execute(
            update(User)
            .where(User.new_email_asked_at < now - NEW_EMAIL_KEPT)
            .values(new_email=None, new_email_asked_at=None)
            .execution_options(synchronize_session=False)
        )
    )
    searches = _deleted(
        db.execute(delete(SearchQuery).where(SearchQuery.created_at < search_cutoff))
    )
    counters = _deleted(
        db.execute(delete(RateLimitCounter).where(RateLimitCounter.window_start < counter_cutoff))
    )
    updates = _deleted(
        db.execute(
            delete(TelegramUpdate).where(TelegramUpdate.received_at < now - TELEGRAM_UPDATES_KEPT)
        )
    )
    links = _deleted(
        db.execute(
            delete(TelegramLinkToken).where(
                TelegramLinkToken.created_at < now - TELEGRAM_LINKS_KEPT
            )
        )
    )
    sign_ins = _deleted(
        db.execute(
            delete(TelegramSignIn).where(TelegramSignIn.created_at < now - TELEGRAM_SIGN_INS_KEPT)
        )
    )
    # A code nobody typed: whose it was is of no use any more (D-130).
    codes_given_up = 0
    for row, waiting in (
        (TelegramLinkToken, (TelegramLinkStatus.PENDING,)),
        (
            TelegramSignIn,
            (
                TelegramSignInStatus.OPENED,
                TelegramSignInStatus.CODE_SHOWN,
                TelegramSignInStatus.CHOOSING,
            ),
        ),
    ):
        values: dict[str, Any] = {"status": "revoked", "finished_at": now, "telegram_id": None}
        if row is TelegramSignIn:
            values["phone"] = None
        codes_given_up += _deleted(
            db.execute(
                update(row)
                .where(
                    row.status.in_(waiting),
                    row.telegram_id.is_not(None),
                    row.expires_at < now - TELEGRAM_CODE_GRACE,
                )
                .values(**values)
                .execution_options(synchronize_session=False)
            )
        )
    init_data = _deleted(
        db.execute(
            delete(TelegramInitDataUse).where(
                TelegramInitDataUse.used_at < now - TELEGRAM_INIT_DATA_KEPT
            )
        )
    )
    # D-205: on their way to Google and back.
    from_google = google_sign_in.clear(db, now)
    # D-202: whose Telegram a page was open in.
    visits = _deleted(db.execute(delete(TelegramAppVisit).where(TelegramAppVisit.expires_at < now)))
    known = browsers.forget_old(db, now)
    # D-208: numbers that were confirmed for an order, and who was refused on which day.
    proofs, refusals = number.forget(db, now), refused.forget(db, now)
    invitations = _deleted(
        db.execute(
            delete(AccountInvitation).where(
                AccountInvitation.created_at < now - ACCOUNT_INVITATIONS_KEPT
            )
        )
    )
    ended = team_invitations.note_expired(db, now)
    keys_given_up = staff_keys.note_expired(db, now)
    amharic.note_live(db, now)  # D-157: corrections that a new version has
    team_links = _deleted(
        db.execute(
            delete(TeamInvitation).where(
                TeamInvitation.status.not_in(team_invitations.OPEN),
                TeamInvitation.finished_at < now - TEAM_INVITATIONS_KEPT,
            )
        )
    )
    needed = [not_(and_(*email.not_sent_since_the_last(db, now)))] if get_config().email_on else []
    emails = _deleted(
        db.execute(
            delete(EmailRecord).where(EmailRecord.created_at < now - EMAIL_MESSAGES_KEPT, *needed)
        )
    )
    email_links = _deleted(
        db.execute(delete(EmailLink).where(EmailLink.created_at < now - EMAIL_LINKS_KEPT))
    )
    codes = _deleted(
        db.execute(delete(OtpChallenge).where(OtpChallenge.expires_at < now - CODES_KEPT))
    )
    over = or_(
        Session.revoked_at < now - SESSIONS_KEPT,
        Session.expires_at < now - SESSIONS_KEPT,
        Session.idle_expires_at < now - SESSIONS_KEPT,
    )
    # Somebody has signed in to these accounts, whatever becomes of the session.
    db.execute(
        update(User)
        .where(User.last_seen_at.is_(None), User.id.in_(select(Session.user_id).where(over)))
        .values(last_seen_at=now - SESSIONS_KEPT)
        .execution_options(synchronize_session=False)
    )
    sessions = _deleted(
        db.execute(delete(Session).where(over).execution_options(synchronize_session=False))
    )
    sms = _deleted(db.execute(delete(SmsMessage).where(SmsMessage.created_at < now - SENT_KEPT)))
    deliveries = _deleted(
        db.execute(
            delete(NotificationDelivery).where(NotificationDelivery.created_at < now - SENT_KEPT)
        )
    )
    messages = _deleted(
        db.execute(
            delete(Notification).where(
                Notification.read_at < now - READ_MESSAGES_KEPT,
            )
        )
    )
    # D-140: the number somebody left with a request for a product.
    request_numbers = product_requests.forget_numbers(
        db, now - timedelta(days=settings_store.get_int(db, "retention.request_numbers_days")), now
    )
    # D-167: where a buyer without an account kept an order that ended long ago.
    kept_orders = kept.forget(db, now)
    # D-203: phones on which nobody hears anything any more.
    phones_forgotten = phones.clean_up(db, now)
    # D-172: who asked a shop a question.
    askers = questions.forget_askers(db, now)
    # D-216: what a browser without an account had hidden.
    lists = saying_no.forget_browsers(db, now)
    total = (
        lists + proofs + refusals + searches + counters + updates + links + sign_ins + init_data + visits + known + invitations
        + emails + from_google + email_links + team_links + codes + sessions + sms + deliveries + messages
    )  # fmt: skip
    if (
        total
        or ended
        or keys_given_up
        or corrections
        or codes_given_up
        or request_numbers
        or kept_orders
        or askers
    ):
        record_by(
            db, Actor.system(), "retention.prune", "retention", now.date().isoformat(),
            after={
                "search_queries": searches, "search_queries_before": search_cutoff.isoformat(),
                "rate_limit_counters": counters,
                "rate_limit_counters_before": counter_cutoff.isoformat(),
                "telegram_updates": updates, "telegram_link_tokens": links,
                "telegram_sign_ins": sign_ins, "telegram_init_data_uses": init_data,
                "telegram_app_visits": visits, "google_sign_ins": from_google,
                "known_browsers": known, "account_invitations": invitations,
                "number_proofs": proofs, "people_refused": refusals, "hidden_lists": lists,
                "email_messages": emails, "email_links": email_links,
                "team_invitations": team_links, "team_invitations_ended": ended,
                "staff_keys_given_up": keys_given_up,
                "email_corrections_dropped": corrections,
                "telegram_codes_given_up": codes_given_up,
                "request_numbers_taken_off": request_numbers,
                "kept_orders_forgotten": kept_orders,
                "phones_forgotten": phones_forgotten,
                "question_askers_forgotten": askers,
                "otp_challenges": codes, "sessions": sessions, "sms_messages": sms,
                "notification_deliveries": deliveries, "notifications_read": messages,
            },
        )  # fmt: skip
    return total
