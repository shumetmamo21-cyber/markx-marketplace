"""D-193: messages to people do not wait behind the building of the search, the search still gets its
turn, and work that is done in pieces lets everything else go on between them.
"""

from __future__ import annotations

import itertools
import uuid
from collections.abc import Mapping
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from sqlalchemy import delete, select, update
from sqlalchemy.orm import Session

from markx.core.db import session_scope
from markx.notifications import lines, shop_texts
from markx.notifications import service as notifications
from markx.notifications import texts as shop_and_buyer_texts
from markx.notifications.models import Outbox
from markx.worker import jobs as scheduled
from markx.worker import outbox, runner

T0 = datetime(2026, 11, 20, 9, 0, tzinfo=UTC)


class Seen:
    """Handlers that note in which order rows of each topic came."""

    def __init__(self) -> None:
        self.topics: list[str] = []

    def handlers(self, *topics: str) -> Mapping[str, outbox.Handler]:
        return dict.fromkeys(topics, self)

    def __call__(self, _db: Session, row: Outbox) -> None:
        self.topics.append(row.topic)


def _wait(db: Session, topic: str, count: int, line: int) -> None:
    for _ in range(count):
        notifications.enqueue(db, topic, {}, run_after=T0, line=line)
    db.commit()


def test_a_message_overtakes_everything_that_waits_for_the_search(db: Session) -> None:
    """A thousand prices went off sale, and then somebody asked for a link."""
    seen = Seen()
    _wait(db, "search.rebuild", 60, lines.of_topic("search.rebuild"))
    _wait(db, "email.link", 1, lines.of_topic("email.link"))
    outbox.drain(T0, limit=1, handlers=seen.handlers("search.rebuild", "email.link"))
    assert seen.topics == ["email.link"]


def test_the_others_get_their_turn_while_messages_keep_coming(db: Session) -> None:
    seen = Seen()
    for topic, count, line in (
        ("people", 20, lines.PEOPLE), ("many", 3, lines.MANY),
        ("work", 3, lines.WORK), ("search", 3, lines.SEARCH),
    ):  # fmt: skip
        _wait(db, topic, count, line)
    handlers = seen.handlers("people", "many", "work", "search")
    assert outbox.drain(T0, handlers=handlers).done == 29
    four = ["people"] * outbox.PEOPLE_IN_A_ROW
    assert seen.topics[:15] == [*four, "many", *four, "work", *four, "search"]
    # No line waits for longer than so many messages, and in the end nothing is left.
    others = [at for at, topic in enumerate(seen.topics) if topic != "people"]
    assert max(b - a for a, b in itertools.pairwise(others)) <= 5
    assert seen.topics.count("search") == 3
    # Without messages to people the others follow each other.
    seen.topics.clear()
    _wait(db, "many", 2, lines.MANY)
    _wait(db, "search", 2, lines.SEARCH)
    outbox.drain(T0, handlers=handlers)
    assert sorted(seen.topics[:2]) == ["many", "search"]


def test_what_goes_to_many_at_once_does_not_hold_up_one_persons_message(db: Session) -> None:
    from tests.bazaar import Bazaar

    buyer, _ = Bazaar(db).buyer()
    db.execute(delete(Outbox))
    person = uuid.UUID(buyer.get("/me").json()["id"])
    for template in ("seller.weekly_report", "bill.sent", "seller.prices_hidden", "order.placed"):
        notifications.notify(db, person, template, {})
    db.commit()
    found = {
        str(row.payload["notification_id"]): row.line
        for row in db.scalars(select(Outbox).where(Outbox.topic == notifications.TOPIC_PUSH))
    }
    assert sorted(found.values()) == [lines.PEOPLE, lines.MANY, lines.MANY, lines.MANY]


def test_every_kind_of_message_to_many_is_one_that_exists() -> None:
    known = {*shop_and_buyer_texts.TELEGRAM_TEXTS, shop_texts.REST_DAY}
    for beginning in lines._TO_MANY:
        assert any(template.startswith(beginning) for template in known), beginning
    for topic in lines._OF_TOPIC:
        assert topic in outbox.HANDLERS, topic


# -- work in pieces ------------------------------------------------------------------------


def _pieces(left: list[int], in_pieces: bool = True) -> scheduled.Job:
    def one(_db: Session, _now: datetime) -> int:
        return left.pop() if left else 0

    return scheduled.Job("test.pieces", timedelta(hours=1), one, in_pieces=in_pieces)


