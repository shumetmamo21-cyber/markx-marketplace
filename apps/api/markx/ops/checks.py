"""What the marketplace checks about itself (blueprint F.8, F.12; D-064).

Each check reads the database and returns findings: a stable key, a
severity, one line a person can act on, and details. Findings carry counts,
order codes and ids, never a name, phone number or address (F.12: alerts
leave the server).

`watch` checks run every few minutes; `reconcile` checks run once a day and
prove that order totals add up and that fees match the ledger (F.12, "a
daily reconciliation report").
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from cryptography import x509
from sqlalchemy import and_, distinct, func, or_, select
from sqlalchemy.orm import Session

from markx.accounts.models import (
    DataRequest,
    RemovalRoute,
    RemovalStatus,
    TelegramRemoval,
    User,
    UserStatus,
)
from markx.audit.models import AuditLog
from markx.backup.models import MENDED, BackupMinutes, BackupRun
from markx.billing.models import BillCarried, BillClaim, BillPayment, BillStatus, SellerBill
from markx.catalog.models import ImageStatus, ProductImage
from markx.core import ratelimit, settings_store
from markx.core.addresses import own_name
from markx.core.brand import BRAND, named
from markx.core.config import get_config
from markx.core.storage import (
    GCSObjectStore,
    S3ObjectStore,
    StorageUnavailable,
    get_private_storage,
    get_public_storage,
)
from markx.notifications import delivery, email, genuine
from markx.notifications.models import (
    DeliveryChannel,
    DeliveryStatus,
    EmailRecord,
    Notification,
    NotificationDelivery,
    Outbox,
    SmsMessage,
    SmsStatus,
)
from markx.offers.models import Inventory, InventoryReservation, ReservationStatus
from markx.orders import paying, received, stalled
from markx.orders.models import (
    DigitalPayment,
    Order,
    OrderItem,
    OrderStatusEvent,
    PaymentClaim,
    ReceivedQuestion,
    SellerOrder,
    SellerOrderStatus,
)
from markx.payments.models import FeeCharge, LedgerEntry
from markx.phones.sender import PhoneErrorCode
from markx.trust.models import (
    CaseStage,
    DisputeCase,
    Report,
    ReportStatus,
    Review,
    ReviewStatus,
)
from markx.worker.models import ScheduledJob

logger = logging.getLogger("markx.ops.checks")

SAMPLE = 10  # ids or codes named in one finding

# How long past its moment a thing may be before it is called stuck. The
# jobs run every one to ten minutes, so these leave room for a slow run.
STUCK_DELIVERED = timedelta(minutes=30)
STUCK_PLACED = timedelta(minutes=15)
STUCK_HOLD = timedelta(minutes=30)
OUTBOX_BACKLOG = timedelta(minutes=15)
IMAGE_STUCK = timedelta(minutes=30)
# A paid part whose handover failed is reported once it has waited a day for
# a retry (D-086): going back to the shop needs staff to settle the money.
PAID_DELIVERY_FAILED = timedelta(days=1)
JOB_FAILURES_ALERT = 3
SMS_WARNING_SHARE = 0.8


@dataclass(frozen=True, slots=True)
class Finding:
    key: str
    severity: str  # "warning" or "critical"
    summary: str
    details: dict[str, Any] = field(default_factory=dict)


Check = Callable[[Session, datetime], list[Finding]]


# -- watch -----------------------------------------------------------------------------


def failing_jobs(db: Session, now: datetime) -> list[Finding]:
    """A scheduled job that failed three times in a row (F.8)."""
    return [
        Finding(
            key=f"job.failing:{job.name}",
            severity="critical",
            summary=f"The scheduled job {job.name} has failed {job.consecutive_failures} times "
            "in a row.",
            details={
                "job": job.name,
                "failures": job.consecutive_failures,
                "last_error": (job.last_error or "")[:300],
            },
        )
        for job in db.scalars(
            select(ScheduledJob)
            .where(ScheduledJob.consecutive_failures >= JOB_FAILURES_ALERT)
            .order_by(ScheduledJob.name)
        )
    ]


def overdue_jobs(db: Session, now: datetime) -> list[Finding]:
    """A job that was due long ago and has not run: a worker is stuck, or the
    job's own lock is held by a run that never ends."""
    late = list(
        db.scalars(
            select(ScheduledJob.name)
            .where(
                ScheduledJob.next_run_at < now - timedelta(minutes=30),
                # The watch itself is running right now; its row is updated
                # only when it returns.
                ScheduledJob.name != "ops.watch",
            )
            .order_by(ScheduledJob.name)
        )
    )
    if not late:
        return []
    return [
        Finding(
            key="jobs.overdue",
            severity="critical",
            summary=f"{len(late)} scheduled job(s) are more than 30 minutes overdue: "
            f"{', '.join(late[:SAMPLE])}.",
            details={"jobs": late},
        )
    ]


def outbox_problems(db: Session, now: datetime) -> list[Finding]:
    """Messages that gave up, and a queue that is not draining."""
    findings = []
    failed = db.execute(
        select(Outbox.topic, func.count())
        .where(Outbox.status == "failed", Outbox.finished_at >= now - timedelta(days=7))
        .group_by(Outbox.topic)
        .order_by(Outbox.topic)
    ).all()
    if failed:
        total = sum(count for _, count in failed)
        findings.append(
            Finding(
                key="outbox.failed",
                severity="critical",
                summary=f"{total} outbox message(s) gave up in the last 7 days "
                f"({', '.join(f'{topic}: {count}' for topic, count in failed)}).",
                details={"by_topic": dict(failed)},
            )
        )
    backlog = db.execute(
        # By the database's clock, which stamped `run_after` itself.
        select(func.count(), func.min(Outbox.run_after)).where(
            Outbox.status == "pending", Outbox.run_after < func.now() - OUTBOX_BACKLOG
        )
    ).one()
    if backlog[0]:
        findings.append(
            Finding(
                key="outbox.backlog",
                severity="warning",
                summary=f"{backlog[0]} outbox message(s) have waited more than 15 minutes.",
                details={"count": backlog[0], "oldest_due": backlog[1].isoformat()},
            )
        )
    return findings


def _codes(db: Session, condition: Any) -> tuple[int, list[str]]:
    count = int(db.scalar(select(func.count()).select_from(SellerOrder).where(condition)) or 0)
    codes = list(
        db.scalars(
            select(Order.code)
            .join(SellerOrder, SellerOrder.order_id == Order.id)
            .where(condition)
            .order_by(SellerOrder.id)
            .limit(SAMPLE)
        )
    )
    return count, codes


def stuck_orders(db: Session, now: datetime) -> list[Finding]:
    """Orders a job should already have moved on: the job is failing for
    them (D-060), or not running at all (F.12, "stuck orders")."""
    findings = []
    rules: Sequence[tuple[str, str, Any, str]] = (
        (
            "orders.stuck_delivered",
            "critical",
            and_(
                SellerOrder.status == SellerOrderStatus.DELIVERED,
                SellerOrder.problem_window_ends_at < now - STUCK_DELIVERED,
            ),
            "delivered part(s) are still not completed 30 minutes after their problem window",
        ),
        (
            "orders.stuck_placed",
            "critical",
            and_(
                SellerOrder.status == SellerOrderStatus.PLACED,
                SellerOrder.response_deadline < now - STUCK_PLACED,
            ),
            "unanswered part(s) have not expired 15 minutes after their deadline",
        ),
    )
    for key, severity, condition, words in rules:
        count, codes = _codes(db, condition)
        if count:
            findings.append(
                Finding(
                    key=key,
                    severity=severity,
                    summary=f"{count} {words} ({', '.join(codes)}).",
                    details={"count": count, "order_codes": codes},
                )
            )
    held = db.scalar(
        select(func.count(func.distinct(OrderItem.seller_order_id)))
        .join(InventoryReservation, InventoryReservation.order_item_id == OrderItem.id)
        .join(SellerOrder, SellerOrder.id == OrderItem.seller_order_id)
        .where(
            InventoryReservation.status == ReservationStatus.HELD,
            InventoryReservation.expires_at < now - STUCK_HOLD,
            SellerOrder.status.in_((SellerOrderStatus.CONFIRMED, SellerOrderStatus.READY)),
            # Paid parts are kept on purpose and reported by paid_orders_waiting.
            SellerOrder.paid_at.is_(None),
        )
    )
    if held:
        findings.append(
            Finding(
                key="orders.stuck_hold",
                severity="warning",
                summary=f"{held} part(s) kept stock past their fulfilment hold without being "
                "cancelled.",
                details={"count": held},
            )
        )
    return findings


