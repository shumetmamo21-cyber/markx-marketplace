"""A store's performance in numbers and its weekly message (blueprint D.4,
S-17, S-26, K.5; D-069): exact counts from real orders, readable by every
member and nobody else, one message per store and week, Monday to Sunday in
Addis Ababa time, never sent twice.
"""

from __future__ import annotations

import os
import time
import uuid
from datetime import UTC, date, datetime, timedelta
from typing import Any

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session as DbSession

from markx.accounts.models import User
from markx.core import ids, settings_store
from markx.core.db import session_scope
from markx.notifications.models import Notification
from markx.orders import service
from markx.orders.deadlines import ADDIS_ABABA
from markx.performance import service as performance
from markx.performance.models import SellerWeeklyReport
from tests.api.test_reviews import Bought
from tests.bazaar import A_PHONE, B_PHONE, Bazaar
from tests.conftest import ApiClient, error_code
from tests.db.test_fulfilment_contention import Parcel
from tests.factories import add_to_cart, checkout

PROBLEM = {"problem_type": "not_as_described", "description": "The box says 128 GB, the phone 64."}


@pytest.fixture
def bazaar(db: DbSession) -> Bazaar:
    return Bazaar(db)


def _alpha_week(bazaar: Bazaar) -> None:
    """Alpha: one order completed, one declined, one with a reported problem."""
    Bought(bazaar, [(bazaar.a128, 1)])
    declined_buyer, address_id = bazaar.buyer()
    add_to_cart(declined_buyer, bazaar.a256["id"], 1)
    placed = checkout(declined_buyer, address_id, {"alpha": "shop_collection"}).json()
    part = placed["seller_orders"][0]["id"]
    declined = bazaar.a.post(f"/seller/{bazaar.a_id}/orders/{part}/decline",
                             json={"reason": "out_of_stock"})  # fmt: skip
    assert declined.status_code == 200, declined.text
    problem = Bought(bazaar, [(bazaar.a128, 1)], complete=False)
    so_id = problem.order["seller_orders"][0]["id"]
    reported = problem.buyer.post(
        f"/me/orders/{problem.order['id']}/seller-orders/{so_id}/problem", json=PROBLEM
    )
    assert reported.status_code == 200, reported.text


def _ways_to_write(phone: str) -> set[str]:
    """One phone number as it may be written: +251911000001, 251911000001,
    0911000001 and 911000001."""
    local = phone.removeprefix("+").removeprefix("251").removeprefix("0")
    return {f"+251{local}", f"251{local}", f"0{local}", local}


def _assert_no_phone_number(
    db: DbSession, params: dict[str, Any], *, seller_id: str, report_id: str
) -> None:
    """What a weekly message carries holds no phone number (D-126).

    Its two identifiers are made by chance and may hold any digits, so each
    is compared with the identifier it has to be: then it is that and
    nothing else. Everything besides is searched for the digits `0911`, as
    this test always did, and for the number of every account, in each way
    of writing it."""
    rest = dict(params)
    assert rest.pop("seller_id", None) == seller_id
    assert rest.pop("report_id", None) == report_id
    searched = str(rest)
    assert "0911" not in searched, searched
    db.rollback()
    phones = [phone for phone in db.scalars(select(User.phone)) if phone is not None]
    assert len(phones) >= 3, "the staff member and both shops' owners have a number"
    for phone in phones:
        for written in _ways_to_write(phone):
            assert written not in searched, (written, searched)


