"""The shoes do not fit (D-209): shop and buyer settle on another size, and afterwards the number of
both sizes is right.

Every test here fails on the code before D-209: another piece was always one more of the same goods."""

from __future__ import annotations

from typing import Any

import pytest
from sqlalchemy.orm import Session as DbSession

from tests.api.test_d209_sizes_and_colours import _category, _ids, shoes
from tests.bazaar import Bazaar, assert_stock_is_consistent, stock
from tests.conftest import error_code
from tests.factories import add_to_cart, checkout, make_listing

NO_FIT = {"problem_type": "does_not_fit", "description": "They are too small."}


@pytest.fixture
def bazaar(db: DbSession) -> Bazaar:
    return Bazaar(db)


class Worn:
    """A buyer has the pair in 41 in hand."""

    def __init__(self, bazaar: Bazaar, offer_id: str, pieces: int = 1) -> None:
        self.bazaar = bazaar
        self.buyer, address = bazaar.buyer()
        add_to_cart(self.buyer, offer_id, pieces)
        order = checkout(self.buyer, address, {"alpha": "seller_rider"}).json()
        part = order["seller_orders"][0]
        self.item = part["items"][0]["id"]
        self.order = f"/me/orders/{order['id']}"
        self.mine = f"{self.order}/seller-orders/{part['id']}/problem"
        self.seller = f"/seller/{bazaar.a_id}/orders/{part['id']}"
        self.admin = f"/admin/orders/seller-orders/{part['id']}"
        for step in ("confirm", "ready", "dispatch"):
            assert bazaar.a.post(f"{self.seller}/{step}", json={}).status_code == 200
        code = self.part()["handover_code"]
        assert bazaar.a.post(f"{self.seller}/handover", json={"code": code}).status_code == 200

    def part(self) -> dict[str, Any]:
        return dict(self.buyer.get(f"{self.order}?lang=en").json()["seller_orders"][0])

    def goods(self) -> dict[str, Any]:
        return dict(self.part()["problem"]["instead"][0])

    def report(self, **more: Any) -> Any:
        return self.buyer.post(self.mine, json={**NO_FIT, **more})

    def shop(self, step: str, **body: Any) -> Any:
        return self.bazaar.a.post(f"{self.seller}/problem/{step}?lang=en", json=body)

    def yes(self) -> Any:
        number = self.part()["problem"]["offer"]["number"]
        return self.buyer.post(f"{self.mine}/answer", json={"yes": True, "offer_number": number})


def _sizes(bazaar: Bazaar) -> dict[str, str]:
    return _ids(shoes(bazaar, choices=[
        {"words": ["41"], "quantity": 2}, {"words": ["42"], "quantity": 2},
        {"words": ["43"], "quantity": 1},
    ]))  # fmt: skip


def test_41_goes_back_and_42_comes(bazaar: Bazaar, db: DbSession) -> None:
    its = _sizes(bazaar)
    worn = Worn(bazaar, its["41"])
    there = {one["label"]: one["available"] for one in worn.part()["items"][0]["sizes"]}
    assert there == {"Size 41": 1, "Size 42": 2, "Size 43": 1}
    wished = worn.report(wish="another_piece", sizes={worn.item: its["42"]})
    assert wished.status_code == 200, wished.text
    assert worn.goods()["other_label"] == "Size 42"
    seen = bazaar.a.get(f"{worn.seller}?lang=en").json()["problem"]
    assert (seen["instead"][0]["other_label"], seen["piece_left"]) == ("Size 42", True)
    assert [one["label"] for one in seen["instead"][0]["sizes"]] == [
        "Size 41",
        "Size 42",
        "Size 43",
    ]

    # The shop offers what was wished for, and holds it.
    assert worn.shop("answer", way="another_piece").status_code == 200
    assert (stock(db, its["41"]), stock(db, its["42"])) == ((2, 1), (2, 1))
    # It may offer another one as long as nobody has said yes: the first is free again.
    assert worn.shop("answer", way="another_piece", sizes={worn.item: its["43"]}).status_code == 200
    assert (stock(db, its["42"]), stock(db, its["43"])) == ((2, 0), (1, 1))
    assert worn.shop("answer", way="another_piece", sizes={worn.item: its["42"]}).status_code == 200
    assert worn.goods()["other_label"] == "Size 42"
    assert worn.yes().status_code == 200
    assert worn.shop("done").status_code == 200
    done = worn.buyer.post(f"{worn.mine}/done", json={"yes": True})
    assert done.status_code == 200, done.text
    # Both pairs have left the shop.
    assert (stock(db, its["41"]), stock(db, its["42"])) == ((1, 0), (1, 0))
    # 41 is back on the shelf once the shop says that it is good.
    good = bazaar.a.post(f"{worn.seller}/problem/goods-good", json={"order_item_ids": [worn.item]})
    assert good.status_code == 200, good.text
    assert (stock(db, its["41"]), stock(db, its["42"]), stock(db, its["43"])) == ((2, 0), (1, 0), (1, 0))  # fmt: skip
    assert_stock_is_consistent(db)


