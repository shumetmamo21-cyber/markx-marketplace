"""D-164: the point on the map from the buyer to the rider, who it was that said a delivery did not
work, and who took a parcel each time. Every test here fails on the code before D-164."""

from __future__ import annotations

from typing import Any

import pytest
from sqlalchemy import Engine, select, text
from sqlalchemy.orm import Session as DbSession

from markx.notifications.models import Notification
from markx.notifications.texts import render_telegram
from tests.api.test_d108_guest_checkout import _guest_order, _track
from tests.api.test_d161_the_rider_gets_a_link import ENDED, Road, _said
from tests.api.test_fulfilment import _mine, _part
from tests.api.test_telegram_bot import (
    OWNER_TG,
    _buttons,
    _connect,
    _press,
    _seller_order,
    _status,
)
from tests.bazaar import A_PHONE, Bazaar
from tests.conftest import ApiClient
from tests.factories import add_to_cart, checkout

POINT = {"latitude": 9.010203, "longitude": 38.761234}


@pytest.fixture
def bazaar(db: DbSession) -> Bazaar:
    return Bazaar(db)


def _on_the_way(bazaar: Bazaar, part: str, **rider: str) -> str:
    base = f"/seller/{bazaar.a_id}/orders/{part}"
    for step in ("confirm", "ready"):
        assert bazaar.a.post(f"{base}/{step}").status_code == 200
    assert bazaar.a.post(f"{base}/dispatch", json=rider).status_code == 200
    return str(bazaar.a.get(f"{base}/rider-link").json()["url"]).split("#")[1]


def _of_a_member(bazaar: Bazaar) -> tuple[ApiClient, str, dict[str, Any]]:
    buyer, address_id = bazaar.buyer(**POINT)
    add_to_cart(buyer, bazaar.a128["id"], 1)
    placed = checkout(buyer, address_id, {"alpha": "seller_rider"})
    assert placed.status_code == 201, placed.text
    return buyer, address_id, dict(placed.json())


# -- the point on the map -----------------------------------------------------------------------


@pytest.mark.parametrize("guest", [False, True])
def test_the_rider_sees_the_point_that_the_order_was_placed_with(
    bazaar: Bazaar, guest: bool
) -> None:
    if guest:
        _, placed = _guest_order(bazaar, **POINT)
        shown = _track(placed["tracking_path"])
        assert "latitude" not in str(shown), "whoever has the link of an order sees no place"
        part = shown["seller_orders"][0]["id"]
    else:
        buyer, address_id, order = _of_a_member(bazaar)
        part = order["seller_orders"][0]["id"]
        # Taken off the address again: the order keeps the point that it was placed with.
        without = buyer.delete(f"/me/addresses/{address_id}/map-point")
        assert without.status_code == 200, without.text
        assert (without.json()["latitude"], without.json()["longitude"]) == (None, None)
        assert without.json()["landmark"]
        assert buyer.get("/me/addresses").json()[0]["latitude"] is None
    base = f"/seller/{bazaar.a_id}/orders/{part}"
    waiting = bazaar.a.get(base)
    assert waiting.json()["buyer"] is None, "nothing before the shop has accepted, as the landmark"
    assert str(POINT["latitude"]) not in waiting.text
    token = _on_the_way(bazaar, part)
    buyer_of_it = bazaar.a.get(base).json()["buyer"]
    assert {key: buyer_of_it[key] for key in POINT} == POINT
    assert buyer_of_it["landmark"]
    rider = ApiClient()
    seen = rider.post("/rider/look", json={"token": token})
    assert seen.json()["delivery"]["place"] == POINT
    # As long as the link works, and no longer.
    assert bazaar.a.delete(f"{base}/rider-link").status_code == 200
    over = rider.post("/rider/look", json={"token": token})
    assert _said(over) == ENDED
    assert str(POINT["latitude"]) not in over.text


def test_an_address_without_a_point_shows_none(db: DbSession, bazaar: Bazaar) -> None:
    road = Road(bazaar)
    assert road.look().json()["delivery"]["place"] is None


def test_nobody_takes_the_point_off_somebody_elses_address(bazaar: Bazaar) -> None:
    owner, address_id = bazaar.buyer(**POINT)
    stranger, _ = bazaar.buyer()
    for who in (stranger, bazaar.a):
        answer = who.delete(f"/me/addresses/{address_id}/map-point")
        assert _said(answer) == (404, "address_not_found")
    assert ApiClient().delete(f"/me/addresses/{address_id}/map-point").status_code == 401
    assert owner.get("/me/addresses").json()[0]["latitude"] == POINT["latitude"]


# -- who said that it did not work -------------------------------------------------------------


def _asked(road: Road) -> dict[str, Any]:
    return dict(_part(_mine(road.buyer, road.order["id"]), "alpha")["received"])


def _told_the_buyer(db: DbSession) -> list[str]:
    db.rollback()
    return list(
        db.scalars(
            select(Notification.template)
            .where(Notification.template.like("order.delivery_failed%"))
            .order_by(Notification.id)
        )
    )


