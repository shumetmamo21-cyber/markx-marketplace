"""A shop cannot praise itself, and one buyer counts once (D-134; the audit's
M1). Every test here fails on the code before D-134."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

import pytest
from sqlalchemy import select, text
from sqlalchemy.orm import Session as DbSession

from markx.accounts.models import StaffRole, User
from markx.reviews import service as reviews
from markx.worker.runner import run_once
from tests.api.test_reviews import Bought
from tests.bazaar import A_PHONE, Bazaar
from tests.conftest import ApiClient
from tests.factories import address_body, join_team, make_buyer, staff_client


@pytest.fixture
def bazaar(db: DbSession) -> Bazaar:
    return Bazaar(db)


TEAM = f"+251{A_PHONE[1:]}"  # whoever owns Alpha


def _recount() -> None:
    run_once(datetime.now(UTC), jobs=())


def _shop_rating(store: str = "alpha") -> dict[str, Any]:
    return dict(ApiClient().get(f"/catalog/stores/{store}/reviews").json()["summary"])


def _buys_as(bazaar: Bazaar, monkeypatch: pytest.MonkeyPatch, client: ApiClient, address: str,
             lines: Any = None) -> Bought:  # fmt: skip
    """`Bought` by a buyer made here."""
    monkeypatch.setattr(bazaar, "buyer", lambda *_, **__: (client, address))
    return Bought(bazaar, lines or [(bazaar.a128, 1)])


def _held(bazaar: Bazaar) -> list[str]:
    return [row["held_reason"] for row in bazaar.staff.get("/admin/reviews").json()]


def test_a_review_from_a_browser_that_somebody_of_the_team_used_waits_for_staff(
    bazaar: Bazaar, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Somebody of Alpha's team signs in on a phone; later a buyer does, there.
    helper = ApiClient(ip="203.0.113.61")
    helper.sign_in("0911000401")
    join_team(bazaar.a, bazaar.a_id, helper)
    buyer, address = make_buyer("0911555090", bazaar.area_id)
    shared = ApiClient(ip="203.0.113.61")
    shared.http.cookies.set(
        "markx_browser", helper.http.cookies["markx_browser"], domain="testserver.local",
        path="/api/v1/auth",
    )  # fmt: skip
    shared.sign_in("0911555090")
    bought = _buys_as(bazaar, monkeypatch, buyer, address, [(bazaar.a128, 1), (bazaar.b128, 1)])
    for item, store in _items(bought):
        done = bought.review(item, body=f"The best shop, {store}")
        assert done.status_code == 201, done.text
        # It is Alpha's team only: Beta's review is shown.
        assert done.json()["status"] == ("held" if store == "alpha" else "published")
        assert done.json()["held_reason"] is None
    assert _held(bazaar) == ["same_browser_as_team"]
    _recount()
    assert (_shop_rating()["count"], _shop_rating("beta")["count"]) == (0, 1)
    # Other words do not get it past, and staff have the last word: then the
    # buyer may still correct it.
    review = next(r for r in buyer.get("/me/reviews").json() if r["status"] == "held")
    path = f"/me/reviews/{review['id']}"
    again = buyer.put(path, json={"product_rating": 5, "seller_rating": 5, "body": "Good."})
    assert (again.status_code, again.json()["status"]) == (200, "held")
    assert bazaar.staff.post(
        f"/admin/reviews/{review['id']}/moderate",
        json={"action": "publish", "reason": "A family with one phone"},
    ).status_code == 200  # fmt: skip
    again = buyer.put(path, json={"product_rating": 4, "seller_rating": 4, "body": "Good!"})
    assert (again.status_code, again.json()["status"]) == (200, "published")
    assert again.json()["held_reason"] is None


def _items(bought: Bought) -> list[tuple[str, str]]:
    mine = bought.buyer.get(f"/me/orders/{bought.order['id']}").json()
    return [(i["id"], part["store_slug"]) for part in mine["seller_orders"] for i in part["items"]]


@pytest.mark.parametrize("which", ["phone", "phone2", "contact", "own number", "left the team"])
def test_a_review_of_an_order_with_a_phone_number_of_the_team_waits_for_staff(
    bazaar: Bazaar, db: DbSession, monkeypatch: pytest.MonkeyPatch, which: str
) -> None:
    number = A_PHONE
    if which == "contact":
        number = "0911777123"
        db.execute(
            text("update sellers set contact_phone = '+251911777123' where id = :s"),
            {"s": bazaar.a_id},
        )
        db.commit()
    if which == "own number":
        # The buyer's account has the shop's number; the order has another.
        number = "0911777124"
        db.execute(
            text("update sellers set contact_phone = '+251911555091' where id = :s"),
            {"s": bazaar.a_id},
        )
        db.commit()
    if which == "left the team":
        number = "0911000402"
        helper = ApiClient()
        helper.sign_in(number)
        member = join_team(bazaar.a, bazaar.a_id, helper)
        gone = bazaar.a.delete(f"/seller/{bazaar.a_id}/members/{member['id']}")
        assert gone.status_code == 200, gone.text
    key = "phone2" if which == "phone2" else "phone"
    client, _ = make_buyer("0911555091", bazaar.area_id)
    body = address_body(bazaar.area_id, **{key: number})
    address = client.post("/me/addresses", json=body).json()["id"]
    bought = _buys_as(bazaar, monkeypatch, client, address)
    done = bought.review(_items(bought)[0][0], body="The best shop")
    assert (done.json()["status"], done.json()["held_reason"]) == ("held", None)
    assert _held(bazaar) == ["phone_of_team"]


def test_a_tie_that_is_found_later_holds_a_changed_review(
    bazaar: Bazaar, db: DbSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    buyer, address = make_buyer("0911555095", bazaar.area_id)
    bought = _buys_as(bazaar, monkeypatch, buyer, address)
    done = bought.review(_items(bought)[0][0], body="A good shop")
    assert done.json()["status"] == "published"
    db.execute(
        text("update sellers set contact_phone = '+251911555095' where id = :s"), {"s": bazaar.a_id}
    )
    db.commit()
    changed = buyer.put(
        f"/me/reviews/{done.json()['id']}",
        json={"product_rating": 5, "seller_rating": 5, "body": "The best shop"},
    )
    assert (changed.status_code, changed.json()["status"]) == (200, "held")
    assert _held(bazaar) == ["phone_of_team"]


@pytest.mark.parametrize("whose", ["the buyer's", "the team's"])
def test_an_account_that_changed_hands_ties_nobody(
    bazaar: Bazaar, db: DbSession, monkeypatch: pytest.MonkeyPatch, whose: str
) -> None:
    """D-131: whoever got an address back is not who used the browser before."""
    from markx.accounts import browsers

    buyer, address = make_buyer("0911555092", bazaar.area_id)
    shared = ApiClient()
    shared.http.cookies.set(
        "markx_browser", bazaar.a.http.cookies["markx_browser"], domain="testserver.local",
        path="/api/v1/auth",
    )  # fmt: skip
    shared.sign_in("0911555092")
    user = db.scalars(
        select(User).where(User.phone == ("+251911555092" if whose == "the buyer's" else TEAM))
    ).one()
    browsers.forget_all(db, user.id)
    db.commit()
    bought = _buys_as(bazaar, monkeypatch, buyer, address)
    assert bought.review(_items(bought)[0][0]).json()["status"] == "published"


def test_one_buyer_counts_once_in_a_shops_rating_with_the_newest_review(
    bazaar: Bazaar, db: DbSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    buyer, address = make_buyer("0911555093", bazaar.area_id)
    first = _buys_as(bazaar, monkeypatch, buyer, address)
    second = _buys_as(bazaar, monkeypatch, buyer, address, [(bazaar.a256, 1)])
    other, elsewhere = make_buyer("0911555094", bazaar.area_id)
    third = _buys_as(bazaar, monkeypatch, other, elsewhere)
    for bought, stars in ((first, 5), (second, 1), (third, 4)):
        done = bought.buyer.post(
            f"/me/orders/{bought.order['id']}/items/{_items(bought)[0][0]}/review",
            json={"product_rating": 3, "seller_rating": stars, "body": ""},
        )
        assert (done.status_code, done.json()["status"]) == (201, "published"), done.text
    _recount()
    # The newest of the first buyer (1) and the other's (4).
    rating = _shop_rating()
    assert (rating["count"], rating["average"]) == (2, 2.5)
    # All of them are there to be read, and a product counts each purchase.
    assert len(ApiClient().get("/catalog/stores/alpha/reviews").json()["reviews"]) == 3
    product = ApiClient().get(f"/catalog/products/{bazaar.product['slug']}/reviews").json()
    assert product["summary"]["count"] == 3
    # When staff hide the newest, the one before it counts again.
    newest = next(r for r in buyer.get("/me/reviews").json() if r["seller_rating"] == 1)
    support = staff_client(db, "0911000300", StaffRole.SUPPORT)
    assert support.post(
        f"/admin/reviews/{newest['id']}/moderate", json={"action": "hide", "reason": "Offensive"}
    ).status_code == 200  # fmt: skip
    _recount()
    assert (_shop_rating()["count"], _shop_rating()["average"]) == (2, 4.5)
    # The daily job counts the same way.
    db.rollback()
    reviews.recount_all(db)
    db.commit()
    assert _shop_rating()["average"] == 4.5
