"""D-209, after the independent review: each of these went wrong in the first version."""

from __future__ import annotations

import threading
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from sqlalchemy import text
from sqlalchemy.orm import Session as DbSession

from markx.core.db import session_scope
from markx.orders import service, settling
from tests.api.test_d182_goods_reach_the_buyer import SHOP_PRICE, answers, say_deliveries
from tests.api.test_d209_another_size_instead import Worn, _sizes
from tests.api.test_d209_sizes_and_colours import (
    COLOUR,
    SIZE,
    _category,
    _ids,
    _listing,
    _offers,
    _put,
    _work,
    shoes,
)
from tests.bazaar import Bazaar, assert_stock_is_consistent, stock
from tests.conftest import ApiClient, error_code
from tests.factories import add_to_cart, checkout, make_listing


@pytest.fixture
def bazaar(db: DbSession) -> Bazaar:
    return Bazaar(db)


def _cancel(buyer: ApiClient, order: dict[str, Any]) -> Any:
    part = order["seller_orders"][0]["id"]
    return buyer.post(f"/me/orders/{order['id']}/seller-orders/{part}/cancel", json={})


@pytest.mark.parametrize("through", ["the form", "the counts"])
def test_what_came_back_is_told_until_the_shop_has_counted(
    bazaar: Bazaar, db: DbSession, through: str
) -> None:
    made = shoes(bazaar)
    its = _ids(made)
    buyer, address = bazaar.buyer()
    add_to_cart(buyer, its["41"])
    order = checkout(buyer, address, {"alpha": "seller_rider"}).json()
    _put(bazaar, made, differs_in=[SIZE], choices=[{"words": ["40"]}])
    assert _cancel(buyer, order).status_code == 200
    assert _listing(bazaar, made)["came_back"] == [{"label": "Size 41", "pieces": 1}]
    # Saved without a count, nothing is counted: it is still told.
    _put(bazaar, made, differs_in=[SIZE], choices=[{"words": ["40"]}])
    assert _listing(bazaar, made)["came_back"]
    if through == "the form":
        _put(bazaar, made, differs_in=[SIZE], choices=[{"words": ["40"], "quantity": 4}])
    else:
        path = f"/seller/{bazaar.a_id}/listings/{made['product_id']}/counts?lang=en"
        saved = bazaar.a.put(path, json={"counts": [{"offer_id": its["40"], "on_hand": 4}]})
        assert saved.status_code == 200, saved.text
    assert _listing(bazaar, made)["came_back"] == []
    assert (stock(db, its["41"]), stock(db, its["40"])) == ((0, 0), (4, 0))
    assert_stock_is_consistent(db)


@pytest.mark.parametrize("sizes", [["41", "40"], ["41"]])
def test_sizes_are_saved_while_an_order_of_two_of_them_is_called_off(
    bazaar: Bazaar, db: DbSession, sizes: list[str]
) -> None:
    """Everybody locks the counts in the same order, whatever order the form has (AGENTS.md)."""
    for turn in range(10):
        both = [{"words": ["40"], "quantity": 9}, {"words": ["41"], "quantity": 9}]
        made = shoes(bazaar, title_en=f"Shoes {turn}", choices=both)
        buyer, address = bazaar.buyer()
        for one in _ids(made).values():
            add_to_cart(buyer, one)
        placed = checkout(buyer, address, {"alpha": "seller_rider"})
        assert placed.status_code == 201, placed.text
        together = threading.Barrier(2)

        def cancel(buyer: ApiClient = buyer, order: Any = placed.json()) -> int:
            together.wait()  # noqa: B023
            return int(_cancel(buyer, order).status_code)

        def save(made: dict[str, Any] = made) -> int:
            together.wait()  # noqa: B023
            wanted = [{"words": [size], "quantity": 8} for size in sizes]
            return int(_put(bazaar, made, differs_in=[SIZE], choices=wanted).status_code)

        with ThreadPoolExecutor(2) as two:
            assert [one.result() for one in (two.submit(cancel), two.submit(save))] == [200, 200]
    assert_stock_is_consistent(db)