def test_the_performance_page_counts_what_really_happened(bazaar: Bazaar) -> None:
    _alpha_week(bazaar)
    page = bazaar.a.get(f"/seller/{bazaar.a_id}/performance", params={"days": 1})
    assert page.status_code == 200, page.text
    numbers = page.json()
    assert {k: numbers[k] for k in (
        "orders_received", "orders_confirmed", "orders_declined", "orders_unanswered",
        "delivered", "completed", "completed_value_santim", "problems_reported",
        "delivery_failed", "active_offers",
    )} == {
        "orders_received": 3, "orders_confirmed": 2, "orders_declined": 1,
        "orders_unanswered": 0, "delivered": 2, "completed": 1,
        "completed_value_santim": 1_850_000, "problems_reported": 1, "delivery_failed": 0,
        "active_offers": 2,
    }  # fmt: skip
    assert numbers["confirmation_share"] == 0.6667
    assert numbers["delivery_success_share"] == 1.0
    assert numbers["median_minutes_to_confirm"] is not None
    # Beta's page knows nothing of Alpha's orders, and Beta cannot read Alpha's.
    beta = bazaar.b.get(f"/seller/{bazaar.b_id}/performance").json()
    assert (beta["orders_received"], beta["completed"]) == (0, 0)
    assert error_code(bazaar.b.get(f"/seller/{bazaar.a_id}/performance")) == "seller_not_found"
    assert ApiClient().get(f"/seller/{bazaar.a_id}/performance").status_code == 401
    assert (
        bazaar.a.get(f"/seller/{bazaar.a_id}/performance", params={"days": 91}).status_code == 422
    )


# The orders of the test below take about two seconds, and the clock that
# chooses the week is read after them: when Monday began in between, the week
# reported had none of them (the independent review of D-126). So the test
# first lets a Monday that is about to begin begin.
MONDAY_IS_NEAR = timedelta(minutes=1)


def _until_the_week_has_turned(now: datetime) -> timedelta:
    """How long to wait for a Monday 00:00 Addis Ababa that is less than
    `MONDAY_IS_NEAR` away; nothing when none is."""
    _, turns = performance.week_bounds(performance.last_complete_week(now + timedelta(days=7)))
    wait = turns - now
    return wait + timedelta(seconds=1) if wait < MONDAY_IS_NEAR else timedelta(0)


def test_the_weekly_message_goes_once_to_every_trading_store(bazaar: Bazaar, db: DbSession) -> None:
    time.sleep(_until_the_week_has_turned(datetime.now(UTC)).total_seconds())
    _alpha_week(bazaar)
    next_week = datetime.now(UTC) + timedelta(days=7)
    week = performance.last_complete_week(next_week)
    with session_scope() as session:
        assert performance.send_weekly_reports(session, next_week) == 2  # Alpha and Beta
    with session_scope() as session:
        assert performance.send_weekly_reports(session, next_week) == 0  # never twice
    db.rollback()
    assert db.scalar(select(func.count()).select_from(SellerWeeklyReport)) == 2

    reports = bazaar.a.get(f"/seller/{bazaar.a_id}/weekly-reports").json()
    (alpha,) = reports
    assert alpha["week_start"] == week.isoformat()
    assert (alpha["figures"]["orders_received"], alpha["figures"]["completed"]) == (3, 1)
    # Each store reads only its own.
    assert error_code(bazaar.b.get(f"/seller/{bazaar.a_id}/weekly-reports")) == "seller_not_found"
    (beta,) = bazaar.b.get(f"/seller/{bazaar.b_id}/weekly-reports").json()
    assert beta["figures"]["orders_received"] == 0

    told = db.scalars(
        select(Notification).where(Notification.template == "seller.weekly_report")
    ).all()
    assert len(told) == 2  # each store's owner
    alpha_note = next(n for n in told if n.params["seller_id"] == bazaar.a_id)
    assert alpha_note.params["orders_received"] == 3
    assert alpha_note.params["completed_value_santim"] == 1_850_000
    _assert_no_phone_number(db, alpha_note.params, seller_id=bazaar.a_id, report_id=alpha["id"])
    beta_note = next(n for n in told if n is not alpha_note)
    _assert_no_phone_number(db, beta_note.params, seller_id=bazaar.b_id, report_id=beta["id"])


@pytest.fixture
def identifiers_holding_0911(monkeypatch: pytest.MonkeyPatch) -> None:
    """Bad luck made on purpose (D-126): every identifier MarkX makes holds
    the digits `0911`, as about one in 7,000 does by chance."""

    class _UnluckyOs:
        @staticmethod
        def urandom(size: int) -> bytes:
            made = bytearray(os.urandom(size))
            made[-6:-4] = b"\x09\x11"  # the last twelve digits begin 0911
            return bytes(made)

    monkeypatch.setattr(ids, "os", _UnluckyOs)


