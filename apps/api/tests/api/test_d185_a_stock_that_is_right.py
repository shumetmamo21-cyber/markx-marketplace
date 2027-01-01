"""D-185: a shop counts what is in the shop and types the number, and MarkX works out the rest. Every
test here fails on the code before D-185."""

from __future__ import annotations

import threading
import uuid
from concurrent.futures import ThreadPoolExecutor
from typing import Any

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session as DbSession

from markx.core.db import get_session_factory
from markx.offers import service as offers
from markx.offers import shelf
from markx.offers.models import Inventory
from markx.orders.models import SellerOrder
from markx.sellers.models import Seller
from tests import telegram_play as tg
from tests.api.test_d166_news_reach_whoever_has_no_telegram import _set
from tests.api.test_d171_open_closed_away import OWNER_TG, _buttons
from tests.api.test_d176_goods_that_are_wrong import (
    ALL,
    PIECE,
    _agreed,
    _done,
    _offer,
    _report,
    _settled,
    _there,
    _yes,
)
from tests.api.test_disputes import Delivered
from tests.bazaar import A_PHONE, Bazaar, assert_stock_is_consistent, stock
from tests.conftest import ApiClient, error_code
from tests.factories import add_to_cart, checkout


@pytest.fixture
def bazaar(db: DbSession, telegram_linking: Any) -> Bazaar:
    return Bazaar(db, stock=3)


def _order(bazaar: Bazaar, pieces: int = 1, way: str = "seller_rider") -> dict[str, Any]:
    buyer, address = bazaar.buyer()
    add_to_cart(buyer, bazaar.a128["id"], pieces)
    placed = checkout(buyer, address, {"alpha": way})
    assert placed.status_code == 201, placed.text
    order = dict(placed.json())
    return {**order, "buyer": buyer, "part": order["seller_orders"][0]["id"]}


def _step(bazaar: Bazaar, order: dict[str, Any], *steps: str) -> None:
    for step in steps:
        body: dict[str, Any] = {}
        if step == "handover":
            page = order["buyer"].get(f"/me/orders/{order['id']}").json()
            body = {"code": page["seller_orders"][0]["handover_code"]}
        elif step in ("delivery-failed", "return"):
            body = {"reason": "Nobody was there"}
        done = bazaar.a.post(f"/seller/{bazaar.a_id}/orders/{order['part']}/{step}", json=body)
        assert done.status_code == 200, (step, done.text)


def _reads(bazaar: Bazaar) -> tuple[int, int, int, int]:
    """In the shop, kept for orders, free to sell, and on the way beside them."""
    row = bazaar.a.get(f"/seller/{bazaar.a_id}/offers/{bazaar.a128['id']}").json()
    listed = next(
        one for one in bazaar.a.get(f"/seller/{bazaar.a_id}/offers").json()
        if one["id"] == bazaar.a128["id"]
    )  # fmt: skip
    keys = ("on_hand", "reserved", "available", "on_the_way")
    assert [listed[key] for key in keys] == [row[key] for key in keys]
    assert row["on_hand"] == row["reserved"] + row["available"]
    return tuple(row[key] for key in keys)  # type: ignore[return-value]


def _types(bazaar: Bazaar, number: int) -> Any:
    return bazaar.a.put(
        f"/seller/{bazaar.a_id}/offers/{bazaar.a128['id']}/stock", json={"on_hand": number}
    )


def _buyers_see(bazaar: Bazaar) -> int:
    page = ApiClient().get(f"/catalog/products/{bazaar.product['slug']}/offers").json()
    return int(
        next(
            one["available"] for one in page["offers"]
            if one["store_slug"] == "alpha" and one["variant_id"] == bazaar.v128
        )
    )  # fmt: skip


