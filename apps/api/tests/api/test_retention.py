"""Deleting old search logs and rate-limit counters (blueprint H.2; F-08, D-083).

The periods are PROVISIONAL: the founder must confirm them before going live.
These tests pin what the job does with whatever periods are set.
"""

from __future__ import annotations

import re
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from markx.accounts import service as accounts
from markx.accounts.invitations import never_signed_in_to
from markx.accounts.models import (
    OtpChallenge,
    SessionKind,
    TelegramLinkToken,
    TelegramUpdate,
    User,
)
from markx.accounts.models import Session as UserSession
from markx.audit.models import AuditLog
from markx.core import ratelimit, settings_store
from markx.core.models import RateLimitCounter
from markx.notifications.models import Notification, NotificationDelivery, SmsMessage
from markx.ops import retention
from markx.search.models import SearchQuery
from markx.worker import jobs as scheduled
from markx.worker.runner import run_once
from tests.conftest import ApiClient

NOW = datetime(2026, 11, 18, 12, 0, tzinfo=UTC)


def _search(db: Session, age: timedelta, text: str) -> None:
    db.add(
        SearchQuery(
            query=text, normalized=text, script="latin", result_count=0, created_at=NOW - age
        )
    )


def _counter(db: Session, bucket: str, window_start: datetime) -> None:
    db.add(RateLimitCounter(bucket=bucket, window_start=window_start, count=3))


def _left(db: Session) -> tuple[set[str], set[str]]:
    db.rollback()
    return (
        set(db.scalars(select(SearchQuery.query))),
        set(db.scalars(select(RateLimitCounter.bucket))),
    )


def test_old_searches_and_finished_counters_go_and_the_rest_stays(db: Session) -> None:
    _search(db, timedelta(days=181), "older than 180 days")
    _search(db, timedelta(days=179), "younger than 180 days")
    # The longest window is a day; a counter is kept a day after it could end.
    _counter(db, "ended over a day ago", NOW - timedelta(days=2, minutes=1))
    _counter(db, "daily window maybe still open", NOW - timedelta(hours=23))
    _counter(db, "this hour", NOW.replace(minute=0))
    db.commit()

    assert retention.prune(db, NOW) == 2
    db.commit()
    assert _left(db) == (
        {"younger than 180 days"},
        {"daily window maybe still open", "this hour"},
    )
    entry = db.scalar(select(AuditLog).where(AuditLog.action == "retention.prune"))
    assert entry is not None
    assert (entry.actor_type, entry.target_type) == ("system", "retention")
    assert entry.after is not None
    assert (entry.after["search_queries"], entry.after["rate_limit_counters"]) == (1, 1)


def test_the_periods_are_settings(db: Session) -> None:
    _search(db, timedelta(days=45), "45 days old")
    _counter(db, "began four days ago", NOW - timedelta(days=4))
    db.commit()

    # Longer periods keep both ...
    settings_store.set_setting(db, "retention.search_queries_days", 60)
    settings_store.set_setting(db, "retention.rate_limit_counters_days", 5)
    db.commit()
    assert retention.prune(db, NOW) == 0
    db.commit()
    assert _left(db) == ({"45 days old"}, {"began four days ago"})

    # ... shorter ones delete both.
    settings_store.set_setting(db, "retention.search_queries_days", 30)
    settings_store.set_setting(db, "retention.rate_limit_counters_days", 2)
    db.commit()
    assert retention.prune(db, NOW) == 2
    db.commit()
    assert _left(db) == (set(), set())


def test_with_nothing_to_delete_nothing_is_written(db: Session) -> None:
    _search(db, timedelta(days=1), "yesterday")
    db.commit()
    assert retention.prune(db, NOW) == 0
    db.commit()
    assert db.scalar(select(func.count()).select_from(AuditLog)) == 0


def test_the_worker_runs_it_once_a_day(db: Session) -> None:
    job = next(j for j in scheduled.JOBS if j.name == "retention.prune")
    assert job.every == timedelta(days=1)
    _search(db, timedelta(days=400), "a year old")
    db.commit()
    report = run_once(NOW, jobs=(job,))
    assert [(o.name, o.ok, o.result) for o in report.jobs] == [("retention.prune", True, 1)]
    assert _left(db)[0] == set()