def paid_orders_waiting(db: Session, now: datetime) -> list[Finding]:
    """Parts the buyer has paid for that cannot end on their own (D-086).

    A recorded direct payment stops the buyer's cancel, the overdue-fulfilment
    job and "returned", so the buyer's money is never left without a record.
    These parts wait for staff, who settle the money with the shop: the
    finding names the order codes, never the people."""
    overdue_hold = SellerOrder.id.in_(
        select(OrderItem.seller_order_id)
        .join(InventoryReservation, InventoryReservation.order_item_id == OrderItem.id)
        .where(
            InventoryReservation.status == ReservationStatus.HELD,
            InventoryReservation.expires_at <= now,
        )
    )
    failed_since = select(func.max(OrderStatusEvent.occurred_at)).where(
        OrderStatusEvent.seller_order_id == SellerOrder.id,
        OrderStatusEvent.to_status == SellerOrderStatus.DELIVERY_FAILED,
    )
    rules: Sequence[tuple[str, Any, str]] = (
        (
            "orders.paid_past_hold",
            and_(
                SellerOrder.paid_at.is_not(None),
                SellerOrder.status.in_((SellerOrderStatus.CONFIRMED, SellerOrderStatus.READY)),
                overdue_hold,
            ),
            "paid part(s) passed their fulfilment hold and were not cancelled, because the "
            "buyer paid: settle them with the shop",
        ),
        (
            "orders.paid_delivery_failed",
            and_(
                SellerOrder.paid_at.is_not(None),
                SellerOrder.status == SellerOrderStatus.DELIVERY_FAILED,
                failed_since.scalar_subquery() < now - PAID_DELIVERY_FAILED,
            ),
            "paid part(s) have waited a day after a failed handover; they cannot go back "
            "to the shop until staff settle the buyer's money",
        ),
    )
    findings = []
    for key, condition, words in rules:
        count, codes = _codes(db, condition)
        if count:
            findings.append(
                Finding(
                    key=key,
                    severity="warning",
                    summary=f"{count} {words} ({', '.join(codes)}).",
                    details={"count": count, "order_codes": codes},
                )
            )
    return findings


def digital_payments_waiting(db: Session, now: datetime) -> list[Finding]:
    """Digital parts whose buyer says they have paid, still not released
    (D-132). Such a part is never cancelled by itself, so staff hear of it:
    when the buyer's report has waited longer than staff promise to answer,
    and when nobody reported anything but the usual fulfilment days are over."""
    decide = timedelta(hours=settings_store.get_int(db, "orders.problem_decision_hours"))
    hold = timedelta(days=settings_store.get_int(db, "orders.fulfilment_hold_days"))
    reported = paying.waiting_for_staff()
    rules: Sequence[tuple[str, Any, str]] = (
        (
            "orders.digital_problem_overdue",
            and_(
                reported,
                SellerOrder.id.in_(
                    select(DigitalPayment.seller_order_id).where(paying.overdue(now, decide))
                ),
            ),
            "digital part(s) whose buyer paid and asked for help are past the time staff "
            "promised to look: settle them with the shop",
        ),
        (
            "orders.digital_paid_waiting",
            and_(
                SellerOrder.status == SellerOrderStatus.CONFIRMED,
                SellerOrder.paid_at.is_(None),
                ~reported,
                SellerOrder.id.in_(
                    select(PaymentClaim.seller_order_id).where(PaymentClaim.claimed_at < now - hold)
                ),
            ),
            "digital part(s) whose buyer said they paid have waited past the fulfilment days, "
            "neither released nor cancelled: ask the shop",
        ),
    )
    findings = []
    for key, condition, words in rules:
        count, codes = _codes(db, condition)
        if count:
            findings.append(
                Finding(
                    key=key,
                    severity="warning",
                    summary=f"{count} {words} ({', '.join(codes)}).",
                    details={"count": count, "order_codes": codes},
                )
            )
    return findings


def received_waiting(db: Session, now: datetime) -> list[Finding]:
    """Orders whose buyer says they got them although the shop says they did
    not (D-134), past the time staff have for a problem."""
    decide = timedelta(hours=settings_store.get_int(db, "orders.problem_decision_hours"))
    count, codes = _codes(
        db,
        and_(
            received.waiting_for_staff(),
            SellerOrder.id.in_(
                select(ReceivedQuestion.seller_order_id).where(
                    ReceivedQuestion.answered_at < now - decide
                )
            ),
        ),
    )
    if not count:
        return []
    return [
        Finding(
            key="orders.received_after_all_overdue",
            severity="warning",
            summary=f"{count} order(s) wait for a decision: the buyer got them, the shop says "
            f"otherwise ({', '.join(codes)}).",
            details={"count": count, "order_codes": codes},
        )
    ]


# PROVISIONAL (P-134-4, D-134): so long may somebody's request about their data
# wait before staff are told once more.
DATA_REQUEST_DAYS = 14


def data_requests_waiting(db: Session, now: datetime) -> list[Finding]:
    """People who asked MarkX about their data and have no answer (D-134)."""
    count = db.scalar(
        select(func.count())
        .select_from(DataRequest)
        .where(
            DataRequest.status == "open",
            DataRequest.created_at < now - timedelta(days=DATA_REQUEST_DAYS),
        )
    )
    if not count:
        return []
    return [
        Finding(
            key="accounts.data_requests_overdue",
            severity="warning",
            summary=f"{count} request(s) about people's data have waited more than "
            f"{DATA_REQUEST_DAYS} days.",
            details={"count": count},
        )
    ]


# PROVISIONAL (P-137-4): an owner who took a Telegram account off waits this long
# for the email with the link that calls it back, before staff are told.
REMOVAL_EMAIL_HOURS = 3


def telegram_removals_stuck(db: Session, now: datetime) -> list[Finding]:
    """Taking a Telegram account off begins its seven days only when the email
    that can call it back has gone out (D-135). When it cannot, the owner waits
    for something that never comes (D-137)."""
    count, first = db.execute(
        select(func.count(), func.min(TelegramRemoval.started_at))
        .select_from(TelegramRemoval)
        .join(User, User.id == TelegramRemoval.user_id)
        .where(
            TelegramRemoval.status == RemovalStatus.WAITING,
            TelegramRemoval.route == RemovalRoute.EMAIL,
            TelegramRemoval.link_sent_at.is_(None),
            TelegramRemoval.started_at < now - timedelta(hours=REMOVAL_EMAIL_HOURS),
            # A blocked account waits for another reason.
            User.status == UserStatus.ACTIVE,
        )
    ).one()
    if not count:
        return []
    return [
        Finding(
            key="accounts.telegram_removals_stuck",
            severity="warning",
            summary=f"Taking a Telegram account off is stuck for {count} account(s): the email "
            f"with the link that calls it back could not go out for more than "
            f"{REMOVAL_EMAIL_HOURS} hours, and nothing is final before it does. Look at "
            "“Account recovery” in the staff area, and at the server's email settings.",
            details={"count": count, "since": first.isoformat() if first else None},
        )
    ]


def stalled_deliveries(db: Session, now: datetime) -> list[Finding]:
    """Parts on the road, or after a failed handover, past their time limit
    with nobody moving them on (M6, D-099; `orders.stalled`).

    The system never ends such a part or releases its stock: the goods are
    with a rider, the buyer or somewhere unknown. Staff follow it up with the
    shop by order code. A paid part after a failed handover is left out: it is
    reported a day after the failure by `paid_orders_waiting` (D-086)."""
    rules: Sequence[tuple[str, Any, str]] = (
        (
            "orders.stalled_on_the_road",
            stalled.stalled_on_the_road(db, now),
            "part(s) have been out for delivery past their time limit and their promised "
            "delivery time, with no handover and no failure recorded: follow them up with "
            "the shop. Their stock stays held",
        ),
        (
            "orders.stalled_after_failed_handover",
            and_(stalled.stalled_after_failed_handover(db, now), SellerOrder.paid_at.is_(None)),
            "part(s) have waited past their time limit after a failed handover, neither "
            "sent again nor returned: follow them up with the shop. Their stock stays held",
        ),
    )
    findings = []
    for key, condition, words in rules:
        count, codes = _codes(db, condition)
        if count:
            findings.append(
                Finding(
                    key=key,
                    severity="warning",
                    summary=f"{count} {words} ({', '.join(codes)}).",
                    details={"count": count, "order_codes": codes},
                )
            )
    return findings