def test_the_founders_example(bazaar: Bazaar, db: DbSession) -> None:
    """Three pieces: one was delivered yesterday, one was sold in the shop; the shop counts one."""
    order = _order(bazaar)
    _step(bazaar, order, "confirm", "ready", "dispatch", "handover")
    assert _reads(bazaar) == (2, 0, 2, 0)
    assert _types(bazaar, 1).status_code == 200
    assert _reads(bazaar) == (1, 0, 1, 0)
    assert _buyers_see(bazaar) == 1  # and not "out of stock"
    assert order["buyer"].post(
        f"/me/orders/{order['id']}/seller-orders/{order['part']}/confirm-received"
    ).status_code == 200  # fmt: skip
    # Complete: one still lies on the shelf, and MarkX has one.
    assert _reads(bazaar) == (1, 0, 1, 0)
    assert stock(db, bazaar.a128["id"]) == (1, 0)
    assert_stock_is_consistent(db)


def test_each_step_of_an_order_and_what_the_shop_reads(bazaar: Bazaar, db: DbSession) -> None:
    order = _order(bazaar)
    seen = {"placed": _reads(bazaar)}
    for step in ("confirm", "ready", "dispatch", "delivery-failed", "dispatch"):
        _step(bazaar, order, step)
        seen[step] = _reads(bazaar)
        assert _buyers_see(bazaar) == 2  # what buyers can order never changes
    assert seen == {
        "placed": (3, 1, 2, 0), "confirm": (3, 1, 2, 0), "ready": (3, 1, 2, 0),
        "dispatch": (2, 0, 2, 1), "delivery-failed": (2, 0, 2, 1),
    }  # fmt: skip
    # Typed again, exactly what lies there: nothing changes anywhere.
    before = stock(db, bazaar.a128["id"])
    assert _types(bazaar, 2).status_code == 200
    assert stock(db, bazaar.a128["id"]) == before == (3, 1)
    # It comes back: it is in the shop again, and free.
    _step(bazaar, order, "delivery-failed", "return")
    assert _reads(bazaar) == (3, 0, 3, 0)
    # An order that ends before it was sent.
    gone = _order(bazaar, 2)
    assert _reads(bazaar) == (3, 2, 1, 0)
    assert gone["buyer"].post(
        f"/me/orders/{gone['id']}/seller-orders/{gone['part']}/cancel", json={}
    ).status_code == 200  # fmt: skip
    assert _reads(bazaar) == (3, 0, 3, 0)
    assert_stock_is_consistent(db)


def test_goods_that_are_collected_are_in_the_shop_until_their_buyer_has_them(
    bazaar: Bazaar, db: DbSession
) -> None:
    order = _order(bazaar, 2, "shop_collection")
    _step(bazaar, order, "confirm", "ready")
    assert _reads(bazaar) == (3, 2, 1, 0)
    _step(bazaar, order, "handover")
    assert _reads(bazaar) == (1, 0, 1, 0)


def test_a_number_below_what_is_kept_names_the_orders(bazaar: Bazaar, db: DbSession) -> None:
    road, first, second = (_order(bazaar) for _ in range(3))
    _step(bazaar, road, "confirm", "ready", "dispatch")
    assert _reads(bazaar) == (2, 2, 0, 1)
    refused = _types(bazaar, 1)
    assert (refused.status_code, error_code(refused)) == (409, "stock_below_reserved")
    # Those whose goods lie in the shop, and not the one that is on its way.
    assert refused.json()["error"]["details"] == {
        # Which count it is, where several are saved at once (D-209).
        "offer_id": bazaar.a128["id"],
        "reserved": 2,
        "orders": [
            {"seller_order_id": one["part"], "order_code": one["code"], "pieces": 1}
            for one in (first, second)
        ],
    }
    assert stock(db, bazaar.a128["id"]) == (3, 3)
    assert _types(bazaar, 2).status_code == 200
    # In the bot: a button to each of the same orders.
    _set(db, A_PHONE, telegram_id=OWNER_TG)
    ref = bazaar.a128["id"].replace("-", "")[-6:].upper()
    said = tg.webhook(tg._envelope(OWNER_TG, text=f"/stock {ref} 1"))
    assert _buttons(said)[:2] == [f"o:{one['part'].replace('-', '')}" for one in (first, second)]
    said = tg.webhook(tg._envelope(OWNER_TG, text=f"/stock {ref} 4"))
    assert "4 in the shop, 2 of them kept for orders, 2 free to sell" in said["text"]
    assert _reads(bazaar) == (4, 2, 2, 1)
    assert_stock_is_consistent(db)