def test_the_weekly_message_is_judged_the_same_when_its_identifiers_hold_0911(
    identifiers_holding_0911: None, bazaar: Bazaar, db: DbSession
) -> None:
    """The message's two identifiers are made by chance. When they held the
    digits `0911`, the test above took them for a phone number and failed,
    about once in 3,500 runs. Here they always hold those digits."""
    test_the_weekly_message_goes_once_to_every_trading_store(bazaar, db)
    db.rollback()
    notes = db.scalars(
        select(Notification).where(Notification.template == "seller.weekly_report")
    ).all()
    assert len(notes) == 2
    for note in notes:
        assert "0911" in note.params["seller_id"], "the bad luck was not made"
        assert "0911" in note.params["report_id"], "the bad luck was not made"


def test_the_weekly_message_test_waits_for_a_monday_that_is_about_to_begin() -> None:
    """Orders made on one side of Monday 00:00 Addis Ababa (Sunday 21:00
    UTC) and a clock read on the other belong to two weeks (D-126)."""
    monday = datetime(2026, 12, 27, 21, tzinfo=UTC)
    for before, waits in (
        (timedelta(seconds=2), timedelta(seconds=3)),
        (timedelta(microseconds=1), timedelta(seconds=1, microseconds=1)),
        (timedelta(seconds=59), timedelta(seconds=60)),
        (timedelta(minutes=1), timedelta(0)),
        (timedelta(days=3), timedelta(0)),
        (timedelta(0), timedelta(0)),  # it has begun: the next is a week away
        (-timedelta(seconds=1), timedelta(0)),
    ):
        now = monday - before
        assert _until_the_week_has_turned(now) == waits, before
        after = now + waits
        # What is made in the next half minute and the clock read after it
        # are in one week, on either side of Monday.
        later = after + timedelta(seconds=30)
        assert performance.last_complete_week(after) == performance.last_complete_week(later)


def test_the_weekly_message_check_finds_a_phone_number_wherever_it_stands(
    bazaar: Bazaar, db: DbSession
) -> None:
    """The check itself (D-126): what it accepted before it still accepts,
    and a phone number is found in any place and however it is written."""
    report_id = str(ids.uuid7())
    clean = {"seller_id": bazaar.a_id, "report_id": report_id, "week_start": "2026-11-16",
             "orders_received": 3, "completed_value_santim": 1_850_000}  # fmt: skip

    def check(params: dict[str, Any]) -> None:
        _assert_no_phone_number(db, params, seller_id=bazaar.a_id, report_id=report_id)

    check(clean)
    for bad in (
        {**clean, "owner": A_PHONE},  # a new field with the number as it is typed
        {**clean, "owner": "+251911000001"},  # as MarkX stores it
        {**clean, "owner": "251911000001"},
        {**clean, "owner": "call 911000001"},
        {**clean, "contact": {"phone": B_PHONE}},  # deeper in
        {**clean, "week_start": "0911"},  # the four digits alone, as before
        {**clean, "seller_id": A_PHONE},  # in place of an identifier
        {**clean, "report_id": "0911000200"},
        {**clean, "seller_id": bazaar.b_id},  # another shop's identifier
        {k: v for k, v in clean.items() if k != "report_id"},  # an identifier missing
    ):
        with pytest.raises(AssertionError):
            check(bad)


def test_no_message_for_a_suspended_store_or_when_switched_off(
    bazaar: Bazaar, db: DbSession
) -> None:
    suspended = bazaar.staff.post(f"/admin/sellers/{bazaar.b_id}/suspend",
                                  json={"reason": "Fake documents"})  # fmt: skip
    assert suspended.status_code == 200, suspended.text
    next_week = datetime.now(UTC) + timedelta(days=7)
    settings_store.set_setting(db, "sellers.weekly_report_enabled", False)
    db.commit()
    with session_scope() as session:
        assert performance.send_weekly_reports(session, next_week) == 0
    settings_store.set_setting(db, "sellers.weekly_report_enabled", True)
    db.commit()
    with session_scope() as session:
        assert performance.send_weekly_reports(session, next_week) == 1
    db.rollback()
    (only,) = db.scalars(select(SellerWeeklyReport.seller_id))
    assert only == uuid.UUID(bazaar.a_id)
    # A store that did not exist during the week gets nothing for it.
    with session_scope() as session:
        assert performance.send_weekly_reports(session, datetime.now(UTC)) == 0


