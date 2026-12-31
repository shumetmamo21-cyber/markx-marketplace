"""D-189, Part 3: bills and settled problems stay fair. The days for the rest of a bill are given once,
staff can give more time, the count of "nothing is here" begins again with money, and staff hear of a
shop whose goods are often wrong.

Every test here fails on the code before D-189."""

from __future__ import annotations

import uuid
from datetime import UTC, date, datetime, time, timedelta
from typing import Any

import pytest
from sqlalchemy import func, select, text, update
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from markx.accounts.models import StaffRole
from markx.audit.models import AuditLog
from markx.billing import payments
from markx.billing import service as billing
from markx.billing.models import BillMoreTime, BillPayment
from markx.core.brand import BRAND, BRAND_AM
from markx.notifications import order_email, order_email_texts, texts
from markx.offers.models import Offer
from markx.ops import waiting
from markx.orders import went_wrong
from markx.orders.deadlines import ADDIS_ABABA
from markx.orders.models import SellerOrder
from markx.sellers.models import Seller
from markx.telegram_bot.service import offer_ref
from markx.trust.models import DisputeCase
from tests.api.test_d175_a_shop_pays_its_bill import (
    DECEMBER,
    FEE,
    NOVEMBER,
    _age,
    _answer,
    _draft,
    _of,
    _paused,
    _say,
    _sent,
    _shop_reads,
    _today,
    _told,
    _work,
)
from tests.api.test_d187_words_that_are_true import _of_template
from tests.api.test_telegram_bot import OWNER_TG, _connect
from tests.api.test_telegram_bot import _say as _say_bot
from tests.bazaar import A_PHONE, Bazaar
from tests.conftest import ApiClient, error_code
from tests.factories import add_to_cart, checkout, staff_client
from tests.money import say_where_shops_pay

DAY = timedelta(days=1)


@pytest.fixture
def bazaar(db: Session) -> Bazaar:
    made = Bazaar(db, stock=60)
    say_where_shops_pay(db)
    return made


@pytest.fixture
def finance(db: Session, bazaar: Bazaar) -> ApiClient:
    return staff_client(db, "0911000772", StaffRole.FINANCE)


def _part(finance: ApiClient, bill: str, amount: int, seen: int) -> None:
    """Staff write a part down that nobody has announced."""
    body = {"method": "telebirr", "amount_santim": amount, "seen_santim": seen}
    written = finance.post(f"/admin/bills/{bill}/paid", json=body)
    assert written.status_code == 200, written.text


def _more(finance: ApiClient, bill: str, ahead: int = 5, words: str = "Until your new goods sell.") -> Any:  # fmt: skip
    until = (_today() + timedelta(days=ahead)).isoformat()
    return finance.post(f"/admin/bills/{bill}/more-time", json={"until": until, "words": words})


def _at(ahead: int, hour: int, minute: int = 0) -> datetime:
    return datetime.combine(_today() + timedelta(days=ahead), time(hour, minute), ADDIS_ABABA)


def _parts(db: Session) -> dict[str, int]:
    kinds = ("part", "part_open_again", "part_still_stopped", "part_another_stops")
    return {one: count for one in kinds if (count := _told(db, f"bill.{one}"))}


def _stopped_bill(bazaar: Bazaar, db: Session, finance: ApiClient) -> str:
    bill = _sent(finance, db, bazaar.a_id)
    _age(db, bill, 22)
    assert _work(db) == 2
    assert _paused(db, bazaar.a_id)
    return bill


# -- 1: the days for the rest, once for each bill ----------------------------------------------------