def test_shall_they_be_sent_too_asks_about_a_product_and_not_about_each_size(
    bazaar: Bazaar, db: DbSession
) -> None:
    made = make_listing(
        bazaar.b, bazaar.b_id, _category(bazaar), title_en="Shoes", handmade=False,
        delivers_by_seller_rider=False, offers_shop_collection=True, differs_in=[SIZE],
        choices=[{"words": [size], "quantity": 2} for size in ("40", "41", "42")],
    )  # fmt: skip
    said = say_deliveries(bazaar.b, bazaar.b_id, own=SHOP_PRICE)
    assert said["pick_up_only"] == 2  # the phone, and the shoes
    path = f"/seller/{bazaar.b_id}/delivery/pick-up-only"
    asked = bazaar.b.get(path, params={"lang": "en"}).json()
    (one,) = [row for row in asked if row["name"] == "Shoes"]
    assert (len(asked), one["variant_label"]) == (2, "")
    assert answers(bazaar, "chosen", [one["offer_id"]]).json() == {"sent": 1}
    sent = db.scalars(
        text(
            "select o.delivers_by_seller_rider from offers o"
            " join product_variants v on v.id = o.variant_id where v.product_id = :product"
        ),
        {"product": made["product_id"]},
    )
    assert list(sent) == [True, True, True]


def test_the_shops_same_answer_again_is_no_new_offer(bazaar: Bazaar) -> None:
    its = _sizes(bazaar)
    worn = Worn(bazaar, its["41"])
    worn.report(wish="another_piece")
    for _ in range(2):  # the form says the size that was bought; the connection was lost once
        said = worn.shop("answer", way="another_piece", sizes={worn.item: its["41"]})
        assert said.status_code == 200, said.text
        assert worn.part()["problem"]["offer"]["number"] == 1
    worn.shop("answer", way="another_piece", sizes={worn.item: its["42"]})
    assert worn.part()["problem"]["offer"]["number"] == 2


@pytest.mark.parametrize("afterwards", ["one kind", "colours"])
def test_the_size_that_was_agreed_on_keeps_its_name(bazaar: Bazaar, afterwards: str) -> None:
    its = _sizes(bazaar)
    worn = Worn(bazaar, its["41"])
    worn.report(wish="another_piece", sizes={worn.item: its["42"]})
    assert worn.shop("answer", way="another_piece").status_code == 200
    (row,) = _offers(bazaar)
    product = {"product_id": row["product_id"]}
    if afterwards == "one kind":
        changed = _put(bazaar, product, quantity=3)
    else:
        red = [{"words": ["red"], "quantity": 1}]
        changed = _put(bazaar, product, differs_in=[COLOUR], choices=red)
    assert changed.status_code == 200, changed.text
    assert worn.goods()["other_label"] == "Size 42"


def test_what_may_wait_of_one_product_counts_all_its_sizes(bazaar: Bazaar, db: DbSession) -> None:
    """Of somebody whose number nobody has confirmed (D-215)."""
    made = shoes(bazaar, choices=[{"words": [str(n)], "quantity": 9} for n in range(36, 40)])
    its = _ids(made)
    buyer, address = bazaar.unproved_buyer(db)
    add_to_cart(buyer, its["36"], 3)
    add_to_cart(buyer, its["37"], 3)
    refused = checkout(buyer, address, {"alpha": "seller_rider"})
    assert error_code(refused) == "unconfirmed_offer_limit"
    add_to_cart(buyer, its["37"], 2)
    assert checkout(buyer, address, {"alpha": "seller_rider"}).status_code == 201
    add_to_cart(buyer, its["38"], 1)
    assert error_code(checkout(buyer, address, {"alpha": "seller_rider"})) in {
        "unconfirmed_offer_limit", "new_buyer_too_many_open_orders",
    }  # fmt: skip


def test_a_cart_asks_for_another_size_only_while_there_is_one(bazaar: Bazaar) -> None:
    made = shoes(bazaar)
    buyer, _ = bazaar.buyer()
    add_to_cart(buyer, _ids(made)["41"])

    def problem() -> str | None:
        (group,) = buyer.get("/cart?lang=en").json()["groups"]
        return group["items"][0]["problem"]  # type: ignore[no-any-return]

    _put(bazaar, made, differs_in=[SIZE], choices=[{"words": ["40"], "quantity": 1}])
    assert problem() == "choice_needed"
    (row,) = _offers(bazaar)
    bazaar.a.delete(f"/seller/{bazaar.a_id}/offers/{row['id']}")
    assert problem() == "offer_not_available"


