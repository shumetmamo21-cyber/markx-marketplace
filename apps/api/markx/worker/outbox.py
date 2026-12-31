"""Draining the outbox (blueprint D.16, F.8, F.9).

A row is written in the transaction that caused it, so a rolled-back change
never has one. The worker handles one row in two transactions:

    lock one due row (FOR UPDATE SKIP LOCKED)  ->  count the attempt, and put
        the row off until its next one  ->  commit
    lock that row again  ->  run its handler  ->  mark it done  ->  commit

* Messages to people go first, and the pictures and the search still get their
  turn (`Turns`, `notifications.lines`, D-193).
* Two workers never take the same row: the second skips a locked row, and one
  that is put off is not due.
* A worker that dies mid-row loses the handler's work: the lock goes with its
  connection and the row stays pending. Its attempt was counted before it
  began (D-133), so it waits its growing delay while the messages after it go
  out, and a message that ends the process each time is given up like one that
  keeps failing, with the same alert. Until then such a message was the first
  in the queue for ever, and nothing after it was ever sent.
* A handler that raises loses its own database work (a savepoint), the row
  waits a growing delay, and the next row is handled as usual.
* A row is marked done in the same transaction as the handler's database
  work, so that work happens exactly once. A message that leaves the server
  carries the row's id as an idempotency key; see D-034 for the one case in
  which the outside world could see it twice.
"""

from __future__ import annotations

import logging
import threading
import time
import uuid
from collections import deque
from collections.abc import Callable, Collection, Mapping
from contextvars import ContextVar
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from markx.accounts import email_links, telegram_removal
from markx.core.db import session_scope
from markx.images import copies
from markx.images import service as images
from markx.kept import news as kept_news
from markx.kept import service as kept
from markx.leaving import service as leaving
from markx.notifications import delivery, lines, order_email, order_email_texts, security
from markx.notifications.models import Outbox
from markx.notifications.push import get_push_sender
from markx.notifications.service import TOPIC_PUSH
from markx.notifications.sms import get_sms_sender
from markx.offers import reminders
from markx.ops import service as ops
from markx.ops import staff_news
from markx.phones import news as phone_news
from markx.reviews import service as reviews
from markx.search import service as search
from markx.telegram_bot import rider_link

logger = logging.getLogger("markx.worker.outbox")

MAX_ATTEMPTS = 8
RETRY_BASE = timedelta(seconds=30)
RETRY_MAX = timedelta(hours=1)
DEFAULT_BATCH = 100
# Email may keep the worker waiting: a mail server that lets MarkX in and then
# says nothing costs `MARKX_EMAIL_TIMEOUT_SECONDS` for each one. After so many
# seconds with it in one pass the other emails stay for the next pass, so
# that everything else goes out, the jobs run and the worker shows in time
# that it is alive (D-122; `runner.HEARTBEAT_STALE_AFTER_SECONDS`).
EMAIL_SECONDS_PER_PASS = 60.0
# What talks to the mail server: links (D-122), notices (D-130), news of orders (D-166).
EMAIL_TOPICS = (
    email_links.TOPIC_LINK,
    security.TOPIC_NOTICE,
    telegram_removal.TOPIC_EMAIL,
    reminders.TOPIC_EMAIL,
    staff_news.TOPIC_EMAIL,
    order_email_texts.TOPIC,
    kept.TOPIC_EMAIL,
    kept.TOPIC_LOST,
)

# So many messages to people, and then one from another line (PROVISIONAL P-193-1): what waits in
# the others is never further than so many messages away from its next turn.
PEOPLE_IN_A_ROW = 4

Handler = Callable[[Session, Outbox], None]


class UnknownTopic(Exception):
    pass


def retry_delay(attempts: int) -> timedelta:
    """Thirty seconds, then one minute, two, four ... up to an hour."""
    return min(RETRY_BASE * (1 << min(max(attempts - 1, 0), 30)), RETRY_MAX)


# -- handlers --------------------------------------------------------------------