def test_only_the_first_part_gives_days_for_the_rest_and_starts_new_orders_again(
    bazaar: Bazaar, db: Session, finance: ApiClient
) -> None:
    bill = _stopped_bill(bazaar, db, finance)
    _part(finance, bill, 20_000, 0)
    first = _of(db, bill)
    days = (first.rest_due_at, first.no_pause_before)
    assert first.rest_due_at is not None
    assert not _paused(db, bazaar.a_id)
    assert _parts(db) == {"part_open_again": 1}
    assert datetime.fromisoformat(_shop_reads(bazaar, bill)["stops_from"]) == first.rest_due_at
    # The second part, however small, is money and no new day: before the days are over,
    _part(finance, bill, 100, 20_000)
    row = _of(db, bill)
    assert (row.came_santim, row.rest_due_at, row.no_pause_before) == (20_100, *days)
    assert _parts(db) == {"part_open_again": 1, "part": 1}
    assert _work(db, first.rest_due_at - timedelta(minutes=1)) == 0
    assert _work(db, first.rest_due_at + timedelta(minutes=1)) == 1  # the pause; no reminder
    assert _paused(db, bazaar.a_id)
    # and after them: the shop reads that its new orders stay stopped, and what starts them.
    _part(finance, bill, 100, 20_100)
    row = _of(db, bill)
    assert (row.rest_due_at, row.no_pause_before, row.paused_at is None) == (*days, False)
    assert _paused(db, bazaar.a_id)
    assert _parts(db) == {"part_open_again": 1, "part": 1, "part_still_stopped": 1}
    (told,) = _of_template(db, "bill.part_still_stopped")
    assert order_email.still_true(db, told.template, dict(told.params), datetime.now(UTC))
    assert order_email.as_it_stands(db, told.template, dict(told.params)) == told.template
    said = texts.render_telegram(told.template, told.params, "en")
    assert "stay stopped" in said
    assert "once the rest is paid" in said
    # A part that the shop announces is one too: its word lifts the pause, by its own rule, and the
    # answer gives no new day.
    assert _say(bazaar.a, bazaar.a_id, bill, 300).status_code == 200
    assert not _paused(db, bazaar.a_id)
    assert _answer(finance, bill, "all").status_code == 200
    row = _of(db, bill)
    assert (row.came_santim, row.rest_due_at, row.no_pause_before) == (20_500, *days)
    # The rest: everything goes on, and one message says both.
    _part(finance, bill, FEE - 20_500, 20_500)
    assert (_of(db, bill).status, _paused(db, bazaar.a_id)) == ("paid", False)
    assert not order_email.still_true(db, told.template, dict(told.params), datetime.now(UTC))


def test_a_first_part_that_came_from_an_earlier_bill_is_the_first_part(
    bazaar: Bazaar, db: Session, finance: ApiClient
) -> None:
    first, second = _sent(finance, db, bazaar.a_id), _sent(finance, db, bazaar.a_id, NOVEMBER)
    _age(db, second, 22)
    assert _work(db) == 2
    assert _say(bazaar.a, bazaar.a_id, first, FEE + 10_000).status_code == 200
    assert _answer(finance, first, "all").status_code == 200
    row = _of(db, second)
    days = (row.rest_due_at, row.no_pause_before)
    assert (row.came_santim, row.paused_at, None in days) == (10_000, None, False)
    _part(finance, second, 5_000, 10_000)
    row = _of(db, second)
    assert (row.came_santim, row.rest_due_at, row.no_pause_before) == (15_000, *days)
    # Off a third bill comes something only when it is sent: that is before its days, not instead of
    # them. The first part that is paid for it gives them.
    _part(finance, second, FEE - 15_000 + 700, 15_000)
    third = _sent(finance, db, bazaar.a_id, DECEMBER)
    assert (_of(db, third).came_santim, _of(db, third).rest_due_at) == (700, None)
    _part(finance, third, 300, 700)
    assert _of(db, third).rest_due_at is not None


def test_a_later_part_of_a_bill_that_is_due_is_followed_by_no_reminder(
    bazaar: Bazaar, db: Session, finance: ApiClient
) -> None:
    """Its last day came while staff had not looked: the answer says that it is due."""
    bill = _sent(finance, db, bazaar.a_id)
    _part(finance, bill, 5_000, 0)
    assert _say(bazaar.a, bazaar.a_id, bill, 200).status_code == 200
    _age(db, bill, 30)
    db.execute(text("update seller_bills set rest_due_at = due_at, no_pause_before = due_at"))
    db.commit()
    assert _work(db) == 0  # staff have not looked
    assert _answer(finance, bill, "all").status_code == 200
    assert (_of(db, bill).reminded_at, _of(db, bill).told_at is None) == (None, False)
    assert _work(db) == 1
    assert (_paused(db, bazaar.a_id), _told(db, "bill.overdue")) == (True, 0)