def overdue_problems(db: Session, now: datetime) -> list[Finding]:
    """Reported problems past the time staff promised a decision (D.17, AD-09)."""
    count, codes = (
        int(
            db.scalar(
                select(func.count())
                .select_from(DisputeCase)
                .where(DisputeCase.stage == CaseStage.STAFF, DisputeCase.decision_due_at < now)
            )
            or 0
        ),
        list(
            db.scalars(
                select(Order.code)
                .join(SellerOrder, SellerOrder.order_id == Order.id)
                .join(DisputeCase, DisputeCase.seller_order_id == SellerOrder.id)
                .where(DisputeCase.stage == CaseStage.STAFF, DisputeCase.decision_due_at < now)
                .order_by(DisputeCase.decision_due_at)
                .limit(SAMPLE)
            )
        ),
    )
    if not count:
        return []
    return [
        Finding(
            key="problems.overdue",
            severity="warning",
            summary=f"{count} reported problem(s) are past their decision time "
            f"({', '.join(codes)}).",
            details={"count": count, "order_codes": codes},
        )
    ]


def sms_budget(db: Session, now: datetime) -> list[Finding]:
    """Unusual SMS spending (F.12): most of today's budget is gone."""
    budget = settings_store.get_int(db, "auth.sms_daily_budget")
    if budget <= 0:
        return []
    sent = ratelimit.current("sms:daily", timedelta(days=1), now=now)
    if sent >= budget:
        severity, words = "critical", "spent: no more login codes go out today"
    elif sent >= budget * SMS_WARNING_SHARE:
        severity, words = "warning", "nearly spent"
    else:
        return []
    return [
        Finding(
            key="sms.budget",
            severity=severity,
            summary=f"The daily SMS budget is {words} ({sent} of {budget}).",
            details={"sent": sent, "budget": budget},
        )
    ]


WEBSITE_HUNG = "website:hung"
# PROVISIONAL (P-211-2): once is an accident, and a new process takes its place by itself (D-206).
WEBSITE_HUNG_AGAIN, WEBSITE_HUNG_OFTEN = 3, 10


def website_hangs(db: Session, now: datetime) -> list[Finding]:
    """A process of the website stopped answering, again and again (D-211): each time some pages did
    not open for up to a minute. The website tells it itself (`POST /website/hung`)."""
    times = ratelimit.in_any_day(WEBSITE_HUNG, now=now)
    if times < WEBSITE_HUNG_AGAIN:
        return []
    return [
        Finding(
            key="website.hangs",
            severity="critical" if times >= WEBSITE_HUNG_OFTEN else "warning",
            summary=f"The website stopped answering {times} times in the last 24 hours and was started "
            "anew each time. A page may run without an end, or the server may be too small.",
            details={"times": times},
        )
    ]


def staff_sign_in_failures(db: Session, now: datetime) -> list[Finding]:
    """Many failed sign-ins on one staff account within an hour, from any
    addresses together (D-101, audit M3). Since a lock holds only for the
    address the failures came from (P-101-4), a guess spread over many
    addresses is reported here instead (P-101-5). Names the account by its
    staff id only, never a phone number."""
    threshold = settings_store.get_int(db, "auth.staff_failure_alert_per_hour")
    rows = db.execute(
        select(AuditLog.target_id, func.count())
        .where(
            AuditLog.action == "staff.sign_in_failed",
            AuditLog.occurred_at >= now - timedelta(hours=1),
        )
        .group_by(AuditLog.target_id)
        .having(func.count() >= threshold)
        .order_by(AuditLog.target_id)
    ).all()
    if not rows:
        return []
    return [
        Finding(
            key="staff.sign_in_failures",
            severity="warning",
            summary=(
                f"{len(rows)} staff account(s) had at least {threshold} failed sign-ins in the "
                "last hour. Someone may be guessing a staff password; check with the person."
            ),
            details={"staff_member_ids": [r[0] for r in rows], "counts": [r[1] for r in rows]},
        )
    ]


# Without delivery reports (no webhook yet, D-089) a provider's "accepted" is
# the last word MarkX gets, so it counts as final. When delivery reports
# exist, add ACCEPTED here: a message then waits for its report.
AWAITING_FINAL = (SmsStatus.PENDING.value, SmsStatus.UNKNOWN.value)
SMS_NOT_CONFIRMED = (
    SmsStatus.FAILED.value,
    SmsStatus.UNKNOWN.value,
    SmsStatus.UNDELIVERED.value,
)
# An unfinished message is reported for a day; after that nothing more can be
# learnt about it without the provider, and the alert closes on its own.
SMS_UNFINISHED_LOOKBACK = timedelta(days=1)


def sms_failures(db: Session, now: datetime) -> list[Finding]:
    """The share of the last hour's SMS that failed or went unconfirmed
    (D-089): the provider is down, the key is wrong, or sending is blocked."""
    attempted, not_confirmed = db.execute(
        select(
            func.count(),
            func.count().filter(SmsMessage.status.in_(SMS_NOT_CONFIRMED)),
        ).where(
            SmsMessage.created_at >= now - timedelta(hours=1),
            SmsMessage.created_at <= now,
            SmsMessage.status != SmsStatus.PENDING.value,
        )
    ).one()
    minimum = settings_store.get_int(db, "sms.failure_alert_min_messages")
    percent = settings_store.get_int(db, "sms.failure_alert_percent")
    if attempted < minimum or not_confirmed * 100 < percent * attempted:
        return []
    by_error = dict(
        db.execute(
            select(SmsMessage.error_code, func.count())
            .where(
                SmsMessage.created_at >= now - timedelta(hours=1),
                SmsMessage.created_at <= now,
                SmsMessage.status.in_(SMS_NOT_CONFIRMED),
            )
            .group_by(SmsMessage.error_code)
            .order_by(SmsMessage.error_code)
        ).all()
    )
    share = round(not_confirmed * 100 / attempted)
    return [
        Finding(
            key="sms.failures",
            severity="critical",
            summary=f"{not_confirmed} of the last hour's {attempted} SMS ({share}%) failed or "
            "were not confirmed: people may not be receiving their sign-in codes.",
            details={
                "attempted": attempted,
                "not_confirmed": not_confirmed,
                "percent": share,
                "by_error": {str(code): count for code, count in by_error.items()},
            },
        )
    ]


def sms_unfinished(db: Session, now: datetime) -> list[Finding]:
    """SMS with no final status after the configured minutes (D-089): the
    API stopped while sending, or the provider never answered clearly."""
    minutes = settings_store.get_int(db, "sms.unfinished_alert_minutes")
    rows = db.execute(
        select(SmsMessage.status, func.count())
        .where(
            SmsMessage.status.in_(AWAITING_FINAL),
            SmsMessage.created_at < now - timedelta(minutes=minutes),
            SmsMessage.created_at >= now - SMS_UNFINISHED_LOOKBACK,
        )
        .group_by(SmsMessage.status)
        .order_by(SmsMessage.status)
    ).all()
    if not rows:
        return []
    by_status = dict(rows)
    total = sum(by_status.values())
    return [
        Finding(
            key="sms.unfinished",
            severity="warning",
            summary=f"{total} SMS from the last day have had no final status for more than "
            f"{minutes} minutes ({', '.join(f'{s}: {c}' for s, c in by_status.items())}).",
            details={"by_status": by_status, "minutes": minutes},
        )
    ]


# -- email (D-122) ------------------------------------------------------------------------

# PROVISIONAL (P-122-13): so many emails that did not go out, with none that
# did in between, are reported; what no waiting mends is at the first one.
EMAIL_FAILURES_ALERT = 3
_EMAIL_AT_ONCE = named(
    {
        email.EmailErrorCode.AUTH_FAILED: (
            "The mail server does not accept [[brand]]'s mailbox or its app password: no email goes "
            "out. Make a new app password and put it in the server's secret settings "
            "(docs/DEPLOYMENT.md, Email)."
        ),
        email.EmailErrorCode.SIGN_IN_NOT_OFFERED: (
            "The mail server offers no signing in with a password: no email goes out. Check the "
            "server and the port in the server's secret settings (docs/DEPLOYMENT.md, Email)."
        ),
        email.EmailErrorCode.RATE_LIMITED: (
            "[[brand]]'s mailbox has sent as much as its provider allows: no email goes out until that "
            "is over, up to a day. Is the mailbox used for anything else?"
        ),
    }
)


