"""D-163, the last check of D-160 to D-162: who a parcel goes with when it is sent once more."""

from __future__ import annotations

import pytest
from sqlalchemy.orm import Session as DbSession

from tests.api.test_d161_the_rider_gets_a_link import Road
from tests.api.test_fulfilment import _mine
from tests.bazaar import Bazaar


@pytest.mark.parametrize(
    ("typed", "name", "phone"),
    [
        ({}, None, None),
        ({"rider_name": "Second (DEMO)"}, "Second (DEMO)", None),
        ({"rider_phone": "0922000222"}, None, "+251922000222"),
        (
            {"rider_name": "Second (DEMO)", "rider_phone": "0922000222"},
            "Second (DEMO)",
            "+251922000222",
        ),
    ],
)
@pytest.mark.parametrize("by_staff", [False, True])
def test_sent_once_more_it_goes_with_whoever_is_named_now(
    db: DbSession, typed: dict[str, str], name: str | None, phone: str | None, by_staff: bool
) -> None:
    """The new link is offered to the number that stands there: never to the rider before."""
    bazaar = Bazaar(db)
    road = Road(bazaar)
    first = {"rider_name": "First (DEMO)", "rider_phone": "0922000111"}
    road.did_not_work()
    assert bazaar.a.post(f"{road.base}/dispatch", json=first).status_code == 200
    road.token = road.link()
    assert road.did_not_work().status_code == 200
    sent = (
        bazaar.staff.post(f"/admin/orders/seller-orders/{road.part}/dispatch", json=typed)
        if by_staff
        else bazaar.a.post(f"{road.base}/dispatch", json=typed)
    )
    assert sent.status_code == 200, sent.text
    parcels = [
        bazaar.a.get(road.base).json()["shipment"],
        next(
            part
            for part in _mine(road.buyer, road.order["id"])["seller_orders"]
            if part["id"] == road.part
        )["shipment"],
    ]
    for parcel in parcels:
        assert (parcel["rider_name"], parcel["rider_phone"]) == (name, phone)