def test_the_buyer_reads_whether_the_rider_or_the_shop_said_it(
    db: DbSession, bazaar: Bazaar
) -> None:
    road = Road(bazaar)
    assert road.did_not_work().status_code == 200
    assert (_asked(road)["cause"], _asked(road)["by_rider"]) == ("failed", True)
    assert _told_the_buyer(db) == ["order.delivery_failed_by_rider"]
    # Staff and the shop read the same.
    desk = bazaar.staff.get(f"/admin/orders/{road.order['code']}").json()
    assert _part(desk, "alpha")["received"]["by_rider"] is True
    assert bazaar.a.get(road.base).json()["received"]["by_rider"] is True

    # Sent once more, and now the shop says it.
    assert bazaar.a.post(f"{road.base}/dispatch", json={}).status_code == 200
    failed = bazaar.a.post(f"{road.base}/delivery-failed", json={"reason": "Nobody answered"})
    assert failed.status_code == 200, failed.text
    assert _asked(road)["by_rider"] is False
    assert _told_the_buyer(db) == ["order.delivery_failed_by_rider", "order.delivery_failed"]

    # It comes back to the shop: that is the shop's word, whoever spoke before.
    assert bazaar.a.post(f"{road.base}/return", json={"reason": "Closed"}).status_code == 200
    assert (_asked(road)["cause"], _asked(road)["by_rider"]) == ("returned", False)


@pytest.mark.parametrize(
    ("template", "says", "never"),
    [
        (
            "order.delivery_failed",
            {"en": "the shop says", "am": "ሱቁ"},
            {"en": "rider", "am": "ሞተረኛ"},
        ),
        (
            "order.delivery_failed_by_rider",
            {"en": "the rider says", "am": "ሞተረኛው"},
            {"en": "shop", "am": "ሱቁ"},
        ),
    ],
)
def test_the_message_names_the_one_who_said_it(
    template: str, says: dict[str, str], never: dict[str, str]
) -> None:
    for language in ("en", "am"):
        words = render_telegram(template, {"order_code": "MX-7K4P9A"}, language)
        assert says[language] in words
        assert never[language] not in words


# -- who took it each time ---------------------------------------------------------------------


def _went_out(part: dict[str, Any]) -> list[tuple[str | None, str | None]]:
    return [
        (event["rider_name"], event["rider_phone"])
        for event in part["events"]
        if event["to_status"] == "out_for_delivery"
    ]


def test_the_history_keeps_who_the_rider_was_each_time(db: DbSession, bazaar: Bazaar) -> None:
    road = Road(bazaar)  # with Dawit, without a number
    for rider in ({"rider_name": "Second (DEMO)", "rider_phone": "0922000222"}, {}):
        assert road.did_not_work().status_code == 200
        assert bazaar.a.post(f"{road.base}/dispatch", json=rider).status_code == 200
        road.token = road.link()
    each = [("Dawit", None), ("Second (DEMO)", "+251922000222"), (None, None)]
    shop = bazaar.a.get(road.base)
    assert _went_out(shop.json()) == each
    listed = bazaar.a.get(f"/seller/{bazaar.a_id}/orders").json()
    assert _went_out(next(one for one in listed if one["id"] == road.part)) == each
    assert (
        _went_out(_part(bazaar.staff.get(f"/admin/orders/{road.order['code']}").json(), "alpha"))
        == each
    )
    # Nobody else's step names a rider, and the buyer reads of no rider of before.
    assert all(
        event["rider_name"] is None
        for event in shop.json()["events"]
        if event["to_status"] != "out_for_delivery"
    )
    mine = road.buyer.get(f"/me/orders/{road.order['id']}")
    link = _track(mine.json()["tracking_path"])
    for page in (mine.text, str(link)):
        assert "Second (DEMO)" not in page
        assert "+251922000222" not in page


def test_a_parcel_that_went_out_before_this_version_shows_its_last_rider(
    bazaar: Bazaar, migrator_engine: Engine
) -> None:
    road = Road(bazaar)
    # As it stood then: the parcel alone kept the name.
    with migrator_engine.begin() as owner:
        owner.execute(text("alter table tracking_events disable trigger user"))
        gone = owner.execute(text("update tracking_events set rider_name = null"))
        owner.execute(text("alter table tracking_events enable trigger user"))
        assert gone.rowcount
    assert _went_out(bazaar.a.get(road.base).json()) == [("Dawit", None)]


def test_one_press_in_the_bot_takes_the_same_rider(
    telegram_linking: object, db: DbSession, bazaar: Bazaar
) -> None:
    owner = _connect(db, A_PHONE, OWNER_TG, "en")
    assert owner is not None
    _, _, order = _of_a_member(bazaar)
    part = order["seller_orders"][0]["id"]
    seller_order = _seller_order(db, order)
    same, other = f"y:{seller_order.id.hex}", f"x:{seller_order.id.hex}"
    _on_the_way(bazaar, part, rider_name="First (DEMO)", rider_phone="0922000111")
    base = f"/seller/{bazaar.a_id}/orders/{part}"
    failed = bazaar.a.post(f"{base}/delivery-failed", json={"reason": "Nobody answered"})
    assert failed.status_code == 200

    card = _press(OWNER_TG, f"o:{seller_order.id.hex}")
    assert {same, other} <= set(_buttons(card["reply_markup"]))
    assert "First (DEMO)" not in str(card), "no rider's name stands in Telegram"
    answer = _press(OWNER_TG, same)
    assert _status(db, seller_order) == "out_for_delivery"
    assert "marked on its way" in answer["text"]
    assert _went_out(bazaar.a.get(base).json()) == [("First (DEMO)", "+251922000111")] * 2

    # The other button names nobody, as before (P-163-1), and then there is nobody to take again.
    assert bazaar.a.post(f"{base}/delivery-failed", json={"reason": "Again"}).status_code == 200
    _press(OWNER_TG, other)
    assert _went_out(bazaar.a.get(base).json())[-1] == (None, None)
    assert bazaar.a.post(f"{base}/delivery-failed", json={"reason": "Again"}).status_code == 200
    card = _press(OWNER_TG, f"o:{seller_order.id.hex}")
    assert same not in _buttons(card["reply_markup"])