def test_a_count_beside_a_problem_and_another_piece(db: DbSession, telegram_linking: Any) -> None:
    """Two phones handed over, one is broken; the shop sends another one; the broken one comes back,
    is mended and goes on sale again."""
    bazaar = Bazaar(db)
    d = Delivered(bazaar)
    assert _reads(bazaar) == (3, 0, 3, 0)
    item = d.part()["items"][0]["id"]
    assert _report(d, wish="another_piece", goods={item: 1}).status_code == 200
    assert _reads(bazaar) == (3, 0, 3, 0)
    assert _offer(bazaar, d, PIECE).status_code == 200
    # The other piece is kept in the shop until it is sent.
    assert _reads(bazaar) == (3, 1, 2, 0)
    assert _yes(d).status_code == 200
    assert _done(bazaar, d).status_code == 200
    assert _reads(bazaar) == (2, 0, 2, 0)
    assert _types(bazaar, 2).status_code == 200
    # Not before it is over: nobody knows yet whether the first one comes back.
    early = bazaar.a.post(f"{d.seller}/problem/goods-good", json={"order_item_ids": [item]})
    assert error_code(early) == "goods_not_back"
    assert _there(d).status_code == 200
    assert stock(db, bazaar.a128["id"]) == (2, 0)
    assert bazaar.a.get(d.seller).json()["problem"]["goods_to_look_at"] is True
    for _ in range(2):
        good = bazaar.a.post(f"{d.seller}/problem/goods-good", json={"order_item_ids": [item]})
        assert good.status_code == 200, good.text
        # One, which was wrong, and not both of the line.
        assert _reads(bazaar) == (3, 0, 3, 0)
    assert good.json()["problem"]["goods_to_look_at"] is False
    assert_stock_is_consistent(db)


def test_the_first_piece_is_no_good_or_belongs_to_no_wrong_line(db: DbSession) -> None:
    bazaar = Bazaar(db)
    d = Delivered(bazaar)
    ended = _settled(bazaar, d, PIECE)
    assert ended["problem"]["decision"] == "another_piece"
    before = stock(db, bazaar.a128["id"])
    path = f"{d.seller}/problem/goods-good"
    other = bazaar.a.post(path, json={"order_item_ids": [str(uuid.uuid4())]})
    assert error_code(other) == "problem_items"
    none = bazaar.a.post(path, json={"order_item_ids": []})
    assert none.json()["problem"]["goods_to_look_at"] is False
    assert stock(db, bazaar.a128["id"]) == before
    # The money went back and the goods stayed: still nothing to put back.
    second = Delivered(bazaar) if before[0] >= 2 else None
    if second is not None:
        _settled(bazaar, second, ALL)
        refused = bazaar.a.post(f"{second.seller}/problem/goods-good", json={"order_item_ids": []})
        assert error_code(refused) == "goods_not_back"


def test_money_back_after_another_piece_was_promised(db: DbSession) -> None:
    """What was kept as another piece is free again when the shop thinks better of it."""
    bazaar = Bazaar(db)
    d = Delivered(bazaar)
    item = d.part()["items"][0]["id"]
    _agreed(bazaar, d, PIECE, goods={item: 1})
    assert _reads(bazaar) == (3, 1, 2, 0)
    assert _types(bazaar, 0).status_code == 409
    named = _types(bazaar, 0).json()["error"]["details"]["orders"]
    assert [one["pieces"] for one in named] == [1]
    assert_stock_is_consistent(db)