def test_a_part_says_that_another_bill_stops_the_shop_too(
    bazaar: Bazaar, db: Session, finance: ApiClient
) -> None:
    old, new = _sent(finance, db, bazaar.a_id), _sent(finance, db, bazaar.a_id, NOVEMBER)
    for bill in (old, new):
        _age(db, bill, 22)
    assert _work(db) == 4
    _part(finance, new, 5_000, 0)  # its first: this one stops nothing now, and the other does
    assert _paused(db, bazaar.a_id)
    assert _parts(db) == {"part_another_stops": 1}
    (told,) = _of_template(db, "bill.part_another_stops")
    now = datetime.now(UTC)
    assert order_email.still_true(db, told.template, dict(told.params), now)
    assert order_email.as_it_stands(db, told.template, dict(told.params)) == told.template
    assert order_email.as_it_stands(db, "bill.part_still_stopped", dict(told.params)) == "bill.part"
    for language, words in (
        ("en", f"another {BRAND} fee bill is unpaid"),
        ("am", f"ሌላ የ{BRAND_AM} ክፍያ"),
    ):
        assert words in texts.render_telegram(told.template, told.params, language)
    # The other one is paid: they go on, and the message is not true any more.
    _part(finance, old, FEE, 0)
    assert not _paused(db, bazaar.a_id)
    assert order_email.still_true(db, told.template, dict(told.params), now)
    assert order_email.as_it_stands(db, told.template, dict(told.params)) == "bill.part"


# -- 1: more time ------------------------------------------------------------------------------------


def test_more_time_ends_the_pause_and_the_bill_is_due_on_that_day(
    bazaar: Bazaar, db: Session, finance: ApiClient
) -> None:
    bill = _stopped_bill(bazaar, db, finance)
    assert _of(db, bill).reminded_at is not None
    given = _more(finance, bill, 5, "  Until your\n new goods sell. ")
    assert given.status_code == 200, given.text
    assert (_paused(db, bazaar.a_id), _of(db, bill).paused_at) == (False, None)
    # Told once: with it, that new orders go on. Whoever handles the orders hears of that as ever.
    kinds = ("more_time", "more_time_open_again", "more_time_still_stopped", "resumed")
    assert [_told(db, f"bill.{one}") for one in kinds] == [0, 1, 0, 0]
    # The shop reads the day and the word, and so do staff.
    until = _today() + timedelta(days=5)
    for page in (_shop_reads(bazaar, bill), finance.get(f"/admin/bills/{bill}").json()["bill"]):
        (more,) = page["more_time"]
        assert (more["until"], more["words"]) == (until.isoformat(), "Until your new goods sell.")
        assert datetime.fromisoformat(page["due_at"]) == _at(5, 8)
        assert page["reminded_at"] is None
    assert datetime.fromisoformat(_shop_reads(bazaar, bill)["stops_from"]) == _at(6, 8)
    # And the shop's first page knows until when the time was given: no day too late before that.
    fees = bazaar.a.get(f"/seller/{bazaar.a_id}/summary").json()["fees"]
    assert datetime.fromisoformat(fees["due_at"]) == _at(5, 8)
    assert fees["time_given_until"] == until.isoformat()
    # Nothing before that day; at eight in the morning of it the reminder, once more; and the pause at
    # eight on the morning after.
    assert _work(db, _at(5, 7, 59)) == 0
    assert _work(db, _at(5, 8)) == 1
    assert _told(db, "bill.overdue") == 2
    assert _work(db, _at(6, 7, 59)) == 0
    assert not _paused(db, bazaar.a_id)
    assert _work(db, _at(6, 8)) == 1
    assert _paused(db, bazaar.a_id)
    # It is written down who gave it, and nobody can change it.
    db.rollback()
    (log,) = db.scalars(select(AuditLog).where(AuditLog.action == "bill.more_time"))
    assert log.after == {"until": until.isoformat(), "words": "Until your new goods sell."}
    row = db.scalars(select(BillMoreTime)).one()
    assert row.given_by_user_id == log.actor_user_id
    for change in (
        "update seller_bill_more_time set until = until + 1",
        "delete from seller_bill_more_time",
    ):
        with pytest.raises(DBAPIError):
            db.execute(text(change))
        db.rollback()