def test_a_piece_of_work_lets_messages_go_out_before_the_next(db: Session) -> None:
    seen = Seen()
    jobs, left = (), [5, 5, 5]
    jobs = (_pieces(left),)
    _wait(db, "people", 1, lines.PEOPLE)
    first = runner.run_once(T0, jobs=jobs, handlers=seen.handlers("people"), outbox_limit=10)
    # One piece, and the message; and the runner goes on at once.
    assert (first.jobs[0].result, first.more, seen.topics) == (5, True, ["people"])
    second = runner.run_once(T0 + timedelta(seconds=1), jobs=jobs, handlers={}, outbox_limit=10)
    assert (second.jobs[0].result, second.more) == (5, True)
    assert runner.run_once(T0 + timedelta(seconds=2), jobs=jobs, handlers={}, outbox_limit=10).more
    last = runner.run_once(T0 + timedelta(seconds=3), jobs=jobs, handlers={}, outbox_limit=10)
    assert (last.jobs[0].result, last.more) == (0, False)
    # Nothing was left: it comes again in an hour, not sooner.
    soon = runner.run_once(T0 + timedelta(minutes=30), jobs=jobs, handlers={}, outbox_limit=10)
    assert soon.jobs == []


def test_the_command_that_does_everything_once_does_all_pieces(db: Session) -> None:
    left = [2, 3, 4]
    done = runner.run_once(T0, jobs=(_pieces(left),), handlers={}, outbox_limit=None)
    assert [(one.name, one.result) for one in done.jobs] == [("test.pieces", 9)]
    assert left == []


def test_the_worker_goes_on_without_a_pause_while_pieces_are_left(
    db: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    import threading

    stop, waited = threading.Event(), []
    left = [1, 1]
    monkeypatch.setattr(scheduled, "JOBS", (_pieces(left),))
    passes: list[Any] = []
    once = runner.run_once

    def one_pass() -> runner.PassReport:
        report = once(jobs=scheduled.JOBS, handlers={}, outbox_limit=10)
        passes.append(report)
        return report

    monkeypatch.setattr(runner, "run_once", one_pass)

    def wait(seconds: float | None = None) -> bool:
        waited.append(len(passes))
        stop.set()
        return True

    monkeypatch.setattr(stop, "wait", wait)
    runner.run_forever(stop)
    # Two pieces and the pass that found nothing, and only then the pause.
    assert waited == [3]


def test_the_figures_of_the_week_and_the_bills_are_made_in_pieces() -> None:
    by_name = {job.name: job for job in scheduled.JOBS}
    for name in (
        "search.rebuild_all", "search.rebuild_older", "sellers.weekly_report",
        "billing.prepare_monthly", "billing.remind_and_pause", "reviews.recount_all",
    ):  # fmt: skip
        assert by_name[name].in_pieces, name


def test_all_shops_have_their_figures_in_one_morning(
    db: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    from markx.performance import service as performance
    from markx.performance.models import SellerWeeklyReport
    from tests.bazaar import Bazaar

    market = Bazaar(db)
    monkeypatch.setattr(performance, "WEEKLY_BATCH", 1)
    with session_scope() as other:
        from markx.sellers.models import Seller

        other.execute(update(Seller).values(created_at=T0 - timedelta(days=60)))
    (job,) = [one for one in scheduled.JOBS if one.name == "sellers.weekly_report"]
    monday = datetime(2026, 11, 23, 6, 0, tzinfo=UTC)  # nine in the morning in Addis Ababa
    passes = [
        runner.run_once(monday + timedelta(seconds=n), jobs=(job,), handlers={}, outbox_limit=1)
        for n in range(3)
    ]
    assert [report.jobs[0].result for report in passes] == [1, 1, 0]
    db.rollback()
    told = set(db.scalars(select(SellerWeeklyReport.seller_id)))
    assert told == {uuid.UUID(market.a_id), uuid.UUID(market.b_id)}


def test_the_stars_are_counted_anew_a_few_at_a_time_and_once_a_day(
    db: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    from markx.reviews import service as reviews
    from markx.trust.models import RatingSummary

    db.add_all(
        RatingSummary(subject_type="product", subject_id=uuid.uuid4(), updated_at=T0 - ago)
        for ago in (
            timedelta(days=1),
            timedelta(hours=1),
            timedelta(minutes=1),
            timedelta(seconds=1),
        )
    )
    db.commit()
    monkeypatch.setattr(reviews, "RECOUNT_PIECE", 3)
    (job,) = [one for one in scheduled.JOBS if one.name == "reviews.recount_all"]
    # Whichever worker does the next piece: how far it has come stands in the database.
    did = [scheduled.run_due_jobs(T0 + timedelta(seconds=n), (job,))[0].result for n in range(3)]
    assert did == [3, 1, 0]
    assert scheduled.run_due_jobs(T0 + timedelta(hours=2), (job,)) == []
    # The next day it goes over all of them again.
    tomorrow = T0 + timedelta(days=1, minutes=1)
    did = [
        scheduled.run_due_jobs(tomorrow + timedelta(seconds=n), (job,))[0].result for n in range(3)
    ]
    assert did == [3, 1, 0]