def test_old_telegram_update_ids_and_links_go_and_recent_ones_stay(db: Session) -> None:
    """D-093: a week of webhook update ids, a month of connection links."""
    db.add(TelegramUpdate(update_id=1, received_at=NOW - timedelta(days=8)))
    db.add(TelegramUpdate(update_id=2, received_at=NOW - timedelta(days=6)))
    user = accounts.get_or_create_user_by_phone(db, "+251911000001")
    accounts.start_session(
        db, user, kind=SessionKind.CUSTOMER, transport="cookie", ip=None, user_agent=None
    )
    db.flush()
    session_id = db.scalars(select(UserSession.id)).one()
    for days, status, digest in ((31, "revoked", b"o" * 32), (29, "revoked", b"n" * 32)):
        made = NOW - timedelta(days=days)
        db.add(
            TelegramLinkToken(
                user_id=user.id, session_id=session_id, token_hash=digest, status=status,
                created_at=made, expires_at=made + timedelta(minutes=10), finished_at=made,
            )
        )  # fmt: skip
    db.commit()

    assert retention.prune(db, NOW) == 2
    db.commit()
    db.rollback()
    assert set(db.scalars(select(TelegramUpdate.update_id))) == {2}
    assert set(db.scalars(select(TelegramLinkToken.token_hash))) == {b"n" * 32}
    entry = db.scalar(select(AuditLog).where(AuditLog.action == "retention.prune"))
    assert entry is not None
    assert entry.after is not None
    assert (entry.after["telegram_updates"], entry.after["telegram_link_tokens"]) == (1, 1)


def test_no_rate_limit_may_use_a_window_longer_than_the_job_allows_for() -> None:
    """Otherwise the job could delete a count that is still being used."""
    with pytest.raises(ValueError, match="at most"):
        ratelimit.hit("test:too-long", 5, ratelimit.LONGEST_WINDOW + timedelta(seconds=1))


# -- what signing in and sending leave behind (D-134) ------------------------------------------