def push_notification(db: Session, row: Outbox) -> None:
    """Carry an in-app notification to the channels outside the app: the
    person's Telegram, and SMS for order alerts when that is switched on
    (D-092). The in-app record already exists and never depends on a
    provider. A channel with no provider is recorded `unavailable`, never
    raised; a channel that should be tried again raises DeliveryRetry, and
    the row is retried after its growing delay."""
    # Looked up here, not bound at import, so a test can swap a sender.
    delivery.deliver(
        db, row, delivery.Senders(push=lambda: get_push_sender(), sms=lambda: get_sms_sender())
    )


HANDLERS: dict[str, Handler] = {
    TOPIC_PUSH: push_notification,
    search.TOPIC_REBUILD: search.handle_rebuild,
    images.TOPIC_RENDER: images.handle_render,
    copies.TOPIC_COPIES: copies.handle,
    ops.TOPIC_ALERT: ops.handle_alert,
    reviews.TOPIC_RECOUNT: reviews.handle_recount,
    email_links.TOPIC_LINK: email_links.handle,
    security.TOPIC_NOTICE: security.handle,
    reminders.TOPIC_EMAIL: reminders.handle_email,
    staff_news.TOPIC_EMAIL: staff_news.handle_email,
    phone_news.TOPIC: phone_news.handle,
    order_email_texts.TOPIC: order_email.handle,
    kept.TOPIC_TELEGRAM: kept_news.handle_telegram,
    kept.TOPIC_PHONE: kept_news.handle_phone,
    kept.TOPIC_EMAIL: kept_news.handle_email,
    kept.TOPIC_LOST: kept_news.handle_lost,
    leaving.TOPIC_FILES: leaving.files_are_gone,
    telegram_removal.TOPIC_EMAIL: telegram_removal.send_email,
    telegram_removal.TOPIC_THERE: telegram_removal.tell_there,
    rider_link.TOPIC: rider_link.handle,
}


# -- the dispatcher ----------------------------------------------------------------


@dataclass(slots=True)
class DrainReport:
    done: int = 0
    retried: int = 0
    failed: int = 0

    @property
    def handled(self) -> int:
        return self.done + self.retried + self.failed


DIED = "the worker stopped in the middle of this message"


def _take_next(now: datetime, turns: Turns) -> tuple[uuid.UUID, str, int] | None:
    """Count an attempt at the row whose turn it is, before its handler runs,
    and put it off until the next one. Returns its id, its topic and which
    attempt this is, or None when no row is due and free. An attempt of 0: the
    row was given up instead (its last attempt ended the worker)."""
    for line in turns.order():
        taken = _take_oldest(now, turns.not_now, line)
        if taken is not None:
            turns.served(line)
            return taken
    return None


def _take_oldest(
    now: datetime, not_now: Collection[str], line: int
) -> tuple[uuid.UUID, str, int] | None:
    """The oldest due row of this line that is free."""
    with session_scope() as db:
        row = db.scalar(
            select(Outbox)
            .where(
                Outbox.status == "pending",
                Outbox.line == line,
                Outbox.run_after <= now,
                *([Outbox.topic.not_in(not_now)] if not_now else []),
            )
            .order_by(Outbox.run_after, Outbox.id)
            .limit(1)
            .with_for_update(skip_locked=True)
        )
        if row is None:
            return None
        if row.attempts >= MAX_ATTEMPTS:
            _give_up(row, None)
            return row.id, row.topic, 0
        row.attempts += 1
        row.run_after = now + retry_delay(row.attempts)
        # What is true if this process never comes back to it.
        row.last_error = DIED
        return row.id, row.topic, row.attempts


def _give_up(row: Outbox, exc: Exception | None) -> None:
    row.status = "failed"
    row.finished_at = datetime.now(UTC)
    # Blueprint F.8: a job that keeps failing raises an alert.
    logger.critical(
        "outbox message gave up",
        exc_info=exc,
        extra={"outbox_id": str(row.id), "topic": row.topic, "attempts": row.attempts},
    )