def test_which_day_and_which_words(bazaar: Bazaar, db: Session, finance: ApiClient) -> None:
    bill = _sent(finance, db, bazaar.a_id)  # due in fourteen days
    due = _of(db, bill).due_at
    assert due is not None
    # Without a part and without more time it is the rule of the settings: seven days after its day.
    assert datetime.fromisoformat(_shop_reads(bazaar, bill)["stops_from"]) == due + 7 * DAY
    for ahead in (0, 1, 14, billing.MORE_TIME_AT_MOST + 1):
        refused = _more(finance, bill, ahead)
        assert (refused.status_code, error_code(refused)) == (422, "bill_more_time_day"), ahead
    details = _more(finance, bill, 14).json()["error"]["details"]
    assert details == {
        "first_day": (_today() + timedelta(days=15)).isoformat(),
        "last_day": (_today() + timedelta(days=30)).isoformat(),
    }
    assert error_code(_more(finance, bill, 15, "  a  ")) == "bill_more_time_words"
    assert error_code(_more(finance, bill, 15, "a" * 501)) == "validation_failed"
    assert _of(db, bill).more_time_at is None
    # The page of the staff knows these days, and that of the shop needs none.
    page = finance.get(f"/admin/bills/{bill}").json()["bill"]
    assert [page["more_time_first"], page["more_time_last"]] == list(details.values())
    assert _shop_reads(bazaar, bill)["more_time_first"] is None
    # Worked out by the clock of the request, as the refusal is.
    tomorrow = billing.staff_bill(db, uuid.UUID(bill), datetime.now(UTC) + DAY)
    assert tomorrow["more_time_last"] == _today() + timedelta(days=31)
    # At the edges it is given; a second time only for a later day.
    assert _more(finance, bill, 15, "abc").status_code == 200
    assert _told(db, "bill.more_time") == 1
    # The same press once more, whose answer was lost, changes nothing and tells nobody again.
    assert _more(finance, bill, 15, "abc").status_code == 200
    assert (len(_shop_reads(bazaar, bill)["more_time"]), _told(db, "bill.more_time")) == (1, 1)
    assert error_code(_more(finance, bill, 15)) == "bill_more_time_day"
    assert _more(finance, bill, 30, "a" * 500).status_code == 200
    assert [one["words"][:3] for one in _shop_reads(bazaar, bill)["more_time"]] == ["aaa", "abc"]
    assert finance.get(f"/admin/bills/{bill}").json()["bill"]["more_time_first"] is None
    # A bill past its day: from tomorrow on, not from today.
    late = _sent(finance, db, bazaar.a_id, NOVEMBER)
    _age(db, late, 16)
    assert error_code(_more(finance, late, 0)) == "bill_more_time_day"
    assert _more(finance, late, 1).status_code == 200
    # It pauses no earlier than it would have: a day that is near takes nothing away.
    assert _work(db, _at(1, 8)) == 1  # the reminder
    due = _of(db, late).due_at
    assert due is not None
    assert _work(db, due + timedelta(days=7) - timedelta(minutes=1)) == 0
    assert _work(db, due + timedelta(days=7)) == 1


def test_who_gives_more_time_and_for_which_bill(
    bazaar: Bazaar, db: Session, finance: ApiClient
) -> None:
    bill = _sent(finance, db, bazaar.a_id)
    support = staff_client(db, "0911000771", StaffRole.SUPPORT)
    assert _more(support, bill, 20).status_code == 403
    assert _more(bazaar.a, bill, 20).status_code == 403
    # Nobody gives it to a shop of their own.
    db.execute(
        text("insert into seller_members (id, seller_id, user_id, role, is_active) "
             "select gen_random_uuid(), :shop, u.id, 'manager', true from users u "
             "where u.phone = '+251911000772'"),
        {"shop": bazaar.a_id},
    )  # fmt: skip
    db.commit()
    own = _more(finance, bill, 20)
    assert (own.status_code, error_code(own)) == (403, "conflict_of_interest")
    assert db.scalar(select(func.count()).select_from(BillMoreTime)) == 0
    admin = bazaar.staff
    for month, total, sent, why in (
        (NOVEMBER, FEE, False, "bill_not_sent"),
        (DECEMBER, 0, True, "bill_nothing_to_pay"),
        (date(2027, 1, 1), FEE, True, "bill_already_paid"),
    ):
        other = (_sent(admin, db, bazaar.b_id, month, total) if sent
                 else _draft(db, bazaar.b_id, month, total))  # fmt: skip
        if why == "bill_already_paid":
            paid = admin.post(f"/admin/bills/{other}/paid", json={"method": "telebirr"})
            assert paid.status_code == 200, paid.text
        refused = _more(admin, other, 20)
        assert (refused.status_code, error_code(refused)) == (409, why)
    assert error_code(_more(admin, str(uuid.uuid4()), 20)) == "bill_not_found"


