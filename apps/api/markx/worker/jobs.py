"""Scheduled jobs (blueprint F.8, and `expire_stale` in G.7).

A job is a service function that is safe to run twice. Each runs in its own
transaction, under the lock of its `scheduled_jobs` row:

* two workers never run the same job at once (`FOR UPDATE SKIP LOCKED`);
* a job that raises loses only its own work, waits a growing delay and never
  stops another job;
* a worker that dies mid-run changed nothing, so the job is still due.
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from markx.accounts import telegram_removal
from markx.billing import service as billing
from markx.core.db import session_scope
from markx.images import copies
from markx.inside import links
from markx.inside import service as inside
from markx.leaving import service as leaving
from markx.offers import reminders
from markx.offers import service as offers
from markx.ops import retention, staff_news
from markx.ops import service as ops
from markx.orders import service as orders
from markx.orders import settling
from markx.performance import service as performance
from markx.posts import arriving, drafts, photos
from markx.questions import service as questions
from markx.reviews import service as reviews
from markx.rules import telling
from markx.search import service as search
from markx.sellers import opening
from markx.sellers import service as sellers
from markx.worker.models import ScheduledJob

logger = logging.getLogger("markx.worker.jobs")

RETRY_BASE = timedelta(minutes=1)
RETRY_MAX = timedelta(hours=1)
# Blueprint F.8: "a job that keeps failing raises an alert".
ALERT_AFTER_FAILURES = 3


@dataclass(frozen=True, slots=True)
class Job:
    name: str
    every: timedelta
    # Does the work inside the given transaction; returns how many rows it changed.
    run: Callable[[Session, datetime], int]
    # It does a piece of its work at a time (D-193). As long as a piece changed something, the next
    # one is due at once: with the next pass, so that messages and deadlines go on between them.
    in_pieces: bool = False


@dataclass(frozen=True, slots=True)
class JobOutcome:
    name: str
    ok: bool
    result: int | None = None
    error: str | None = None
    more: bool = False  # it did a piece, and another may follow


def _count_the_stars(db: Session, now: datetime) -> int:
    since = db.scalar(
        select(ScheduledJob.round_since).where(ScheduledJob.name == "reviews.recount_all")
    )
    return reviews.recount_all(db, now, since)


JOBS: tuple[Job, ...] = (
    # First, and often: an unanswered order holds stock other buyers want.
    Job(
        "orders.expire_unanswered",
        timedelta(minutes=1),
        lambda db, now: orders.expire_unanswered_orders(db, now=now),
    ),
    # A shop that let several in a row pass is away until it says that it is back (D-171).
    Job("sellers.send_away", timedelta(minutes=1), opening.send_away),
    # Shops that are back today, and those that close for longer than an order may wait (D-171).
    Job("sellers.hours", timedelta(minutes=5), opening.refresh),
    # A shop has opened, and orders wait that came while it was closed (D-184).
    Job("sellers.tell_what_waited", timedelta(minutes=1), opening.tell_what_waited),
    # A day of rest for everybody comes (D-184).
    Job("sellers.tell_of_rest_days", timedelta(minutes=10), opening.tell_of_rest_days),
    # The once-only reminder before the deadline (D-092), after the expiry so
    # an order that has just expired is never reminded.
    Job(
        "orders.remind_approaching_deadline",
        timedelta(minutes=1),
        lambda db, now: orders.remind_approaching_deadline(db, now=now),
    ),
    Job(
        "orders.complete_after_problem_window",
        timedelta(minutes=5),
        lambda db, now: orders.complete_after_problem_window(db, now=now),
    ),
    # A problem that shop and buyer settle themselves: whoever says nothing is reminded, and then it
    # goes on without them (D-176).
    Job("orders.move_problems_on", timedelta(minutes=5), settling.move_on),
    Job(
        "orders.cancel_overdue_fulfilment",
        timedelta(minutes=10),
        lambda db, now: orders.cancel_overdue_fulfilment(db, now=now),
    ),
    # Goods that wait at the shop, and orders that were not sent in time (D-184).
    Job("orders.last_days", timedelta(minutes=10), orders.remind_of_the_last_days),
    # A parcel the shop sent out and never spoke of again: its buyer is asked (D-134).
    Job(
        "orders.ask_about_the_road",
        timedelta(minutes=30),
        lambda db, now: orders.ask_about_the_road(db, now=now),
    ),
    Job(
        "offers.mark_stale",
        timedelta(hours=1),
        lambda db, now: offers.mark_stale_offers(db, now=now),
    ),
    # Before a product is hidden, and when it was, its shop is told (D-139). Often, so
    # that it is told soon after eight in the morning; at most once a day.
    Job("offers.price_reminders", timedelta(minutes=10), reminders.send_price_reminders),
    # Whoever asked a shop and waits longer than a day of its own days is told, once (D-172).
    Job("questions.tell_who_waits", timedelta(minutes=10), questions.tell_who_waits),
    # What came in for MarkX's staff, at once by day, and each morning what waits (D-146).
    Job("staff.tell_at_once", timedelta(minutes=1), staff_news.tell_at_once),
    # Posts that shops pass on to the bot, once all have arrived; their photos, a few at a time; and the
    # products that a shop wants to put up (D-210).
    Job("posts.sort_out", timedelta(seconds=4), arriving.sort_out, in_pieces=True),
    Job("posts.fetch_photos", timedelta(seconds=4), photos.fetch, in_pieces=True),
    Job("posts.put_up", timedelta(seconds=4), drafts.put_up_wanted, in_pieces=True),
    Job("posts.prune", timedelta(days=1), drafts.prune, in_pieces=True),
    # Every order, for the super administrator, until the first goal is reached (D-165).
    Job("staff.tell_of_orders", timedelta(minutes=1), staff_news.tell_of_orders),
    Job("staff.what_waits", timedelta(minutes=5), staff_news.tell_what_waits),
    # Buyers were turned away because of others, the first time on a day (D-208).
    Job("staff.tell_of_refused", timedelta(minutes=2), staff_news.tell_of_refused),
    Job(
        "sellers.activate_due_payout_accounts",
        timedelta(minutes=5),
        lambda db, now: sellers.activate_due_payout_accounts(db, now=now),
    ),
    # Search entries of an earlier version, and those of which a word has changed (D-169, D-193).
    Job("search.rebuild_older", timedelta(minutes=1), search.rebuild_older, in_pieces=True),
    # The safety net behind the queued rebuilds: every entry once a night, a few at a time, and those
    # that are missing (D-051, D-193).
    Job("search.rebuild_all", timedelta(hours=1), search.rebuild_at_night, in_pieces=True),
    # The weekly performance message (S-26; D-069): it goes out within the hour after eight on Monday
    # morning, fifty shops at a time until all have it; one row per store and week.
    Job(
        "sellers.weekly_report", timedelta(hours=1), performance.send_weekly_reports, in_pieces=True
    ),
    # The safety net behind the queued rating recounts (D-066).
    Job("reviews.recount_all", timedelta(days=1), _count_the_stars, in_pieces=True),
    # The safety net behind the public copies of pictures (D-137).
    Job("images.sweep_copies", timedelta(days=1), copies.sweep),
    # MarkX's monthly bill to each shop (D-116): hourly, so the drafts are
    # ready within the hour after a month ends (Addis Ababa time); each shop's
    # bill for a month is made once. Then the reminder on a bill's due day and
    # the pause on new orders when it stays unpaid.
    Job(
        "billing.prepare_monthly", timedelta(hours=1), billing.prepare_monthly_bills, in_pieces=True
    ),
    Job("billing.remind_and_pause", timedelta(hours=1), billing.remind_and_pause, in_pieces=True),
    # The Telegram accounts that owners take off for good, seven days after they
    # were told how to call it back (D-135).
    Job("accounts.cut_telegram", timedelta(minutes=10), telegram_removal.cut_due),
    # Accounts and orders whose owners asked for it, seven days later (D-204).
    Job("accounts.delete_due", timedelta(minutes=10), leaving.do_due),
    # Whether the bot is prepared for MarkX inside Telegram, as Telegram itself says (D-202).
    Job("telegram.look_at_the_app", timedelta(minutes=10), links.look),
    # A number that Telegram sent to a page that was closed before it took it (D-202).
    Job("telegram.forget_numbers", timedelta(minutes=1), inside.forget_numbers),
    # A new version of the terms for buyers or of the privacy notice (D-155).
    Job("rules.tell_everybody", timedelta(minutes=1), telling.tell_everybody),
    # Deleting old search logs and rate-limit counters (H.2). PROVISIONAL
    # periods (F-08, D-083): the founder must confirm them before going live.
    Job("retention.prune", timedelta(days=1), retention.prune),
    # Last, so they see what the jobs above just did (F.12; D-064); the watch
    # after the reconciliation, so it never calls a job overdue that this
    # very pass is about to run.
    Job("ops.reconcile", timedelta(days=1), ops.reconcile),
    Job("ops.watch", timedelta(minutes=5), ops.watch),
)


def retry_delay(failures: int) -> timedelta:
    """One minute, then two, four ... up to an hour."""
    return min(RETRY_BASE * (1 << min(max(failures - 1, 0), 30)), RETRY_MAX)


def _due(jobs: Sequence[Job], now: datetime) -> set[str]:
    """Which of these jobs may be due, asked once for all of them: the worker comes by every few
    seconds, and most jobs are not. Whether one really is, `_run_if_due` asks with its row held.

    A job seen for the first time is due at once. Its row is created here, and only when it is
    missing: an insert, even one that does nothing on conflict, waits for a worker that is
    running the job, and a second worker must skip it instead."""
    names = [job.name for job in jobs]
    with session_scope() as db:
        known = dict(
            db.execute(
                select(ScheduledJob.name, ScheduledJob.next_run_at).where(
                    ScheduledJob.name.in_(names)
                )
            ).all()
        )
        for name in names:
            if name not in known:
                db.execute(
                    insert(ScheduledJob)
                    .values(name=name, next_run_at=now)
                    .on_conflict_do_nothing(index_elements=[ScheduledJob.name])
                )
    return {name for name in names if name not in known or known[name] <= now}


def _run_if_due(job: Job, now: datetime) -> JobOutcome | None:
    with session_scope() as db:
        row = db.scalar(
            select(ScheduledJob)
            .where(ScheduledJob.name == job.name, ScheduledJob.next_run_at <= now)
            .with_for_update(skip_locked=True)
        )
        if row is None:
            return None  # not due yet, or another worker is running it
        row.last_started_at = now
        if job.in_pieces and row.round_since is None:
            row.round_since = now
        db.flush()
        try:
            # A savepoint: a failed job's partial work is undone, and this
            # transaction lives on to record the failure.
            with db.begin_nested():
                result = job.run(db, now)
        except Exception as exc:
            row.consecutive_failures += 1
            row.last_error = f"{type(exc).__name__}: {exc}"[:1000]
            row.next_run_at = now + retry_delay(row.consecutive_failures)
            alert = row.consecutive_failures >= ALERT_AFTER_FAILURES
            logger.log(
                logging.CRITICAL if alert else logging.ERROR,
                "scheduled job keeps failing" if alert else "scheduled job failed",
                exc_info=exc,
                extra={"job": job.name, "consecutive_failures": row.consecutive_failures},
            )
            return JobOutcome(job.name, ok=False, error=row.last_error)
        row.consecutive_failures = 0
        row.last_error = None
        row.last_result = result
        row.last_succeeded_at = datetime.now(UTC)
        more = job.in_pieces and result > 0
        row.next_run_at = now if more else now + job.every
        if not more:
            row.round_since = None
        logger.info("scheduled job ran", extra={"job": job.name, "result": result})
        return JobOutcome(job.name, ok=True, result=result, more=more)


# PROVISIONAL (P-201-1): as long as this without one job done, and shops could not answer. A
# deployment takes the worker away for a minute or two.
AWAY = timedelta(minutes=10)


def after_a_pause(now: datetime | None = None) -> int:
    """Before the first pass of a worker (D-201). When no job was done for a while, the machine stood
    still or was lost and came back from its backup, and the orders that wait would all expire in
    this pass although no shop could answer. They get their time again. Its row says at once that
    it is done, so that a second start gives nothing twice."""
    now = now or datetime.now(UTC)
    with session_scope() as db:
        row = db.scalar(
            select(ScheduledJob)
            .where(ScheduledJob.name == "orders.expire_unanswered")
            .with_for_update()
        )
        last = db.scalar(select(func.max(ScheduledJob.last_succeeded_at)))
        if row is None or last is None or now - last < AWAY:
            return 0
        longer = orders.give_time_to_answer_again(db, now=now)
        row.last_succeeded_at = now
    logger.warning(
        "the worker was away; orders that wait have their time to answer again",
        extra={"orders": longer, "away_minutes": int((now - last).total_seconds() // 60)},
    )
    return longer


def run_due_jobs(now: datetime | None = None, jobs: Sequence[Job] = JOBS) -> list[JobOutcome]:
    """Run every job that is due. Returns what ran; a job that was not due, or
    that another worker holds, is left out."""
    now = now or datetime.now(UTC)
    outcomes: list[JobOutcome] = []
    try:
        due = _due(jobs, now)
    except Exception:
        # The database went away, say: each job says so itself.
        logger.exception("could not ask which scheduled jobs are due")
        due = {job.name for job in jobs}
    for job in jobs:
        if job.name not in due:
            continue
        try:
            outcome = _run_if_due(job, now)
        except Exception as exc:
            # The bookkeeping itself failed (the database went away, say).
            # Nothing was committed; the job is still due. Carry on.
            logger.exception("could not run scheduled job", extra={"job": job.name})
            outcome = JobOutcome(job.name, ok=False, error=f"{type(exc).__name__}: {exc}"[:1000])
        if outcome is not None:
            outcomes.append(outcome)
    return outcomes