def test_a_word_has_nothing_that_nobody_sees(bazaar: Bazaar) -> None:
    made = shoes(bazaar)
    one = [{"words": ["\u200b"], "quantity": 1}]
    refused = _put(bazaar, made, differs_in=[SIZE], choices=one)
    assert error_code(refused) == "choice_word_invalid"
    kept = _put(bazaar, made, differs_in=[SIZE], choices=[{"words": ["\u202e41"], "quantity": 1}])
    assert [each["words"] for each in kept.json()["choices"]] == [["41"]]


def test_the_shops_list_says_when_some_sizes_cost_more(bazaar: Bazaar) -> None:
    def listed() -> tuple[int, int | None]:
        (row,) = bazaar.a.get(f"/seller/{bazaar.a_id}/listings?lang=en").json()
        return row["price_santim"], row["price_from_santim"]

    made = shoes(
        bazaar, choices=[{"words": ["40"], "quantity": 1}, {"words": ["41"], "quantity": 1}]
    )
    price = made["price_santim"]
    assert listed() == (price, None)
    dear = [
        {"words": ["40"], "quantity": 1},
        {"words": ["41"], "quantity": 1, "price_santim": price * 2},
    ]
    _put(bazaar, made, differs_in=[SIZE], choices=dear)
    assert listed() == (price, price)


# -- the second look ------------------------------------------------------------------------------------


def _together(*each: Callable[[], Any]) -> list[int]:
    """All of these at the same moment: how each was answered."""
    start = threading.Barrier(len(each))

    def go(one: Callable[[], Any]) -> int:
        start.wait()
        return int(one().status_code)

    with ThreadPoolExecutor(len(each)) as many:
        return [answer.result() for answer in [many.submit(go, one) for one in each]]


def _counted(bazaar: Bazaar, product_id: str, its: dict[str, str], pieces: int) -> Any:
    path = f"/seller/{bazaar.a_id}/listings/{product_id}/counts?lang=en"
    counts = [{"offer_id": one, "on_hand": pieces} for one in its.values()]
    return bazaar.a.put(path, json={"counts": counts})


def _three(bazaar: Bazaar, title: str) -> tuple[dict[str, Any], dict[str, str]]:
    sizes = [{"words": [size], "quantity": 9} for size in ("41", "42", "43")]
    made = shoes(bazaar, title_en=title, choices=sizes)
    return made, _ids(made)


def test_a_problem_is_settled_while_the_shop_counts(bazaar: Bazaar, db: DbSession) -> None:
    """One size is given back after another was held: every count that is touched is locked first, in the
    one order (`settling._hold_counts`)."""
    for turn in range(8):
        made, its = _three(bazaar, f"Given back {turn}")
        worn = Worn(bazaar, its["41"])
        worn.report(wish="another_piece")
        worn.shop("answer", way="another_piece", sizes={worn.item: its["43"]})
        answers_ = _together(
            lambda worn=worn: bazaar.staff.post(  # type: ignore[misc]
                f"{worn.admin}/resolve-problem",
                json={"decision": "seller_refunded", "reason": "As both said.", "happened": True},
            ),
            lambda made=made, its=its: _counted(bazaar, made["product_id"], its, 20),  # type: ignore[misc]
        )
        assert answers_ == [200, 200]
    made, its = _three(bazaar, "Another one")
    _counted(bazaar, made["product_id"], its, 20)
    worn = Worn(bazaar, its["41"])
    worn.report(wish="another_piece")
    for turn in range(8):
        size = its["43" if turn % 2 else "42"]
        answers_ = _together(
            lambda size=size: worn.shop("answer", way="another_piece", sizes={worn.item: size}),  # type: ignore[misc]
            lambda turn=turn: _counted(bazaar, made["product_id"], its, 20 + turn % 3),  # type: ignore[misc]
        )
        assert answers_ == [200, 200]
    assert_stock_is_consistent(db)


@pytest.mark.parametrize("through", ["the counts", "the form"])
def test_a_cart_with_a_size_that_is_gone_is_ordered_while_the_shop_counts(
    bazaar: Bazaar, through: str
) -> None:
    for turn in range(10):
        made, its = _three(bazaar, f"Ordered {turn}")
        buyer, address = bazaar.buyer()
        for one in its.values():
            add_to_cart(buyer, one)
        left = [{"words": ["42"], "quantity": 9}, {"words": ["43"], "quantity": 9}]
        now = _ids(_put(bazaar, made, differs_in=[SIZE], choices=left).json())

        def save(made: dict[str, Any] = made, now: dict[str, str] = now) -> Any:
            if through == "the counts":
                return _counted(bazaar, made["product_id"], now, 9)
            return _put(bazaar, made, differs_in=[SIZE], choices=left)  # noqa: B023

        refused, saved = _together(
            lambda buyer=buyer, address=address: checkout(
                buyer, address, {"alpha": "seller_rider"}, expected_total=1
            ),  # type: ignore[misc]
            save,
        )
        assert (refused, saved) == (409, 200)