class Turns:
    """Whose turn it is (D-193). Messages to people go first; after `PEOPLE_IN_A_ROW` of them one row
    of another line is taken, if any waits, and the other lines have that turn one after another. When
    no message to a person waits, the others follow each other in the same way."""

    def __init__(self) -> None:
        self.in_a_row = 0
        # Topics that wait for the next pass.
        self.not_now: Collection[str] = ()
        self.others = deque(line for line in lines.LINES if line != lines.PEOPLE)

    def order(self) -> list[int]:
        """The lines to ask, the first one that has something is served."""
        if self.in_a_row >= PEOPLE_IN_A_ROW:
            return [*self.others, lines.PEOPLE]
        return [lines.PEOPLE, *self.others]

    def served(self, line: int) -> None:
        if line == lines.PEOPLE:
            # Nothing else was waiting, or it was not its turn yet.
            self.in_a_row = 1 if self.in_a_row >= PEOPLE_IN_A_ROW else self.in_a_row + 1
            return
        self.in_a_row = 0
        while self.others[-1] != line:
            self.others.rotate(-1)


def _handle_next(
    now: datetime,
    handlers: Mapping[str, Handler],
    *,
    not_now: Collection[str] = (),
    turns: Turns | None = None,
) -> tuple[str, str] | None:
    """Handle one due row. Returns what happened to it and its topic, or None
    when no row is due and free. Rows of the topics in `not_now` are left
    alone."""
    turns = turns or Turns()
    turns.not_now = not_now
    taken = _take_next(now, turns)
    if taken is None:
        return None
    row_id, topic, attempt = taken
    if attempt == 0:
        return "failed", topic
    with session_scope() as db:
        row = db.scalar(
            select(Outbox)
            .where(Outbox.id == row_id, Outbox.status == "pending", Outbox.attempts == attempt)
            .with_for_update()
        )
        if row is None:
            # This process stood still for so long that the row was due again,
            # and another worker has taken it.
            return "retried", topic
        try:
            handler = handlers.get(row.topic)
            if handler is None:
                raise UnknownTopic(f"no handler for outbox topic {row.topic!r}")
            with db.begin_nested():
                handler(db, row)
        except Exception as exc:
            row.last_error = f"{type(exc).__name__}: {exc}"[:1000]
            if row.attempts >= MAX_ATTEMPTS:
                _give_up(row, exc)
                return "failed", row.topic
            row.run_after = now + retry_delay(row.attempts)
            logger.warning(
                "outbox message will be retried",
                extra={
                    "outbox_id": str(row.id),
                    "topic": row.topic,
                    "attempts": row.attempts,
                    "error": row.last_error,
                },
            )
            return "retried", row.topic
        row.status = "done"
        row.last_error = None
        row.finished_at = datetime.now(UTC)
        return "done", row.topic


# A worker that runs until it is told to stop says here how it is told. Once
# that is set, `drain` takes no further row: each may be an email that takes a
# while (D-122), and a worker that is told to leave has a minute.
told_to_stop: ContextVar[threading.Event | None] = ContextVar("told_to_stop", default=None)


def drain(
    now: datetime | None = None,
    *,
    limit: int | None = DEFAULT_BATCH,
    handlers: Mapping[str, Handler] = HANDLERS,
) -> DrainReport:
    """Handle due rows, the oldest of each line first (`Turns`), until none is left or `limit` rows
    were handled. `limit=None` handles every row due at `now` (D-082). That ends:
    each row is handled once per call, and leaves it done, failed, or due
    again only after `now` (a retry is always scheduled later than `now`).
    With a limit, email that keeps the worker waiting is left for the next
    call after `EMAIL_SECONDS_PER_PASS`."""
    now = now or datetime.now(UTC)
    report = DrainReport()
    stop = told_to_stop.get()
    with_email = 0.0
    turns = Turns()
    while (limit is None or report.handled < limit) and not (stop is not None and stop.is_set()):
        enough = limit is not None and with_email >= EMAIL_SECONDS_PER_PASS
        began = time.monotonic()
        handled = _handle_next(now, handlers, not_now=EMAIL_TOPICS if enough else (), turns=turns)
        if handled is None:
            break
        outcome, topic = handled
        if topic in EMAIL_TOPICS:
            with_email += time.monotonic() - began
        setattr(report, outcome, getattr(report, outcome) + 1)
    return report