def test_codes_sessions_sent_records_and_read_messages_go_and_nothing_else(
    db: Session, client: ApiClient
) -> None:
    client.sign_in("0911223344")
    user = db.scalars(select(User)).one()
    db.execute(text("delete from sessions"))
    db.execute(text("delete from otp_challenges"))
    db.execute(text("delete from sms_messages"))
    day = timedelta(days=1)

    def code(ended: timedelta) -> None:
        db.add(
            OtpChallenge(
                phone="+251911223344", code_hash=b"x" * 32, channel="sms",
                created_at=NOW - ended - timedelta(minutes=5), expires_at=NOW - ended,
            )
        )  # fmt: skip

    def session(name: str, *, made: timedelta, revoked: timedelta | None = None,
                expires: timedelta, idle: timedelta) -> None:  # fmt: skip
        db.add(
            UserSession(
                user_id=user.id, token_hash=name.encode().ljust(32, b"."), kind="customer",
                transport="cookie", created_at=NOW - made, last_seen_at=NOW - made,
                revoked_at=None if revoked is None else NOW - revoked,
                expires_at=NOW - expires, idle_expires_at=NOW - idle, user_agent=name,
            )
        )  # fmt: skip

    code(timedelta(hours=24, minutes=1))
    code(timedelta(hours=23))
    session(
        "signed out long ago", made=200 * day, revoked=91 * day, expires=-9 * day, idle=-9 * day
    )
    session("ran out long ago", made=200 * day, expires=91 * day, idle=100 * day)
    session("unused since long ago", made=200 * day, expires=-9 * day, idle=91 * day)
    session("signed out lately", made=200 * day, revoked=89 * day, expires=-9 * day, idle=-9 * day)
    session("still signed in", made=200 * day, expires=-9 * day, idle=-9 * day)
    # Counted from when it was read: whoever comes back after a year finds their
    # messages, and keeps them for a year.
    for name, age, read in (("read long ago", 700, 366), ("read", 700, 364),
                            ("old and never read", 700, None)):  # fmt: skip
        db.add(
            Notification(
                user_id=user.id, channel="in_app", template=name, params={},
                created_at=NOW - age * day, read_at=None if read is None else NOW - read * day,
            )
        )  # fmt: skip
    db.flush()
    kept = db.scalars(select(Notification).where(Notification.template == "read")).one()
    unread = db.scalars(
        select(Notification).where(Notification.template == "old and never read")
    ).one()
    for notification, age in ((kept, 91), (unread, 89)):
        db.add(
            NotificationDelivery(
                notification_id=notification.id, channel="telegram", status="accepted",
                template=notification.template, provider="fake",
                created_at=NOW - age * day, updated_at=NOW - age * day,
                completed_at=NOW - age * day,
            )
        )  # fmt: skip
        db.add(
            SmsMessage(
                purpose="notification", phone_ref=b"p" * 32, notification_id=notification.id,
                provider="fake", status="accepted", created_at=NOW - age * day,
            )
        )  # fmt: skip
    # An account from before sign-ins were noted on it, and one that was here
    # yesterday on another phone.
    db.execute(text("update users set last_seen_at = null"))
    lately = User(phone="+251911223355", language="am", last_seen_at=NOW - day)
    db.add(lately)
    db.flush()
    db.add(
        UserSession(
            user_id=lately.id, token_hash=b"l" * 32, kind="customer", transport="cookie",
            created_at=NOW - 200 * day, last_seen_at=NOW - 200 * day, revoked_at=NOW - 100 * day,
            expires_at=NOW + day, idle_expires_at=NOW + day, user_agent="an old phone",
        )
    )  # fmt: skip
    db.commit()

    retention.prune(db, NOW)
    db.commit()
    assert db.scalars(select(OtpChallenge.expires_at)).all() == [NOW - timedelta(hours=23)]
    assert set(db.scalars(select(UserSession.user_agent))) == {
        "signed out lately",
        "still signed in",
    }
    assert set(db.scalars(select(Notification.template))) == {"read", "old and never read"}
    assert db.scalars(select(NotificationDelivery.notification_id)).all() == [unread.id]
    assert db.scalars(select(SmsMessage.notification_id)).all() == [unread.id]
    # Somebody has signed in to this account: no invitation link hands it over
    # (F-36), whatever became of the sessions.
    db.execute(text("delete from sessions"))
    db.commit()
    db.expire_all()
    assert not never_signed_in_to(db, db.scalars(select(User).where(User.id == user.id)).one())
    # What was known already is not written over.
    assert db.scalar(select(User.last_seen_at).where(User.id == lately.id)) == NOW - day
    line = db.scalars(select(AuditLog).where(AuditLog.action == "retention.prune")).one()
    assert {k: line.after[k] for k in ("otp_challenges", "sessions", "sms_messages",
                                       "notification_deliveries", "notifications_read")} == {
        "otp_challenges": 1, "sessions": 4, "sms_messages": 1,
        "notification_deliveries": 1, "notifications_read": 1,
    }  # fmt: skip


def test_orders_money_reviews_and_the_log_are_never_deleted(db: Session) -> None:
    """The job names what it deletes from; none of these tables is there."""
    source = Path(retention.__file__).read_text()
    deleted = set(re.findall(r"delete\((\w+)\)", source))
    assert {
        "OtpChallenge",
        "Session",
        "SmsMessage",
        "NotificationDelivery",
        "Notification",
    } <= deleted
    assert not deleted & {
        "Order", "SellerOrder", "OrderItem", "OrderStatusEvent", "SellerBill", "SellerBillLine",
        "FeeCharge", "LedgerEntry", "LedgerTransaction", "PaymentIntent", "PaymentClaim",
        "Review", "AuditLog", "ReceivedQuestion", "OrderMessage", "DataRequest", "User",
    }  # fmt: skip