def email_budget(db: Session, now: datetime) -> list[Finding]:
    """Most of the emails MarkX may send in 24 hours are used: of all of them
    (P-122-1), or of those that confirm an address (P-122-2)."""
    part = email.parts(db)
    total, confirmations, notices = part.total, part.confirmations, min(part.total, part.notices)
    used = email.counted(db, now)
    findings: list[Finding] = []
    for key, sent, limit, what, used_up in (
        (
            "email.budget", used.total, total, f"emails {BRAND} may send in 24 hours",
            "nobody gets an email until some hours have passed",
        ),
        (
            "email.confirmations", used.confirmations, confirmations,
            f"emails that confirm an address which {BRAND} may send in 24 hours",
            "new accounts get none until some hours have passed. “Forgot password?” still works",
        ),
        (
            "email.notices", used.notices, notices,
            f"emails about changes on an account which {BRAND} may send in 24 hours",
            f"people are told of such changes in {BRAND} and in Telegram only until some hours "
            "have passed",
        ),
    ):  # fmt: skip
        if limit <= 0 or sent < limit * SMS_WARNING_SHARE:
            continue
        severity, words = (
            ("critical", f"used up: {used_up}") if sent >= limit else ("warning", "nearly used up")
        )
        findings.append(
            Finding(
                key=key,
                severity=severity,
                summary=f"The {what} are {words} ({sent} of {limit}).",
                details={"sent": sent, "limit": limit},
            )
        )
    return findings + _order_news(used.orders, part)


def _order_news(sent: int, part: email.Parts) -> list[Finding]:
    """News of orders by email (D-166): first all but a shop's new orders stop, then these too."""
    if part.orders <= 0 or sent < part.other_order_news:
        return []
    severity, words = (
        (
            "critical",
            "used up. Until some hours have passed whoever has no Telegram reads of an order only "
            f"in {BRAND}. Call the shops that have a new order",
        )
        if sent >= part.orders
        else (
            "warning",
            "used but for what is kept for the shops' new orders. Until some hours have passed "
            f"buyers without Telegram read of their orders only in {BRAND}",
        )
    )
    return [
        Finding(
            key="email.order_news",
            severity=severity,
            summary=f"The emails with news of orders which {BRAND} may send in 24 hours are "
            f"{words} ({sent} of {part.orders}).",
            details={"sent": sent, "limit": part.orders},
        )
    ]


def email_genuine(db: Session, now: datetime) -> list[Finding]:
    """MarkX sends from its own domain, and a line that shows the email to be genuine is missing
    there (D-197): inboxes take such emails for spam or refuse them."""
    seen = genuine.now()
    if seen is None or not seen.missing:
        return []
    return [
        Finding(
            key="email.not_genuine",
            severity="warning",
            summary=f"The domain does not show yet that {BRAND}'s emails are genuine, and many inboxes "
            "take them for spam. Missing at the domain: "
            + "; ".join(seen.missing)
            + " (docs/runbooks/the-domain.md).",
            details={"missing": list(seen.missing)},
        )
    ]


def email_failures(db: Session, now: datetime) -> list[Finding]:
    """Emails do not go out (D-122). Decided by everything since the last one
    that did, however long ago: it closes with the next email that goes out
    (or when email is switched off), and never because nobody asked for one.
    `python -m markx.ops.email_test` sends one."""
    if not get_config().email_on:
        return []
    not_sent = email.not_sent_since_the_last(db, now)
    failed = {
        str(code): (int(attempts), int(addresses))
        for code, attempts, addresses in db.execute(
            select(
                EmailRecord.error_code, func.count(), func.count(distinct(EmailRecord.email_ref))
            )
            .where(*not_sent)
            .group_by(EmailRecord.error_code)
        ).all()
    }
    # The newest of the reasons that no waiting mends, if there is one.
    at_once = db.scalar(
        select(EmailRecord.error_code)
        .where(*not_sent, EmailRecord.error_code.in_([code.value for code in _EMAIL_AT_ONCE]))
        .order_by(EmailRecord.completed_at.desc(), EmailRecord.id.desc())
        .limit(1)
    )
    # A server that takes nothing counts at every try. Other failures may be
    # about one address: they count once for each address.
    signs = sum(
        attempts if code in email.TROUBLE_VALUES else addresses
        for code, (attempts, addresses) in failed.items()
    )
    if at_once is not None:
        summary = _EMAIL_AT_ONCE[email.EmailErrorCode(at_once)]
    elif signs >= EMAIL_FAILURES_ALERT:
        summary = "Emails do not go out: people are not getting their links by email."
    else:
        return []
    return [
        Finding(
            key="email.failures",
            severity="critical",
            summary=summary,
            details={
                "not_sent": {code: attempts for code, (attempts, _) in sorted(failed.items())}
            },
        )
    ]


# -- notifications (D-092) ---------------------------------------------------------------

# Must match markx.notifications.delivery.SMS_BUDGET_BUCKET (a test checks).
NOTIFICATION_SMS_BUCKET = "sms:notification:daily"
NOT_DELIVERED = (DeliveryStatus.FAILED.value, DeliveryStatus.UNKNOWN.value)
UNAVAILABLE_LOOKBACK = timedelta(days=1)


def notification_sms_budget(db: Session, now: datetime) -> list[Finding]:
    """The notification SMS budget, its own and never the sign-in codes'
    (D-092): most of today's is gone, or all of it."""
    budget = settings_store.get_int(db, "notifications.sms_daily_budget")
    sent = ratelimit.current(NOTIFICATION_SMS_BUCKET, timedelta(days=1), now=now)
    if sent == 0:
        return []
    if sent >= budget:
        severity, words = "critical", "spent: no more order alerts go out by SMS today"
    elif sent >= budget * SMS_WARNING_SHARE:
        severity, words = "warning", "nearly spent"
    else:
        return []
    return [
        Finding(
            key="notifications.sms_budget",
            severity=severity,
            summary=f"The daily notification SMS budget is {words} ({sent} of {budget}). "
            "Sign-in codes have their own budget and are not affected.",
            details={"sent": sent, "budget": budget},
        )
    ]


def notification_delivery_failures(db: Session, now: datetime) -> list[Finding]:
    """Notifications that failed, or may not have arrived, on an outside
    channel in the last hour (D-092): a provider is down, a key is wrong, or
    a worker keeps dying mid-send."""
    rows = db.execute(
        select(NotificationDelivery.channel, NotificationDelivery.reason, func.count())
        .where(
            NotificationDelivery.status.in_(NOT_DELIVERED),
            # Somebody took the browser off their phone (D-203): no fault, and another way goes on.
            or_(
                NotificationDelivery.reason.is_(None),
                NotificationDelivery.reason != PhoneErrorCode.GONE.value,
            ),
            NotificationDelivery.completed_at >= now - timedelta(hours=1),
            NotificationDelivery.completed_at <= now,
        )
        .group_by(NotificationDelivery.channel, NotificationDelivery.reason)
        .order_by(NotificationDelivery.channel, NotificationDelivery.reason)
    ).all()
    total = sum(count for _, _, count in rows)
    if total < settings_store.get_int(db, "notifications.failure_alert_min"):
        return []
    by_reason = {f"{channel}:{reason}": count for channel, reason, count in rows}
    return [
        Finding(
            key="notifications.delivery_failures",
            severity="critical",
            summary=f"{total} notification(s) failed or may not have arrived outside the app in "
            f"the last hour ({', '.join(f'{k}: {v}' for k, v in by_reason.items())}). "
            "The in-app messages are there; sellers may be missing order alerts.",
            details={"total": total, "by_reason": by_reason},
        )
    ]


def notification_channel_unavailable(db: Session, now: datetime) -> list[Finding]:
    """Notifications that would have gone out but had no provider (D-092): a
    person linked Telegram and no Telegram provider is configured."""
    rows = db.execute(
        select(NotificationDelivery.channel, func.count())
        .where(
            NotificationDelivery.status == DeliveryStatus.UNAVAILABLE.value,
            NotificationDelivery.completed_at >= now - UNAVAILABLE_LOOKBACK,
            NotificationDelivery.completed_at <= now,
        )
        .group_by(NotificationDelivery.channel)
        .order_by(NotificationDelivery.channel)
    ).all()
    if not rows:
        return []
    by_channel = dict(rows)
    total = sum(by_channel.values())
    return [
        Finding(
            key="notifications.channel_unavailable",
            severity="warning",
            summary=f"{total} notification(s) in the last day could not leave the app because "
            f"no provider is configured ({', '.join(f'{c}: {n}' for c, n in by_channel.items())}"
            "). They are in the in-app list; news of an order also went by email to whoever has "
            "confirmed an address, while this server sends email.",
            details={"by_channel": by_channel},
        )
    ]