def test_more_time_for_one_bill_says_that_another_one_still_stops_the_shop(
    bazaar: Bazaar, db: Session, finance: ApiClient
) -> None:
    old, new = _sent(finance, db, bazaar.a_id), _sent(finance, db, bazaar.a_id, NOVEMBER)
    for bill in (old, new):
        _age(db, bill, 22)
    assert _work(db) == 4
    assert [_shop_reads(bazaar, one)["another_stops"] for one in (old, new)] == [True, True]
    assert _more(finance, old).status_code == 200
    assert _paused(db, bazaar.a_id)
    assert [_shop_reads(bazaar, one)["another_stops"] for one in (old, new)] == [False, False]
    (told,) = _of_template(db, "bill.more_time_still_stopped")
    now = datetime.now(UTC)
    params = dict(told.params)

    def now_it_says(kind: str) -> str:
        assert order_email.still_true(db, f"bill.{kind}", params, now)
        return order_email.as_it_stands(db, f"bill.{kind}", params).removeprefix("bill.")

    kinds = ("more_time", "more_time_open_again", "more_time_still_stopped")
    assert [now_it_says(one) for one in kinds] == ["more_time", "more_time", kinds[2]]
    assert _more(finance, new).status_code == 200
    assert not _paused(db, bazaar.a_id)
    # One that went out late says what is so by then.
    db.rollback()
    assert [now_it_says(one) for one in kinds] == ["more_time", kinds[1], "more_time"]
    (told,) = _of_template(db, "bill.more_time_open_again")
    assert order_email.still_true(db, told.template, dict(told.params), now)
    # Once the day is there, or the bill is paid, it is no news.
    assert not order_email.still_true(db, told.template, dict(told.params), _at(5, 8))
    _part(finance, new, FEE, 0)
    assert not order_email.still_true(db, told.template, dict(told.params), now)


def test_a_closed_shop_gets_more_time_and_reads_nothing_of_its_orders(
    bazaar: Bazaar, db: Session, finance: ApiClient
) -> None:
    bill = _sent(finance, db, bazaar.a_id)
    db.execute(update(Seller).where(Seller.id == uuid.UUID(bazaar.a_id)).values(status="closed"))
    db.commit()
    _age(db, bill, 22)
    assert _work(db) == 2
    assert _more(finance, bill, 5, "Pay when you are back.").status_code == 200
    assert _told(db, "bill.more_time") == 1
    assert _told(db, "bill.more_time_open_again") + _told(db, "bill.more_time_still_stopped") == 0
    (owed,) = bazaar.a.get("/seller/owed").json()["bills"]
    assert owed["more_time"][0]["words"] == "Pay when you are back."
    assert datetime.fromisoformat(owed["due_at"]) == _at(5, 8)
    # And it hears once more that it is due, and that it is unpaid.
    assert _work(db, _at(5, 8)) == 1
    assert _work(db, _at(6, 8)) == 1
    assert (_told(db, "bill.overdue_closed"), _told(db, "bill.unpaid_closed")) == (2, 2)


def test_more_time_and_the_days_for_the_rest_do_not_shorten_each_other(
    bazaar: Bazaar, db: Session, finance: ApiClient
) -> None:
    bill = _stopped_bill(bazaar, db, finance)
    assert _more(finance, bill, 10).status_code == 200
    # The first part gives its days all the same; the later of the two counts.
    _part(finance, bill, 5_000, 0)
    row = _of(db, bill)
    assert row.rest_due_at is not None
    assert (row.pay_by, row.no_pause_before) == (_at(10, 8), _at(11, 8))
    other = _sent(finance, db, bazaar.b_id)
    _age(db, other, 22)
    assert _more(finance, other, 1).status_code == 200
    _part(finance, other, 5_000, 0)
    row = _of(db, other)
    assert row.pay_by == row.rest_due_at == row.no_pause_before
    assert row.rest_due_at is not None
    assert row.rest_due_at > _at(1, 8)
    # The first page of the shop says the later day too.
    fees = bazaar.a.get(f"/seller/{bazaar.a_id}/summary").json()["fees"]
    assert datetime.fromisoformat(fees["due_at"]) == _at(10, 8)


# -- 2: "nothing is here", counted from the money that came last ---------------------------------------