@pytest.mark.parametrize("step", ["handover", "dispatch", "return", "complete", "cancel"])
def test_a_number_that_is_typed_in_the_same_moment(
    bazaar: Bazaar, db: DbSession, step: str
) -> None:
    """The shop types its count while the order moves on: whichever comes first, the number is what
    lay in the shop then, and nothing is lost or counted twice."""
    order = _order(bazaar)
    before = {
        "handover": ("confirm", "ready", "dispatch"), "dispatch": ("confirm", "ready"),
        "return": ("confirm", "ready", "dispatch", "delivery-failed"),
        "complete": ("confirm", "ready", "dispatch", "handover"), "cancel": ("confirm",),
    }[step]  # fmt: skip
    _step(bazaar, order, *before)
    counted = _reads(bazaar)[0]
    start = threading.Barrier(2)

    def types() -> int:
        start.wait()
        return int(_types(bazaar, counted).status_code)

    def moves() -> int:
        start.wait()
        if step == "complete":
            path = f"/me/orders/{order['id']}/seller-orders/{order['part']}/confirm-received"
            return int(order["buyer"].post(path).status_code)
        if step == "cancel":
            path = f"/me/orders/{order['id']}/seller-orders/{order['part']}/cancel"
            return int(order["buyer"].post(path, json={}).status_code)
        _step(bazaar, order, step)
        return 200

    with ThreadPoolExecutor(max_workers=2) as pool:
        done = [pool.submit(types), pool.submit(moves)]
        assert [one.result() for one in done] == [200, 200]
    shop, _, free, road = _reads(bazaar)
    # The two sums that are right: typed before the step, or after it.
    pieces = {
        "handover": {(2, 2, 0)}, "complete": {(2, 2, 0)}, "cancel": {(3, 3, 0)},
        # Counted with the parcel on the shelf: it went before the number was typed, or after.
        "dispatch": {(2, 2, 1), (3, 3, 1)},
        # Counted without it: it was put back before the number was typed, or after.
        "return": {(2, 2, 0), (3, 3, 0)},
    }[step]  # fmt: skip
    assert (shop, free, road) in pieces
    assert_stock_is_consistent(db)


def test_an_order_that_completes_while_the_number_is_written(bazaar: Bazaar, db: DbSession) -> None:
    """The row of the stock is held while the pieces that are away are asked for: an order that
    completes meanwhile waits, and takes its piece off the number that was written."""
    order = _order(bazaar)
    _step(bazaar, order, "confirm", "ready", "dispatch", "handover")
    offer_id = uuid.UUID(bazaar.a128["id"])
    asked, go_on = threading.Event(), threading.Event()
    real = shelf.away

    def slowly(session: Any, ids: Any) -> Any:
        found = real(session, ids)
        asked.set()
        assert go_on.wait(10)
        return found

    def types() -> None:
        with get_session_factory()() as own:
            seller = own.scalar(select(Seller).where(Seller.id == bazaar.a_id))
            assert seller is not None
            from markx.audit.service import Actor

            offers.set_stock(own, Actor.system(), seller, offer_id, on_hand=1)
            own.commit()

    with pytest.MonkeyPatch.context() as patch, ThreadPoolExecutor(max_workers=2) as pool:
        patch.setattr(shelf, "away", slowly)
        typing = pool.submit(types)
        assert asked.wait(10)
        path = f"/me/orders/{order['id']}/seller-orders/{order['part']}/confirm-received"
        completing = pool.submit(lambda: order["buyer"].post(path).status_code)
        with pytest.raises(TimeoutError):
            completing.result(timeout=0.7)  # it waits for the row
        go_on.set()
        typing.result(10)
        assert completing.result(10) == 200
    db.rollback()
    assert db.scalar(select(SellerOrder.status)) == "completed"
    row = db.scalar(select(Inventory).where(Inventory.offer_id == offer_id))
    assert row is not None
    assert (row.on_hand, row.reserved) == (1, 0)
    assert _reads(bazaar) == (1, 0, 1, 0)