def stale_notification_deliveries(db: Session, now: datetime) -> list[Finding]:
    """Deliveries left half-done (D-092): `sending` or `retrying` for longer
    than `notifications.stale_alert_minutes`. A worker died mid-send, or the
    outbox is not draining. An email that waits its turn is neither: the mail
    server makes it wait up to two hours, and has an alert of its own (D-166). Nor is news for
    Telegram that is tried on for a day and waits its turn (D-170); that one ends by itself."""
    minutes = settings_store.get_int(db, "notifications.stale_alert_minutes")
    rows = db.execute(
        select(NotificationDelivery.channel, NotificationDelivery.status, func.count())
        .join(Notification, Notification.id == NotificationDelivery.notification_id)
        .where(
            NotificationDelivery.status.in_(
                (DeliveryStatus.SENDING.value, DeliveryStatus.RETRYING.value)
            ),
            NotificationDelivery.updated_at < now - timedelta(minutes=minutes),
            or_(
                NotificationDelivery.channel != DeliveryChannel.EMAIL.value,
                NotificationDelivery.status == DeliveryStatus.SENDING.value,
            ),
            or_(
                NotificationDelivery.channel != DeliveryChannel.TELEGRAM.value,
                NotificationDelivery.status == DeliveryStatus.SENDING.value,
                NotificationDelivery.attempts < delivery.MAX_DELIVERY_ATTEMPTS,
                Notification.created_at < now - delivery.TRY_ON_FOR - timedelta(minutes=minutes),
            ),
        )
        .group_by(NotificationDelivery.channel, NotificationDelivery.status)
        .order_by(NotificationDelivery.channel, NotificationDelivery.status)
    ).all()
    if not rows:
        return []
    by_state = {f"{channel}:{status}": count for channel, status, count in rows}
    total = sum(by_state.values())
    return [
        Finding(
            key="notifications.stale",
            severity="warning",
            summary=f"{total} notification(s) have been half-sent for more than {minutes} "
            f"minutes ({', '.join(f'{k}: {v}' for k, v in by_state.items())}).",
            details={"by_state": by_state, "minutes": minutes},
        )
    ]


def stuck_images(db: Session, now: datetime) -> list[Finding]:
    count = db.scalar(
        select(func.count())
        .select_from(ProductImage)
        .where(
            ProductImage.status == ImageStatus.PROCESSING,
            ProductImage.created_at < now - IMAGE_STUCK,
        )
    )
    if not count:
        return []
    return [
        Finding(
            key="images.stuck",
            severity="warning",
            summary=f"{count} picture(s) have been processing for more than 30 minutes.",
            details={"count": count},
        )
    ]


def held_reviews(db: Session, now: datetime) -> list[Finding]:
    """Reviews a pattern check held, waiting more than two days for staff
    (AD-12): a buyer is waiting to see their review appear (D-066)."""
    count = db.scalar(
        select(func.count())
        .select_from(Review)
        .where(
            Review.moderation_status == ReviewStatus.HELD,
            Review.created_at < now - timedelta(days=2),
        )
    )
    if not count:
        return []
    return [
        Finding(
            key="reviews.held",
            severity="warning",
            summary=f"{count} held review(s) have waited more than two days for staff.",
            details={"count": count},
        )
    ]


def waiting_reports(db: Session, now: datetime) -> list[Finding]:
    """Reports on listings, stores or reviews open for more than two days
    (AD-16): something buyers flagged is still up, unexamined (D-067)."""
    count, targets = db.execute(
        select(
            func.count(),
            func.count(func.distinct(func.concat(Report.target_type, ":", Report.target_id))),
        ).where(Report.status == ReportStatus.OPEN, Report.created_at < now - timedelta(days=2))
    ).one()
    if not count:
        return []
    return [
        Finding(
            key="reports.waiting",
            severity="warning",
            summary=f"{count} report(s) on {targets} listing(s), store(s) or review(s) have "
            "waited more than two days for staff.",
            details={"count": count, "targets": targets},
        )
    ]


# A one-pixel PNG the watch writes to the private bucket and then asks for
# without credentials (D-090). It holds nothing; its key says what it is for.
PRIVACY_CANARY_KEY = "ops/privacy-canary.png"
PRIVACY_CANARY = bytes.fromhex(
    "89504e470d0a1a0a0000000d49484452000000010000000108000000003a7e9b55"
    "0000000a4944415478da6360000000020001e527defc0000000049454e44ae426082"
)


def file_storage(db: Session, now: datetime) -> list[Finding]:
    """Both buckets answer with MarkX's keys, and the private one refuses a
    reader without credentials (F.6, G.11; D-090). Nothing to check when the
    files are on a laptop's disk."""
    if get_config().file_storage_provider == "local":
        return []
    findings: list[Finding] = []
    private, public = get_private_storage(), get_public_storage()
    reachable: dict[str, bool] = {}
    for store in (private, public):
        assert isinstance(store, S3ObjectStore | GCSObjectStore)
        try:
            store.check_reachable()
            reachable[store.name] = True
        except StorageUnavailable as exc:
            reachable[store.name] = False
            findings.append(_unreachable(store.name, exc.reason))
    if reachable["private"]:
        assert isinstance(private, S3ObjectStore | GCSObjectStore)
        try:
            private.put(PRIVACY_CANARY_KEY, PRIVACY_CANARY, "image/png")
            exposed = private.readable_without_credentials(PRIVACY_CANARY_KEY)
        except StorageUnavailable as exc:
            findings.append(_unreachable("private", exc.reason))
        else:
            if exposed:
                findings.append(
                    Finding(
                        key="storage.private_bucket_public",
                        severity="critical",
                        summary="The private file store answers readers without credentials: "
                        "sellers' identity documents may be public. Make the bucket private now.",
                        details={"store": "private"},
                    )
                )
    return findings


def _unreachable(store: str, reason: str) -> Finding:
    return Finding(
        key=f"storage.unreachable:{store}",
        severity="critical",
        summary=f"The {store} file store cannot be used ({reason}): uploads, documents "
        "and pictures fail until it answers.",
        details={"store": store, "reason": reason},
    )


# -- the site's certificate (D-103) -------------------------------------------------------
#
# Renewal runs on the host (deploy.sh certificate renew, on a timer); this is
# the safety net that does not trust it: whatever renews the certificate, or
# fails to, the watch reads the date the proxy's certificate really expires.

TLS_CRITICAL_DAYS = 7


def tls_certificate(db: Session, now: datetime) -> list[Finding]:
    """The site's certificate has expired, expires within
    `tls_certificate_warn_days` (critical in the last week), or cannot be
    read. Nothing to check where no certificate file is configured."""
    config = get_config()
    path = config.tls_certificate_file
    if path is None:
        return []
    found = _one_certificate(path, "tls.certificate", "The site's certificate", now)
    # D-197: at its own domain the site has a second one, for the address before: every old link
    # leads over it, and so does the way back.
    second = path.parent / "other" / path.name
    if own_name(urlsplit(config.public_origin).hostname) and second.exists():
        found += _one_certificate(
            second, "tls.other_certificate", "The certificate of the address before", now
        )
    return found