def test_when_money_came_the_count_of_nothing_begins_again(
    bazaar: Bazaar, db: Session, finance: ApiClient
) -> None:
    bill = _stopped_bill(bazaar, db, finance)
    for reference in ("BFG7H2K1LM", "BFG7H2K1LN"):
        assert _say(bazaar.a, bazaar.a_id, bill, reference=reference).status_code == 200
        assert _answer(finance, bill, "nothing", words="Nothing of it.").status_code == 200
    assert _shop_reads(bazaar, bill)["saying_holds_pause"] is False
    _part(finance, bill, 5_000, 0)
    assert _shop_reads(bazaar, bill)["saying_holds_pause"] is True
    rest = _of(db, bill).rest_due_at
    assert rest is not None
    assert _work(db, rest + timedelta(minutes=1)) == 1
    # It pauses again, and says "I have paid" with the press that starts new orders again.
    assert (_told(db, "bill.paused"), _told(db, "bill.paused_nothing_came")) == (2, 0)
    said = _say(bazaar.a, bazaar.a_id, bill, 100, "BFG7H2K1LP")
    assert said.json()["bill"]["claim_holds_pause"] is True
    assert not _paused(db, bazaar.a_id)
    # The first "nothing" after the money leaves a day to correct the reference, as the very first.
    before = datetime.now(UTC)
    assert _answer(finance, bill, "nothing", words="Nothing of it.").status_code == 200
    db.execute(text("update seller_bills set due_at = due_at - interval '9 days', "
                    "rest_due_at = rest_due_at - interval '9 days'"))  # fmt: skip
    db.commit()
    held = _of(db, bill).no_pause_before
    assert held is not None
    assert held >= before + payments.AFTER_NOTHING
    assert _shop_reads(bazaar, bill)["saying_holds_pause"] is True
    assert _say(bazaar.a, bazaar.a_id, bill, 100, "BFG7H2K1LQ").status_code == 200
    assert _answer(finance, bill, "nothing", words="Nothing of it.").status_code == 200
    assert _shop_reads(bazaar, bill)["saying_holds_pause"] is False


def test_what_came_from_another_bill_begins_the_count_again_too(
    bazaar: Bazaar, db: Session, finance: ApiClient
) -> None:
    first, second = _sent(finance, db, bazaar.a_id), _sent(finance, db, bazaar.a_id, NOVEMBER)
    for reference in ("BFG7H2K1LM", "BFG7H2K1LN"):
        assert _say(bazaar.a, bazaar.a_id, second, reference=reference).status_code == 200
        assert _answer(finance, second, "nothing", words="Nothing of it.").status_code == 200
    # Money for another bill is none for this one.
    _part(finance, first, 5_000, 0)
    assert _shop_reads(bazaar, second)["saying_holds_pause"] is False
    _part(finance, first, FEE, 5_000)
    assert _of(db, second).came_santim == 5_000
    assert _shop_reads(bazaar, second)["saying_holds_pause"] is True


def test_the_order_of_what_is_written_down_is_that_of_the_lock(
    bazaar: Bazaar, db: Session, finance: ApiClient
) -> None:
    """A press whose clock was read first and that waited for the other one comes after it."""
    from tests.db.test_d175_two_at_once import _who

    bill = _sent(finance, db, bazaar.a_id)
    staff = _who(db, "0911000772", "staff")
    early = datetime.now(UTC)
    for reference in ("BFG7H2K1LM", "BFG7H2K1LN"):
        assert _say(bazaar.a, bazaar.a_id, bill, reference=reference).status_code == 200
        assert _answer(finance, bill, "nothing", words="Nothing of it.").status_code == 200
    db.rollback()
    payments.write_down(
        db, staff, uuid.UUID(bill), method="telebirr", reference=None, amount_santim=100,
        seen_santim=0, now=early,
    )  # fmt: skip
    db.commit()
    assert _shop_reads(bazaar, bill)["saying_holds_pause"] is True
    assert db.scalar(select(BillPayment.created_at)) > early


# -- the words -----------------------------------------------------------------------------------------


def test_every_new_message_says_it_in_both_languages_and_without_a_sum() -> None:
    params = {"seller_id": str(uuid.uuid4()), "bill_id": str(uuid.uuid4()), "month": "2026-10-01"}
    for kind in ("part_still_stopped", "part_another_stops", "more_time", "more_time_open_again",
                 "more_time_still_stopped"):  # fmt: skip
        template = f"bill.{kind}"
        assert template in order_email_texts.BY_EMAIL
        for language in ("en", "am"):
            said = texts.render_telegram(template, params, language)
            assert "{" not in said
            assert "2026" not in said
            assert order_email_texts.subject(template, "", language)
            stopped = {"en": "stay stopped", "am": "እንደቆሙ ናቸው"}[language]
            assert (stopped in said) == ("stop" in kind)


# -- 3: a shop whose goods are often wrong -----------------------------------------------------------


