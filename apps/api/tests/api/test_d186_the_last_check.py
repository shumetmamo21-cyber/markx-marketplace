"""What the last check of D-182 to D-185 found (D-186)."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

import pytest
from sqlalchemy.orm import Session as DbSession

from markx.kept import news as kept_news
from markx.notifications import texts
from markx.orders import last_days, limits, service
from markx.orders.models import KeptOrderNews, Order
from markx.worker import outbox
from tests import telegram_play
from tests.api.test_d119_email_sign_in import TG, TG_PHONE, _connect_telegram
from tests.api.test_d171_open_closed_away import _day, _say
from tests.api.test_d183_nobody_gets_stuck import older, orders, with_email
from tests.api.test_d184_the_clock_and_who_is_told import (
    DAY,
    NAMES,
    _accepted,
    _order,
    _run,
    _told,
    at,
)
from tests.bazaar import Bazaar
from tests.conftest import ApiClient, error_code


@pytest.fixture
def bazaar(db: DbSession, telegram_linking: Any) -> Bazaar:
    made = Bazaar(db, stock=60)
    outbox.drain(limit=None)
    return made


def _reminders(db: DbSession) -> dict[str, dict[str, Any]]:
    kinds = (last_days.PICK_UP_WAITS, last_days.PICK_UP_LAST, last_days.PICK_UP_LAST_FOR_SELLER)
    return dict(_told(db, *kinds))


def test_a_reminder_to_pick_up_on_a_day_of_rest_says_until_when_the_shop_is_closed(
    bazaar: Bazaar,
    db: DbSession,
) -> None:
    _say(bazaar.a, bazaar.a_id, [DAY] * 7)
    order = _order(bazaar, "shop_collection")
    _accepted(bazaar, order["part"], at(0, "00:01"), ready=at(0, "00:02"))
    for ahead in (2, 11, 12):
        put = bazaar.staff.put(f"/admin/rest-days/{_day(ahead)}", json=NAMES)
        assert put.status_code == 200
    assert _run(db, service.remind_of_the_last_days, at(2, "12:00")) == 1
    waits = _reminders(db)[last_days.PICK_UP_WAITS]
    assert (waits["closed_until"], waits["last_day"]) == (at(3, "08:30").isoformat(), _day(13))
    opens = at(3, "08:30")
    said = texts.render_telegram(last_days.PICK_UP_WAITS, waits, "en")
    assert f"The shop is closed until {opens:%A}, {opens.day} {opens:%B} at 8:30." in said
    assert "ድረስ ዝግ ነው።" in texts.render_telegram(last_days.PICK_UP_WAITS, waits, "am")
    # Two days before the end, with two days of rest: the buyer hears both, the shop its own.
    assert _run(db, service.remind_of_the_last_days, at(11, "12:00")) == 1
    told = _reminders(db)
    assert told[last_days.PICK_UP_LAST]["closed_until"] == at(13, "08:30").isoformat()
    assert "closed_until" not in told[last_days.PICK_UP_LAST_FOR_SELLER]


def test_a_guest_who_keeps_the_order_reads_it_too(
    bazaar: Bazaar,
    db: DbSession,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The words of a guest's message are filled when it goes out."""
    _say(bazaar.a, bazaar.a_id, [DAY] * 7)
    order = _order(bazaar, "shop_collection")
    _accepted(bazaar, order["part"], at(0, "00:01"), ready=at(0, "00:02"))
    news = KeptOrderNews(template=last_days.PICK_UP_WAITS, seller_order_id=uuid.UUID(order["part"]))
    whole = db.get_one(Order, uuid.UUID(order["id"]))
    for clock, until in (("20:00", at(1, "08:30").isoformat()), ("10:00", None)):

        class Then(datetime):
            @classmethod
            def now(cls, tz: Any = None, clock: str = clock) -> Any:
                return at(0, clock)

        monkeypatch.setattr(kept_news, "datetime", Then)
        assert kept_news._params(db, news, whole).get("closed_until") == until, clock


def test_while_the_shop_is_open_or_has_said_no_hours_the_reminder_is_as_it_was(
    bazaar: Bazaar,
    db: DbSession,
) -> None:
    # Bazaar's Alpha has said no hours.
    order = _order(bazaar, "shop_collection")
    _accepted(bazaar, order["part"], at(0, "00:01"), ready=at(0, "00:02"))
    assert _run(db, service.remind_of_the_last_days, at(2, "12:00")) == 1
    assert "closed_until" not in _reminders(db)[last_days.PICK_UP_WAITS]
    _say(bazaar.a, bazaar.a_id, [DAY] * 7)
    assert _run(db, service.remind_of_the_last_days, at(11, "10:00")) == 1
    said = _reminders(db)[last_days.PICK_UP_LAST]
    assert "closed_until" not in said
    assert "closed" not in texts.render_telegram(last_days.PICK_UP_LAST, said, "en")


def test_on_a_day_of_rest_a_shop_that_has_said_no_hours_is_closed_too(
    bazaar: Bazaar, db: DbSession
) -> None:
    order = _order(bazaar, "shop_collection")
    _accepted(bazaar, order["part"], at(0, "00:01"), ready=at(0, "00:02"))
    assert bazaar.staff.put(f"/admin/rest-days/{_day(2)}", json=NAMES).status_code == 200
    assert _run(db, service.remind_of_the_last_days, at(2, "12:00")) == 1
    until = datetime.fromisoformat(_reminders(db)[last_days.PICK_UP_WAITS]["closed_until"])
    # It opens with the next working day of MarkX's own hours.
    assert until >= at(3, "08:00")
    assert (until.hour, until.minute) == (8, 0)


@pytest.mark.founders_new_account_days
def test_connecting_telegram_confirms_no_number_and_signing_in_with_it_does(
    bazaar: Bazaar, db: DbSession
) -> None:
    """What the refusal of one more order names has to be what really ends the limit."""
    who = with_email(bazaar)
    client, _ = who
    _connect_telegram(client)
    older(db, client, 31)
    assert orders(bazaar, who).status_code == 201
    for lang in ("en", "am"):
        refused = orders(bazaar, who, lang)
        assert error_code(refused) == "new_buyer_too_many_open_orders"
        # With the one press for it since D-215, and the handover that ends it for good.
        details = refused.json()["error"]["details"]
        assert limits.WORDS["confirm_orders"][lang].format(orders=3) in details["words"]
        assert details["words"][-1] == limits.WORDS["once_known"][lang]
        assert details["confirm"]["button"] == limits.STEPS["button"][lang]
    telegram_play.sign_in(ApiClient(ip="198.51.100.80"), TG, TG_PHONE)
    assert orders(bazaar, who).status_code == 201