def _one_certificate(path: Path, key: str, which: str, now: datetime) -> list[Finding]:
    config = get_config()
    try:
        # The first certificate of fullchain.pem is the site's own.
        certificate = x509.load_pem_x509_certificate(path.read_bytes())
    except (OSError, ValueError) as exc:
        return [
            Finding(
                key=f"{key}_unreadable",
                severity="critical",
                summary=f"{which} cannot be read, so its expiry cannot be "
                "watched. Check MARKX_TLS_DIR (docs/runbooks/tls-certificates.md).",
                details={"reason": type(exc).__name__},
            )
        ]
    expires = certificate.not_valid_after_utc
    left = expires - now
    facts = {"expires_at": expires.isoformat(), "days_left": int(left.total_seconds() // 86400)}
    if left <= timedelta(0):
        return [
            Finding(
                key=f"{key}_expiring",
                severity="critical",
                summary=f"{which} EXPIRED on {expires:%Y-%m-%d %H:%M} UTC: "
                "browsers refuse the site. Renew it now (docs/runbooks/tls-certificates.md).",
                details=facts,
            )
        ]
    if left > timedelta(days=config.tls_certificate_warn_days):
        return []
    critical = left <= timedelta(days=TLS_CRITICAL_DAYS)
    return [
        Finding(
            key=f"{key}_expiring",
            severity="critical" if critical else "warning",
            summary=f"{which} expires on {expires:%Y-%m-%d} "
            f"({facts['days_left']} day(s) left) and has not been renewed. Renew it "
            "(docs/runbooks/tls-certificates.md).",
            details=facts,
        )
    ]


# -- backups (D-094) ----------------------------------------------------------------------
#
# The backup service records every attempt in `backup_runs`; these checks turn
# that record into alerts. An alert GENERATED here reaches a person only
# through the alert channel: the founder's Telegram group once
# MARKX_TELEGRAM_BOT_TOKEN and MARKX_ALERT_TELEGRAM_CHAT_ID are set, and the
# log otherwise (markx/ops/alerts.py). A log line is not a person told.


def _last_run(db: Session, kind: str, *statuses: str) -> BackupRun | None:
    query = select(BackupRun).where(BackupRun.kind == kind)
    if statuses:
        query = query.where(BackupRun.status.in_(statuses))
    return db.scalar(query.order_by(BackupRun.started_at.desc()).limit(1))


def _run_facts(run: BackupRun) -> dict[str, Any]:
    return {
        "backup_id": run.backup_id,
        "status": run.status,
        "started_at": run.started_at.isoformat(),
        "destination": run.destination,
        "offsite": run.offsite,
        "error_code": run.error_code,
        "database_bytes": run.database_bytes,
        "object_count": run.object_count,
        "object_bytes": run.object_bytes,
    }


def backups(db: Session, now: datetime) -> list[Finding]:
    """The last backup failed or was incomplete; or no verified off-server
    backup is recent enough (including: none has ever been made)."""
    config = get_config()
    if not config.backup_watched:
        return []
    findings: list[Finding] = []
    last = _last_run(db, "backup", "succeeded", "incomplete", "failed", "abandoned")
    if last is not None and last.status in ("failed", "abandoned"):
        findings.append(
            Finding(
                key="backup.failed",
                severity="critical",
                summary=f"The last backup attempt failed ({last.error_code}); the previous "
                "verified backup is kept. See the backup service's log.",
                details=_run_facts(last),
            )
        )
    if last is not None and last.status == "incomplete":
        findings.append(
            Finding(
                key="backup.incomplete",
                severity="critical",
                summary="The last backup set is incomplete: files the database refers to "
                "were missing from storage. A restore refuses it by default.",
                details={**_run_facts(last), "details": last.details},
            )
        )
    good = db.scalar(
        select(BackupRun)
        .where(
            BackupRun.kind == "backup",
            BackupRun.status == "succeeded",
            BackupRun.verified.is_(True),
            BackupRun.offsite.is_(True),
        )
        .order_by(BackupRun.finished_at.desc())
        .limit(1)
    )
    limit = timedelta(hours=config.backup_max_age_hours)
    if good is None or good.finished_at is None:
        findings.append(
            Finding(
                key="backup.stale",
                severity="critical",
                summary="No verified off-server backup exists. Losing this server would lose "
                "the data.",
                details={"max_age_hours": config.backup_max_age_hours},
            )
        )
    elif now - good.finished_at > limit:
        hours = (now - good.finished_at).total_seconds() / 3600
        findings.append(
            Finding(
                key="backup.stale",
                severity="critical",
                summary=f"The newest verified off-server backup is {hours:.0f} hours old "
                f"(the limit is {config.backup_max_age_hours}).",
                details={**_run_facts(good), "age_hours": round(hours, 1)},
            )
        )
    return findings


def restore_drills(db: Session, now: datetime) -> list[Finding]:
    """The last restore drill failed, or none passed recently (F.13: monthly)."""
    config = get_config()
    if not config.backup_watched:
        return []
    findings: list[Finding] = []
    last = _last_run(db, "drill", "succeeded", "failed", "abandoned")
    if last is not None and last.status != "succeeded":
        findings.append(
            Finding(
                key="backup.drill_failed",
                severity="critical",
                summary="The last restore drill failed: a backup may not be recoverable. "
                f"({(last.error_summary or last.error_code or '')[:120]})",
                details=_run_facts(last),
            )
        )
    passed = _last_run(db, "drill", "succeeded")
    limit = timedelta(days=config.restore_drill_max_age_days)
    last_passed = passed.finished_at if passed is not None else None
    if last_passed is None or now - last_passed > limit:
        days = config.restore_drill_max_age_days
        findings.append(
            Finding(
                key="backup.drill_overdue",
                severity="warning",
                summary=f"No restore drill has passed in the last {days} days "
                "(docs/runbooks/backup-and-restore.md, the monthly drill).",
                details={"last_passed": last_passed.isoformat() if last_passed else None},
            )
        )
    return findings


# PROVISIONAL (P-138-2): the weekly check of the sets (BK-11) runs at night; this long
# after the last one that ended well, staff are told that none has.
WEEKLY_CHECK_DAYS = 10


def backup_weekly_check(db: Session, now: datetime) -> list[Finding]:
    """The weekly check read a damaged set, could not tell, broke off, or has not
    ended well for too long (BK-11, D-138). It is tried again every night until it
    does."""
    if not get_config().backup_watched:
        return []
    findings: list[Finding] = []
    ended = _last_run(db, "verify", "succeeded", "incomplete", "failed", "abandoned")
    # What a later check that could not read the sets says about them: nothing.
    read = db.scalar(
        select(BackupRun)
        .where(
            BackupRun.kind == "verify",
            or_(
                BackupRun.status.in_(("succeeded", "incomplete")),
                BackupRun.error_code.in_(("a_set_is_damaged", "a_piece_of_the_minutes_is_missing")),
            ),
        )
        .order_by(BackupRun.started_at.desc())
        .limit(1)
    )
    if read is not None and read.error_code == "a_piece_of_the_minutes_is_missing":
        # A newer whole copy was taken behind each hole: only the minutes between them are gone.
        problems = ((read.details or {}).get("minutes") or {}).get("problems") or [""]
        mended = all(str(one).endswith(MENDED) for one in problems)
        findings.append(
            Finding(
                key="backup.minutes_damaged",
                severity="warning" if mended else "critical",
                summary="Not every minute of the last week could be brought back: the weekly check "
                f"misses pieces, or found one changed ({(read.error_summary or '')[:160]}). "
                + ("Everything since the newest whole copy is there. " if mended else "")
                + "docs/runbooks/backup-and-restore.md, 'The last minutes'.",
                details={**_run_facts(read), "minutes": (read.details or {}).get("minutes")},
            )
        )
    elif read is not None and read.status == "failed":
        findings.append(
            Finding(
                key="backup.set_damaged",
                severity="critical",
                summary="A backup set at the backup place is damaged: the weekly check read "
                f"it and its bytes are not the ones that were written "
                f"({(read.error_summary or '')[:160]}). Another set may still be good: "
                "docs/runbooks/backup-and-restore.md, 'The weekly check'.",
                details={**_run_facts(read), "sets": (read.details or {}).get("sets")},
            )
        )
    if read is not None and read.status == "incomplete":
        findings.append(
            Finding(
                key="backup.check_in_doubt",
                severity="warning",
                summary="The weekly check read the backup sets completely, but this server "
                "has nothing to compare some files with. A drill on a separate machine tells "
                "(docs/runbooks/backup-and-restore.md, 'The weekly check').",
                details={**_run_facts(read), "sets": (read.details or {}).get("sets")},
            )
        )
    if ended is not None and ended is not read:
        findings.append(
            Finding(
                key="backup.check_failed",
                severity="warning",
                summary=f"The weekly check of the backup sets did not end ({ended.error_code}); "
                "it is tried again every night. See the backup service's log.",
                details=_run_facts(ended),
            )
        )
    good = _last_run(db, "verify", "succeeded")
    since = good.started_at if good is not None else _first_checked_backup(db)
    if since is not None and now - since > timedelta(days=WEEKLY_CHECK_DAYS):
        findings.append(
            Finding(
                key="backup.check_overdue",
                severity="warning",
                summary=f"No weekly check of the backup sets has ended well for "
                f"{(now - since).days} days (docs/runbooks/backup-and-restore.md).",
                details={"last": good.started_at.isoformat() if good is not None else None},
            )
        )
    return findings


# The founder's own number (D-198): so long nothing of the last minutes has arrived.
MINUTES_LATE = timedelta(minutes=15)
# PROVISIONAL (P-198-4): a missing piece is mended with a whole copy of the database, which is
# tried every half hour; after this long it is no small thing any more.
MINUTES_GAP_CRITICAL = timedelta(hours=2)
MINUTES_BASE_DAYS = 3


def backup_minutes(db: Session, now: datetime) -> list[Finding]:
    """The last minutes do not leave this server (D-198), or a piece of them is missing."""
    if not get_config().minutes_watched:
        return []
    row = db.get(BackupMinutes, 1)
    since = max(filter(None, (row.began_at, row.last_arrived_at))) if row is not None else None
    findings: list[Finding] = []
    guide = "docs/runbooks/backup-and-restore.md, 'The last minutes'"
    if row is None or since is None or now - since > MINUTES_LATE:
        long = f"for {int((now - since).total_seconds() // 60)} minutes" if since else "yet"
        waits = f" {row.waiting} piece(s) wait on this server." if row and row.waiting else ""
        findings.append(
            Finding(
                key="backup.minutes_late",
                severity="critical",
                summary=f"The newest orders are only on this server: nothing of the database has "
                f"arrived at the backups' store {long}.{waits} The backup service goes on trying "
                f"({guide}).",
                details={
                    "last": since.isoformat() if since else None,
                    "waiting": row.waiting if row else None,
                    "error_code": row.error_code if row else None,
                },
            )
        )
    if row is not None and row.gap_since is not None:
        long_ago = now - row.gap_since > MINUTES_GAP_CRITICAL
        findings.append(
            Finding(
                key="backup.minutes_gap",
                severity="critical" if long_ago else "warning",
                summary=f"A piece of the last minutes is missing since {row.gap_since:%Y-%m-%d %H:%M} "
                "UTC. The backup service takes a whole copy of the database, from which it goes on "
                f"({guide}).",
                details={"since": row.gap_since.isoformat(), "error_code": row.error_code},
            )
        )
    if row is not None and row.base_at is None and now - row.began_at > MINUTES_GAP_CRITICAL:
        why = f" The last try: {row.base_error_code}." if row.base_error_code else ""
        findings.append(
            Finding(
                key="backup.minutes_no_base",
                severity="critical",
                summary="No whole copy of the database has ever arrived at the backups' store. Without one "
                f"the last minutes that are sent there are of no use.{why} The backup service tries again "
                f"every half hour ({guide}).",
                details={"since": row.began_at.isoformat(), "error_code": row.base_error_code},
            )
        )
    copied = row.base_at if row is not None else None
    if row is not None and copied is not None and now - copied > timedelta(days=MINUTES_BASE_DAYS):
        findings.append(
            Finding(
                key="backup.minutes_base_old",
                severity="warning",
                summary=f"No whole copy of the database has been taken for {(now - copied).days} "
                f"days: to bring it back would take longer and longer ({guide}).",
                details={"last": copied.isoformat(), "error_code": row.base_error_code},
            )
        )
    return findings


def _first_checked_backup(db: Session) -> datetime | None:
    """The first backup made by a version that has a weekly check: such a one writes
    down where it went."""
    return db.scalar(
        select(func.min(BackupRun.started_at)).where(
            BackupRun.kind == "backup",
            BackupRun.status == "succeeded",
            BackupRun.details.has_key("place"),
        )
    )


def backup_seen_by_strangers(db: Session, now: datetime) -> list[Finding]:
    """A backup that anybody can read (BK-13), or one whose place cannot be told
    from this server (BK-8): what the last backup that was made found out. A doubt
    is said as a doubt; it stopped nothing."""
    if not get_config().backup_watched:
        return []
    last = _last_run(db, "backup", "succeeded", "incomplete")
    details = (last.details or {}) if last is not None else {}
    findings: list[Finding] = []
    readable = details.get("readable_by_strangers")
    if last is not None and readable is True:
        findings.append(
            Finding(
                key="backup.readable_by_strangers",
                severity="critical",
                summary="Anybody can read the backups: a request without a password got one. "
                "They are encrypted, but take the public access away now "
                "(docs/runbooks/backup-and-restore.md, 'A backup that strangers can read').",
                details=_run_facts(last),
            )
        )
    elif last is not None and isinstance(readable, str):
        findings.append(
            Finding(
                key="backup.privacy_in_doubt",
                severity="warning",
                summary="Whether strangers can read the backups could not be found out at the "
                f"last backup ({readable[:120]}). The backup itself is good.",
                details=_run_facts(last),
            )
        )
    place = details.get("place")
    if last is not None and isinstance(place, str) and place.startswith("unknown"):
        findings.append(
            Finding(
                key="backup.place_in_doubt",
                severity="warning",
                summary="Whether the backups really leave this server could not be found out at "
                f"the last backup ({place[:160]}). The backup itself is good.",
                details=_run_facts(last),
            )
        )
    return findings


# PROVISIONAL (P-105-3, D-105): an overwrite found by a backup run or a drill
# keeps its alert open this long, so it is never resolved by the next quiet
# night before a person has seen it.
OVERWRITE_ALERT_DAYS = 30


def _overwritten(details: Any) -> int:
    found = (details or {}).get("overwritten") if isinstance(details, dict) else None
    if isinstance(found, dict):
        return int(found.get("count") or 0)
    if isinstance(found, int):
        return found
    return 0


def backup_overwrites(db: Session, now: datetime) -> list[Finding]:
    """A backup file was written again at the destination (RN-1): found by
    the backup service (every set's piece is written once, and a blob it
    checked changed since), or by an off-server drill entered with
    `record-drill`. The original copies survive under the object lock, but
    only someone holding the server's backup key can have done it."""
    config = get_config()
    if not config.backup_watched:
        return []
    findings: list[Finding] = []
    since = now - timedelta(days=OVERWRITE_ALERT_DAYS)
    runs = db.scalars(
        select(BackupRun)
        .where(BackupRun.kind.in_(("backup", "drill")), BackupRun.started_at >= since)
        .order_by(BackupRun.started_at.desc())
    ).all()
    hit = next((run for run in runs if _overwritten(run.details) > 0), None)
    if hit is not None:
        findings.append(
            Finding(
                key="backup.overwritten",
                severity="critical",
                summary=f"{_overwritten(hit.details)} backup file(s) were written again at the "
                f"backup destination (found by a {hit.kind} on "
                f"{hit.started_at.strftime('%Y-%m-%d')}). Someone may hold the server's backup "
                "key. The original locked copies are kept: see the backup runbook, 'A backup "
                "file was overwritten'.",
                details={**_run_facts(hit), "kind": hit.kind},
            )
        )
    last = _last_run(db, "backup", "succeeded", "incomplete")
    check = (last.details or {}).get("overwrite_check") if last is not None else None
    if isinstance(check, str) and check.startswith("unavailable"):
        findings.append(
            Finding(
                key="backup.overwrite_check_unavailable",
                severity="warning",
                summary="The backup service cannot list the backup bucket's older versions, so "
                "it cannot tell whether a backup file was overwritten. Give its key "
                "s3:ListBucketVersions (backup runbook, step 3).",
                details=_run_facts(last) if last is not None else {},
            )
        )
    return findings


WATCH: tuple[Check, ...] = (
    failing_jobs,
    overdue_jobs,
    outbox_problems,
    stuck_orders,
    paid_orders_waiting,
    stalled_deliveries,
    digital_payments_waiting,
    received_waiting,
    data_requests_waiting,
    telegram_removals_stuck,
    overdue_problems,
    sms_budget,
    sms_failures,
    sms_unfinished,
    email_budget,
    email_genuine,
    email_failures,
    staff_sign_in_failures,
    notification_sms_budget,
    notification_delivery_failures,
    notification_channel_unavailable,
    stale_notification_deliveries,
    stuck_images,
    held_reviews,
    waiting_reports,
    file_storage,
    backups,
    restore_drills,
    backup_overwrites,
    backup_weekly_check,
    backup_minutes,
    backup_seen_by_strangers,
    tls_certificate,
    website_hangs,
)


# -- reconcile (once a day) -------------------------------------------------------------


def order_totals(db: Session, now: datetime) -> list[Finding]:
    """Every order equals the sum of its parts, and every part the sum of its
    lines (F.12)."""
    parts = (
        select(
            SellerOrder.order_id,
            func.sum(SellerOrder.items_total_santim).label("items_sum"),
            func.sum(SellerOrder.delivery_fee_santim).label("delivery"),
        )
        .group_by(SellerOrder.order_id)
        .subquery()
    )
    orders_off = list(
        db.scalars(
            select(Order.code)
            .outerjoin(parts, parts.c.order_id == Order.id)
            .where(
                or_(
                    parts.c.items_sum.is_(None),
                    parts.c.items_sum != Order.items_total_santim,
                    parts.c.delivery != Order.delivery_total_santim,
                )
            )
            .order_by(Order.code)
        )
    )
    lines = (
        select(OrderItem.seller_order_id, func.sum(OrderItem.line_total_santim).label("line_sum"))
        .group_by(OrderItem.seller_order_id)
        .subquery()
    )
    parts_off = list(
        db.scalars(
            select(SellerOrder.id)
            .outerjoin(lines, lines.c.seller_order_id == SellerOrder.id)
            .where(
                or_(lines.c.line_sum.is_(None), lines.c.line_sum != SellerOrder.items_total_santim)
            )
            .order_by(SellerOrder.id)
        )
    )
    if not orders_off and not parts_off:
        return []
    return [
        Finding(
            key="reconcile.order_totals",
            severity="critical",
            summary=f"Order totals do not add up: {len(orders_off)} order(s) against their "
            f"parts, {len(parts_off)} part(s) against their lines.",
            details={
                "order_codes": orders_off[:SAMPLE],
                "seller_order_ids": [str(i) for i in parts_off[:SAMPLE]],
            },
        )
    ]


def fees_and_ledger(db: Session, now: datetime) -> list[Finding]:
    """Every completed part has one fee charge equal to its commission, and
    every charged fee is in the ledger for exactly that amount (G.10); so is
    every fee taken back and every bill a shop paid (D-116)."""
    problems: list[str] = []
    missing = db.scalar(
        select(func.count())
        .select_from(SellerOrder)
        .outerjoin(FeeCharge, FeeCharge.seller_order_id == SellerOrder.id)
        .where(SellerOrder.status == SellerOrderStatus.COMPLETED, FeeCharge.id.is_(None))
    )
    if missing:
        problems.append(f"{missing} completed part(s) have no fee charge")
    # A fee stands on a completed sale, or on one that staff decided was
    # delivered (D-134), and on nothing else.
    baseless = db.scalar(
        select(func.count())
        .select_from(FeeCharge)
        .join(SellerOrder, SellerOrder.id == FeeCharge.seller_order_id)
        .where(
            SellerOrder.status != SellerOrderStatus.COMPLETED,
            ~received.decided_delivered(),
        )
    )
    if baseless:
        problems.append(f"{baseless} fee charge(s) are on a part that was not sold")
    uncharged = db.scalar(
        select(func.count())
        .select_from(SellerOrder)
        .outerjoin(FeeCharge, FeeCharge.seller_order_id == SellerOrder.id)
        .where(
            received.decided_delivered(),
            # One that was completed after all is charged when it completes.
            SellerOrder.status.in_((SellerOrderStatus.RETURNED, SellerOrderStatus.CANCELLED)),
            FeeCharge.id.is_(None),
        )
    )
    if uncharged:
        problems.append(f"{uncharged} part(s) decided as delivered have no fee charge")
    unequal = db.scalar(
        select(func.count())
        .select_from(FeeCharge)
        .join(SellerOrder, SellerOrder.id == FeeCharge.seller_order_id)
        .where(FeeCharge.amount_santim != SellerOrder.commission_santim)
    )
    if unequal:
        problems.append(f"{unequal} fee charge(s) differ from their part's commission")
    # On what the shop keeps of the price of the goods (D-176).
    kept = db.scalar(
        select(func.count())
        .select_from(FeeCharge)
        .join(SellerOrder, SellerOrder.id == FeeCharge.seller_order_id)
        .where(
            FeeCharge.item_value_santim
            != SellerOrder.items_total_santim - SellerOrder.given_back_santim
        )
    )
    if kept:
        problems.append(f"{kept} fee charge(s) are not on what the shop kept")
    debits = (
        select(LedgerEntry.transaction_id, func.sum(LedgerEntry.amount_santim).label("debit"))
        .where(LedgerEntry.direction == "debit")
        .group_by(LedgerEntry.transaction_id)
        .subquery()
    )
    unposted = db.scalar(
        select(func.count())
        .select_from(FeeCharge)
        .outerjoin(debits, debits.c.transaction_id == FeeCharge.ledger_transaction_id)
        .where(
            FeeCharge.amount_santim > 0,
            or_(debits.c.debit.is_(None), debits.c.debit != FeeCharge.amount_santim),
        )
    )
    if unposted:
        problems.append(
            f"{unposted} fee(s) are missing from the ledger or posted for another amount"
        )
    unreversed = db.scalar(
        select(func.count())
        .select_from(FeeCharge)
        .outerjoin(debits, debits.c.transaction_id == FeeCharge.reversal_ledger_transaction_id)
        .where(
            FeeCharge.reversed_at.is_not(None),
            FeeCharge.amount_santim > 0,
            or_(debits.c.debit.is_(None), debits.c.debit != FeeCharge.amount_santim),
        )
    )
    if unreversed:
        problems.append(
            f"{unreversed} fee(s) taken back are missing from the ledger or posted for another "
            "amount"
        )
    unposted_payments = db.scalar(
        select(func.count())
        .select_from(BillPayment)
        .outerjoin(debits, debits.c.transaction_id == BillPayment.ledger_transaction_id)
        .where(or_(debits.c.debit.is_(None), debits.c.debit != BillPayment.amount_santim))
    )
    if unposted_payments:
        problems.append(
            f"{unposted_payments} payment(s) of bills are missing from the ledger or posted for "
            "another amount"
        )
    unpaid = db.scalar(
        select(func.count())
        .select_from(SellerBill)
        .outerjoin(debits, debits.c.transaction_id == SellerBill.payment_ledger_transaction_id)
        .where(SellerBill.status == BillStatus.PAID, debits.c.debit.is_(None))
    )
    if unpaid:
        problems.append(f"{unpaid} paid bill(s) are missing from the ledger")
    uncounted = db.scalar(
        select(func.count())
        .select_from(BillClaim)
        .outerjoin(BillPayment, BillPayment.claim_id == BillClaim.id)
        .where((BillClaim.answer.in_(("all", "part"))) != BillPayment.id.is_not(None))
    )
    if uncounted:
        problems.append(f"{uncounted} answer(s) about a payment do not fit what was written down")
    # What came of each bill is what its payments and earlier ones brought (D-175).
    paid = (
        select(func.coalesce(func.sum(BillPayment.for_bill_santim), 0))
        .where(BillPayment.bill_id == SellerBill.id)
        .correlate(SellerBill)
        .scalar_subquery()
    )
    carried = (
        select(func.coalesce(func.sum(BillCarried.amount_santim), 0))
        .where(BillCarried.bill_id == SellerBill.id)
        .correlate(SellerBill)
        .scalar_subquery()
    )
    other = db.scalar(
        select(func.count()).select_from(SellerBill).where(SellerBill.came_santim != paid + carried)
    )
    if other:
        problems.append(f"{other} bill(s) say that another amount came than their payments do")
    totals = db.execute(
        select(
            LedgerEntry.direction, func.coalesce(func.sum(LedgerEntry.amount_santim), 0)
        ).group_by(LedgerEntry.direction)
    ).all()
    balance = dict(totals)
    if balance.get("debit", 0) != balance.get("credit", 0):
        problems.append("the ledger's debits and credits differ")
    if not problems:
        return []
    return [
        Finding(
            key="reconcile.fees",
            severity="critical",
            summary="Fees and the ledger disagree: " + "; ".join(problems) + ".",
            details={"problems": problems},
        )
    ]


def stock_counts(db: Session, now: datetime) -> list[Finding]:
    """The stock reserved on every offer equals the units its held
    reservations account for (G.9)."""
    held = (
        select(
            InventoryReservation.offer_id,
            func.sum(InventoryReservation.quantity).label("held"),
        )
        .where(InventoryReservation.status == ReservationStatus.HELD)
        .group_by(InventoryReservation.offer_id)
        .subquery()
    )
    off = db.scalar(
        select(func.count())
        .select_from(Inventory)
        .outerjoin(held, held.c.offer_id == Inventory.offer_id)
        .where(Inventory.reserved != func.coalesce(held.c.held, 0))
    )
    if not off:
        return []
    return [
        Finding(
            key="reconcile.stock",
            severity="critical",
            summary=f"{off} offer(s) show reserved stock that their held reservations do not "
            "account for.",
            details={"count": off},
        )
    ]


RECONCILE: tuple[Check, ...] = (order_totals, fees_and_ledger, stock_counts)


def run(db: Session, now: datetime, checks: Sequence[Check]) -> list[Finding]:
    """Every check, each in its own savepoint. A check that breaks becomes a
    critical finding of its own instead of stopping the others: the watch
    is what reports a failing job, so it must not fail with one bad check."""
    findings: list[Finding] = []
    for check in checks:
        try:
            with db.begin_nested():
                findings += check(db, now)
        except Exception as exc:
            logger.exception("an operations check failed", extra={"check": check.__name__})
            findings.append(
                Finding(
                    key=f"ops.check_failed:{check.__name__}",
                    severity="critical",
                    summary=f"The operations check {check.__name__} could not run: "
                    f"{type(exc).__name__}.",
                    details={"check": check.__name__, "error": str(exc)[:300]},
                )
            )
    return findings