class Sales:
    """Orders of one shop that were handed over, and some that ended with a problem."""

    def __init__(self, bazaar: Bazaar, db: Session) -> None:
        self.bazaar, self.db = bazaar, db
        self.buyer, self.address = bazaar.buyer()

    def one(self, decision: str | None = None, **more: Any) -> str:
        shop, shop_id = self.bazaar.a, self.bazaar.a_id
        add_to_cart(self.buyer, self.bazaar.a128["id"])
        placed = checkout(self.buyer, self.address, {"alpha": "shop_collection"})
        assert placed.status_code == 201, placed.text
        order, part = placed.json()["id"], placed.json()["seller_orders"][0]["id"]
        for step in ("confirm", "ready"):
            assert shop.post(f"/seller/{shop_id}/orders/{part}/{step}", json={}).status_code == 200
        code = self.buyer.get(f"/me/orders/{order}").json()["seller_orders"][0]["handover_code"]
        handed = shop.post(f"/seller/{shop_id}/orders/{part}/handover", json={"code": code})
        assert handed.status_code == 200, handed.text
        if decision is None:
            assert self.buyer.post(f"/me/orders/{order}/seller-orders/{part}/confirm-received").status_code == 200  # fmt: skip
        else:
            self.reports(order, part)
            if decision != "open":
                self.ends(part, decision, **more)
        return str(part)

    def reports(self, order: str, part: str) -> None:
        said = self.buyer.post(
            f"/me/orders/{order}/seller-orders/{part}/problem",
            json={"problem_type": "damaged", "description": "The screen is cracked."},
        )
        assert said.status_code == 200, said.text

    def ends(self, part: str, decision: str, **more: Any) -> None:
        decided = self.bazaar.staff.post(
            f"/admin/orders/seller-orders/{part}/resolve-problem",
            json={"decision": decision, "reason": "The photos show it.", **more},
        )
        assert decided.status_code == 200, decided.text

    def listed(self) -> list[dict[str, Any]]:
        page = self.bazaar.staff.get("/admin/offers/shops-to-call")
        assert page.status_code == 200, page.text
        return list(page.json()["shops"])

    def today(self) -> int:
        found = self.bazaar.staff.get("/admin/today").json()["waiting"]
        return next((one["count"] for one in found if one["key"] == "shops_to_call"), 0)


def test_a_shop_is_called_when_three_of_fourteen_were_wrong_and_not_of_fifteen(
    bazaar: Bazaar, db: Session
) -> None:
    sales = Sales(bazaar, db)
    sales.one()
    sales.one("another_piece")
    sales.one("part_back", amount_santim=300_000)
    # Two of three are more than one in five, and not yet three.
    assert (sales.listed(), sales.today()) == ([], 0)
    # One that ended with nothing, and one that is still open, are orders and not wrong ones.
    sales.one("no_action")
    still = sales.one("open")
    assert sales.listed() == []
    sales.ends(still, "seller_refunded")
    (shop,) = sales.listed()
    total = db.scalar(select(SellerOrder.total_santim).where(SellerOrder.id == uuid.UUID(still)))
    assert shop["wrong_goods"] == {
        "delivered": 5, "all_back": 1, "part_back": 1, "another_piece": 1,
        "given_back_santim": 300_000 + (total or 0),
    }  # fmt: skip
    assert (shop["store_name"], shop["hidden"], shop["told_on"]) == ("Alpha", 0, None)
    assert shop["contact_phone"]
    assert sales.today() == 1
    # Three of fourteen are more than one in five; three of fifteen are exactly that, and not more.
    for _ in range(9):
        sales.one()
    (shop,) = sales.listed()
    assert shop["wrong_goods"]["delivered"] == 14
    sales.one()
    assert (sales.listed(), sales.today()) == ([], 0)
    assert bazaar.staff.get(f"/admin/sellers/{bazaar.a_id}").json()["ended"]["delivered"] == 15