def test_weeks_run_monday_to_sunday_in_addis_ababa() -> None:
    monday_morning = datetime(2026, 11, 23, 0, 30, tzinfo=ADDIS_ABABA)
    sunday_night = datetime(2026, 11, 22, 23, 59, tzinfo=ADDIS_ABABA)
    assert performance.last_complete_week(monday_morning) == date(2026, 11, 16)
    assert performance.last_complete_week(sunday_night) == date(2026, 11, 9)
    # 21:30 UTC on Sunday is already Monday in Addis Ababa.
    assert performance.last_complete_week(datetime(2026, 11, 22, 21, 30, tzinfo=UTC)) == date(
        2026, 11, 16
    )
    start, end = performance.week_bounds(date(2026, 11, 16))
    assert (start, end - start) == (datetime(2026, 11, 15, 21, 0, tzinfo=UTC), timedelta(days=7))


def test_the_store_page_shows_its_track_record(bazaar: Bazaar) -> None:
    """Blueprint D.4 and I.5: a store page shows confirmation speed and
    delivery success, from the performance figures (D-080)."""
    page = ApiClient().get("/catalog/stores/beta").json()
    assert (page["figures_days"], page["confirmation_share"], page["delivery_success_share"]) == (
        90, None, None,
    )  # fmt: skip
    assert page["median_minutes_to_confirm"] is None  # no order yet: nothing to count

    Bought(bazaar, [(bazaar.a128, 1)])
    page = ApiClient().get("/catalog/stores/alpha").json()
    assert page["confirmation_share"] == 1.0
    assert page["delivery_success_share"] == 1.0
    assert page["median_minutes_to_confirm"] is not None
    assert page["median_minutes_to_confirm"] >= 0


def test_cancellations_are_split_by_who_ended_them(bazaar: Bazaar, db: DbSession) -> None:
    """D-086: a part the system cancelled because the store let its hold run
    out is the store's delay, not the buyer's choice. Before, both counted as
    "cancelled by the buyer"."""
    by_buyer = Parcel(db, bazaar, state="confirmed")
    cancelled = by_buyer.buyer.post(
        f"/me/orders/{by_buyer.order_id}/seller-orders/{by_buyer.so_id}/cancel", json={}
    )
    assert cancelled.status_code == 200, cancelled.text
    not_sent = Parcel(db, bazaar, state="ready")
    with session_scope() as session:
        assert service.cancel_overdue_fulfilment(
            session, now=datetime.now(UTC) + timedelta(days=30)
        ) == 1  # fmt: skip
    assert not_sent.status(db) == "cancelled"

    numbers = bazaar.a.get(f"/seller/{bazaar.a_id}/performance", params={"days": 1}).json()
    assert (numbers["orders_cancelled_by_buyer"], numbers["orders_cancelled_unfulfilled"]) == (1, 1)


def test_one_store_failing_does_not_stop_the_others_weekly_report(
    bazaar: Bazaar, db: DbSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """D-086: each store's report is made in its own savepoint. Before, one
    store's error undid every report of the run, so nobody got one."""
    real_figures = performance.figures

    def figures_failing_for_alpha(session, seller_id, start, end):  # type: ignore[no-untyped-def]
        if str(seller_id) == bazaar.a_id:
            raise RuntimeError("a broken figure for Alpha only")
        return real_figures(session, seller_id, start, end)

    next_week = datetime.now(UTC) + timedelta(days=7)
    monkeypatch.setattr(performance, "figures", figures_failing_for_alpha)
    with session_scope() as session:
        assert performance.send_weekly_reports(session, next_week) == 1  # Beta only
    db.rollback()
    assert list(db.scalars(select(SellerWeeklyReport.seller_id))) == [uuid.UUID(bazaar.b_id)]
    beta_told = db.scalars(
        select(Notification).where(Notification.template == "seller.weekly_report")
    ).all()
    assert [n.params["seller_id"] for n in beta_told] == [bazaar.b_id]

    # Fixed, the next run sends Alpha's, and Beta's is not sent twice.
    monkeypatch.setattr(performance, "figures", real_figures)
    with session_scope() as session:
        assert performance.send_weekly_reports(session, next_week) == 1
    db.rollback()
    assert db.scalar(select(func.count()).select_from(SellerWeeklyReport)) == 2