def test_sizes_that_came_after_the_question_are_in_it(bazaar: Bazaar) -> None:
    made = make_listing(
        bazaar.b, bazaar.b_id, _category(bazaar), title_en="Shoes", handmade=False,
        delivers_by_seller_rider=False, offers_shop_collection=True,
    )  # fmt: skip
    assert say_deliveries(bazaar.b, bazaar.b_id, own=SHOP_PRICE)["pick_up_only"] == 2
    path = f"/seller/{bazaar.b_id}/listings/{made['product_id']}"
    sizes = [{"words": [size], "quantity": 1} for size in ("40", "41")]
    saved = bazaar.b.put(f"{path}/choices?lang=en", json={"differs_in": [SIZE], "choices": sizes})
    assert saved.status_code == 200, saved.text
    assert bazaar.b.get(f"/seller/{bazaar.b_id}/delivery").json()["pick_up_only"] == 2
    assert answers(bazaar, "all").json() == {"sent": 2}
    assert bazaar.b.get(f"{path}?lang=en").json()["delivers_by_seller_rider"] is True


@pytest.mark.parametrize("job", ["the window passed", "a problem goes on"])
def test_the_worker_ends_many_orders_while_the_shop_counts(
    bazaar: Bazaar, db: DbSession, job: str
) -> None:
    """One job ends many orders in one go, and what it locked for the first stays locked until the last:
    it locks the counts of all of them first."""
    sizes = [{"words": [size], "quantity": 90} for size in ("40", "41", "42", "43")]
    made = shoes(bazaar, choices=sizes)
    its = _ids(made)
    for turn in range(8):
        worn = Worn(bazaar, its["40" if turn % 2 else "43"])
        if job == "a problem goes on":
            worn.report(wish="another_piece")
            worn.shop("answer", way="another_piece", sizes={worn.item: its["41"]})
            worn.yes()
            worn.shop("done")
    answered: list[int] = []
    over = threading.Event()

    def shop() -> None:
        while not over.is_set() and len(answered) < 300:
            pieces = 50 + len(answered) % 7
            answered.append(_counted(bazaar, made["product_id"], its, pieces).status_code)

    counting = threading.Thread(target=shop)
    counting.start()
    later = datetime.now(UTC) + timedelta(days=40)
    try:
        with session_scope() as worker:
            if job == "the window passed":
                ended = service.complete_after_problem_window(worker, now=later)
            else:
                settling.move_on(worker, later)
                worker.commit()
                ended = settling.move_on(worker, later + timedelta(days=10))
    finally:
        over.set()
        counting.join()
    assert (ended, set(answered)) == (8, {200})
    assert_stock_is_consistent(db)


def test_a_card_says_from_also_while_the_shop_is_away(bazaar: Bazaar) -> None:
    """The played market found it: nothing of a shop that is away can be ordered, so there was no highest
    price to compare with, and the search failed for everybody who found the product."""
    dear = [
        {"words": ["40"], "quantity": 1},
        {"words": ["41"], "quantity": 1, "price_santim": 400_000},
    ]
    made = shoes(bazaar, title_en="Sandals of Dire", choices=dear)
    _work()

    def card() -> tuple[bool, bool]:
        found = ApiClient().get("/search?q=sandals of dire&lang=en")
        assert found.status_code == 200, found.text
        (facts,) = [
            one for one in found.json()["on_cards"] if one["product_id"] == made["product_id"]
        ]
        return facts["price_from"], facts["takes_orders"]

    assert card() == (True, True)
    back = (datetime.now(UTC) + timedelta(days=3)).date().isoformat()
    assert bazaar.a.put(f"/seller/{bazaar.a_id}/away", json={"back_on": back}).status_code == 200
    assert card() == (True, False)
    # Sold out, all of it: a card without a price.
    _put(bazaar, made, differs_in=[SIZE], choices=[{**one, "quantity": 0} for one in dear])
    assert card()[0] is False