def test_what_is_older_than_thirty_days_counts_no_more_and_a_shop_stands_there_once(
    bazaar: Bazaar, db: Session
) -> None:
    sales = Sales(bazaar, db)
    parts = [sales.one("another_piece") for _ in range(3)]
    db.rollback()
    counted = waiting.what_waits(
        db, datetime.now(UTC), user_id=uuid.uuid4(), role=StaffRole.SUPPORT.value
    )
    # The morning message counts the same list, since the third of them ended so.
    assert [(w.key, w.count, w.since, w.path) for w in counted] == [
        ("shops_to_call", 1, _today(), "shops-to-call")
    ]
    # It is called about more than one thing, and stands there once.
    db.execute(update(Seller).where(Seller.id == uuid.UUID(bazaar.a_id)).values(
        away_since=datetime.now(UTC), away_by="markx"))  # fmt: skip
    db.commit()
    (shop,) = sales.listed()
    assert (shop["wrong_goods"]["another_piece"], shop["away_since"] is None) == (3, False)
    assert sales.today() == 1
    db.execute(update(Seller).where(Seller.id == uuid.UUID(bazaar.a_id)).values(
        away_since=None, away_by=None))  # fmt: skip
    db.commit()
    # By the day on which it was handed over, not by the day on which the problem ended.
    now = datetime.now(UTC)
    for ago, there in ((timedelta(days=30) - timedelta(minutes=5), 1), (timedelta(days=30), 0)):
        db.execute(
            update(SellerOrder).where(SellerOrder.id == uuid.UUID(parts[0]))
            .values(delivered_at=now - ago)
        )  # fmt: skip
        db.commit()
        assert (len(sales.listed()), sales.today()) == (there, there)
    # Of all time they stay on the staff's page of the shop.
    ended = bazaar.staff.get(f"/admin/sellers/{bazaar.a_id}").json()["ended"]
    assert (ended["delivered"], ended["another_piece"], ended["given_back_santim"]) == (3, 3, 0)
    # Nobody calls a shop about it that is closed.
    db.execute(update(SellerOrder).values(delivered_at=now))
    db.commit()
    assert len(sales.listed()) == 1
    db.execute(update(Seller).where(Seller.id == uuid.UUID(bazaar.a_id)).values(status="closed"))
    db.commit()
    assert (sales.listed(), sales.today()) == ([], 0)


def test_the_way_to_the_problems_of_one_shop(bazaar: Bazaar, db: Session) -> None:
    sales = Sales(bazaar, db)
    ended = sales.one("part_back", amount_santim=300_000)
    waits = sales.one("open")
    route = "/admin/orders/problems"
    rows = bazaar.staff.get(route, params={"seller_id": bazaar.a_id}).json()
    # The newest first, ended ones too, with how and how much.
    assert [one["seller_order_id"] for one in rows] == [waits, ended]
    assert [(one["stage"], one["decision"], one["given_back_santim"]) for one in rows] == [
        ("shop", None, 0), ("done", "part_back", 300_000),
    ]  # fmt: skip
    assert (rows[1]["store_name"], rows[1]["ended_at"] is None) == ("Alpha", False)
    assert bazaar.staff.get(route, params={"seller_id": bazaar.b_id}).json() == []
    assert bazaar.staff.get(route).json() == []  # nothing waits for staff
    assert bazaar.a.get(route, params={"seller_id": bazaar.a_id}).status_code == 403
    page = bazaar.staff.get(f"/admin/sellers/{bazaar.a_id}").json()["ended"]
    assert page == {
        "delivered": 2, "all_back": 0, "part_back": 1, "another_piece": 0,
        "given_back_santim": 300_000,
    }  # fmt: skip
    db.rollback()
    assert went_wrong.of_shop(db, uuid.UUID(bazaar.b_id)).delivered == 0
    assert db.scalar(select(func.count()).select_from(DisputeCase)) == 2


# -- 5: amounts as people type them --------------------------------------------------------------------


def test_the_bot_reads_a_price_as_people_type_it_and_guesses_none(
    bazaar: Bazaar, db: Session, telegram_linking: object
) -> None:
    _connect(db, A_PHONE, OWNER_TG, "en")
    offer_id = uuid.UUID(bazaar.a128["id"])
    ref = offer_ref(offer_id)

    def price() -> int:
        db.rollback()
        return int(db.scalar(select(Offer.price_santim).where(Offer.id == offer_id)) or 0)

    for typed, santim in (
        ("19,500", 1_950_000), ("19 600", 1_960_000), ("19700 ብር", 1_970_000),
        ("19800 birr", 1_980_000), ("19፣900.5", 1_990_050), ("ETB 20,000", 2_000_000),
    ):  # fmt: skip
        assert _say_bot(OWNER_TG, f"/price {ref} {typed}")["text"].startswith("✅"), typed
        assert price() == santim
    for typed in ("1.500", "20 00", "1,500,50", "2000 or 3000", "12,50", "20፣5"):
        said = _say_bot(OWNER_TG, f"/price {ref} {typed}")["text"]
        assert "nothing has changed" in said, typed
        assert "1,500" in said
        assert price() == 2_000_000