def test_a_size_that_is_not_there_or_not_of_this_product_is_refused(
    bazaar: Bazaar, db: DbSession
) -> None:
    its = _sizes(bazaar)
    other = _ids(shoes(bazaar, title_en="Sandals"))
    worn = Worn(bazaar, its["41"], 2)
    for wrong in (other["40"], bazaar.a128["id"], worn.item):
        assert error_code(worn.report(sizes={worn.item: wrong})) == "problem_size"
    assert worn.report().status_code == 200
    # Two pairs are wrong, and of 43 there is one: nothing is held, and nothing is offered.
    refused = worn.shop("answer", way="another_piece", sizes={worn.item: its["43"]})
    assert (refused.status_code, error_code(refused)) == (409, "no_piece_left")
    assert worn.part()["problem"]["stage"] == "shop"
    assert stock(db, its["43"]) == (1, 0)
    assert worn.shop("answer", way="another_piece", sizes={worn.item: its["42"]}).status_code == 200
    assert stock(db, its["42"]) == (2, 2)
    # The shop changes its mind: the two pairs are free again.
    assert worn.shop("answer", way="part_back", amount_santim=50_000).status_code == 200
    assert stock(db, its["42"]) == (2, 0)
    assert_stock_is_consistent(db)


def test_staff_may_decide_on_another_size_too(bazaar: Bazaar, db: DbSession) -> None:
    its = _sizes(bazaar)
    worn = Worn(bazaar, its["41"])
    worn.report()
    decided = bazaar.staff.post(
        f"{worn.admin}/resolve-problem",
        json={
            "decision": "another_piece", "reason": "It should fit.", "happened": False,
            "sizes": {worn.item: its["43"]},
        },
    )  # fmt: skip
    assert decided.status_code == 200, decided.text
    assert stock(db, its["43"]) == (1, 1)
    assert worn.goods()["other_label"] == "Size 43"


def test_an_order_from_before_the_sizes_can_be_changed_for_one(
    bazaar: Bazaar, db: DbSession
) -> None:
    plain = make_listing(bazaar.a, bazaar.a_id, _category(bazaar), title_en="Shoes", quantity=1)
    worn = Worn(bazaar, plain["offer_id"])
    sized = bazaar.a.put(
        f"/seller/{bazaar.a_id}/listings/{plain['product_id']}/choices?lang=en",
        json={"differs_in": [{"kind": "size"}], "choices": [{"words": ["42"], "quantity": 1}]},
    ).json()
    assert worn.report(sizes={worn.item: _ids(sized)["42"]}).status_code == 200
    assert worn.shop("answer", way="another_piece").status_code == 200
    assert worn.yes().status_code == 200
    assert worn.shop("done").status_code == 200
    assert worn.buyer.post(f"{worn.mine}/done", json={"yes": True}).status_code == 200
    bazaar.a.post(f"{worn.seller}/problem/goods-good", json={"order_item_ids": [worn.item]})
    assert stock(db, _ids(sized)["42"]) == (0, 0)
    now = bazaar.a.get(f"/seller/{bazaar.a_id}/listings/{plain['product_id']}?lang=en").json()
    assert now["came_back"] == [{"label": "", "pieces": 1}]
    assert_stock_is_consistent(db)
