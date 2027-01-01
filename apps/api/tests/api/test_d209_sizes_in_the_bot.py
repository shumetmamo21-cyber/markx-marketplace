"""The shop counts its sizes in the bot (D-209): with one press for each piece, or in one line.

Every test here fails on the code before D-209."""

from __future__ import annotations

import uuid
from typing import Any

import pytest
from sqlalchemy.orm import Session as DbSession

from markx.telegram_bot import keyboards, sizes
from markx.telegram_bot.service import offer_ref
from tests import telegram_play as tg
from tests.api.test_d209_sizes_and_colours import SIZE, _ids, _listing, _put, shoes
from tests.api.test_telegram_bot import _buttons, _callback, _connect, _press, _say
from tests.bazaar import A_PHONE, B_PHONE, Bazaar, assert_stock_is_consistent, stock
from tests.factories import add_to_cart, checkout

OWNER, OTHER = 77_001, 77_002


@pytest.fixture(autouse=True)
def _telegram_on(telegram_linking: object) -> None:
    pass


@pytest.fixture
def bazaar(db: DbSession) -> Bazaar:
    market = Bazaar(db)
    _connect(db, A_PHONE, OWNER)
    _connect(db, B_PHONE, OTHER)
    return market


def _hex(offer_id: str) -> str:
    return offer_id.replace("-", "")


def test_one_press_is_one_piece(bazaar: Bazaar, db: DbSession) -> None:
    its = _ids(shoes(bazaar))
    listed = _say(OWNER, "/offers")
    (line,) = [one for one in listed["text"].splitlines() if "Walking shoes" in one]
    assert "3 in the shop, 3 free to sell" in line
    assert "40: 2, 41: 1, 42: 0" in listed["text"]
    (button,) = [one for one in _buttons(listed["reply_markup"]) if one.startswith("z:")]
    opened = _press(OWNER, button)
    assert opened["text"].splitlines()[1:4] == ["Size 40: 2", "Size 41: 1", "Size 42: 0"]
    assert len(opened["reply_markup"]["inline_keyboard"]) == 3

    more = _press(OWNER, f"zm:{_hex(its['42'])}")
    assert "Size 42: 1" in more["text"]
    assert stock(db, its["42"]) == (1, 0)
    _press(OWNER, f"zl:{_hex(its['40'])}")
    assert stock(db, its["40"]) == (1, 0)
    # The same press, delivered twice by Telegram, counts once.
    twice = _callback(OWNER, f"zm:{_hex(its['42'])}", update_id=8_000_001)
    tg.webhook(twice)
    tg.webhook(twice)
    assert stock(db, its["42"]) == (2, 0)
    # Never below nothing.
    for _ in range(3):
        _press(OWNER, f"zl:{_hex(its['41'])}")
    assert stock(db, its["41"]) == (0, 0)
    assert_stock_is_consistent(db)


def test_what_an_order_holds_stays_and_another_shop_changes_nothing(
    bazaar: Bazaar, db: DbSession
) -> None:
    its = _ids(shoes(bazaar))
    buyer, address = bazaar.buyer()
    add_to_cart(buyer, its["41"])
    assert checkout(buyer, address, {"alpha": "seller_rider"}).status_code == 201
    kept = _press(OWNER, f"zl:{_hex(its['41'])}")
    assert kept["text"].startswith("This many are kept for orders")
    assert "Size 41: 1, 1 of them kept for orders" in kept["text"]
    _press(OTHER, f"zm:{_hex(its['40'])}")
    assert stock(db, its["40"]) == (2, 0)
    assert stock(db, its["41"]) == (1, 1)


def test_several_numbers_in_one_line(bazaar: Bazaar, db: DbSession) -> None:
    made = shoes(bazaar)
    its = _ids(made)
    ref = offer_ref(uuid.UUID(its["40"]))
    said = _say(OWNER, f"/stock {ref} 40=5, 42 = 7")
    assert said["text"].startswith("✅ Saved.")
    assert (stock(db, its["40"]), stock(db, its["41"]), stock(db, its["42"])) == ((5, 0), (1, 0), (7, 0))  # fmt: skip
    for unclear in ("3", "47=1", "40=5, 47=1", "40=1, 40=2", "40=5 pairs"):
        answer = _say(OWNER, f"/stock {ref} {unclear}")
        assert "nothing was changed" in answer["text"], unclear
    assert (stock(db, its["40"]), stock(db, its["42"])) == ((5, 0), (7, 0))
    # A product without sizes takes no sizes.
    plain = offer_ref(uuid.UUID(bazaar.a128["id"]))
    assert _say(OWNER, f"/stock {plain} 41=3")["text"].startswith("Send it like this")
    # One price for all of them.
    _say(OWNER, f"/price {ref} 2600")
    rows = bazaar.a.get(f"/seller/{bazaar.a_id}/listings/{made['product_id']}").json()["choices"]
    assert {one["price_santim"] for one in rows} == {260_000}


def test_a_size_and_a_colour_are_found_in_either_order_and_language() -> None:
    def row(*choices: list[str]) -> dict[str, Any]:
        return {"choices": [{"words": one, "offer_id": n, "on_hand": n} for n, one in enumerate(choices)]}  # fmt: skip

    dress = row(["S", "Black"], ["XL", "Black"], ["S", "Dark green"])
    assert sizes.named(dress, "s black=3") == {0: 3}
    assert sizes.named(dress, "ጥቁር XL = 4፣ S dark green=1") == {1: 4, 2: 1}
    assert sizes.named(dress, "S=4") is None, "which of the two?"
    assert sizes.named(row(["41"], ["42"]), "41=3 42=0") == {0: 3, 1: 0}
    assert sizes.named(row(["41"]), "41=3 and more") is None
    line = sizes.in_a_line(row(*[[f"{n} very long word"] for n in range(40)]))
    assert len(line) <= sizes.LINE_MAX + 2
    assert keyboards.CALLBACK.fullmatch("zm:" + "a" * 32)


def test_one_more_is_the_piece_that_came_back(bazaar: Bazaar, db: DbSession) -> None:
    """The second look of the review: the site told the shop of a piece that it had added in the bot."""
    made = shoes(bazaar)
    its = _ids(made)
    buyer, address = bazaar.buyer()
    add_to_cart(buyer, its["41"])
    order = checkout(buyer, address, {"alpha": "seller_rider"}).json()
    kept = [{"words": ["40"], "quantity": 2}, {"words": ["42"], "quantity": 1}]
    _put(bazaar, made, differs_in=[SIZE], choices=kept)
    part = order["seller_orders"][0]["id"]
    gone = buyer.post(f"/me/orders/{order['id']}/seller-orders/{part}/cancel", json={})
    assert gone.status_code == 200
    assert "Size 41 (1)" in _press(OWNER, f"z:{_hex(its['40'])}")["text"]
    assert "Size 41" not in _press(OWNER, f"zm:{_hex(its['40'])}")["text"]
    assert _listing(bazaar, made)["came_back"] == []
    assert (stock(db, its["41"]), stock(db, its["40"])) == ((0, 0), (3, 0))
    # Another one more is one more, and a sign that nobody sees changes nothing of what was written.
    _press(OWNER, f"zm:{_hex(its['40'])}")
    _say(OWNER, f"/stock {offer_ref(uuid.UUID(its['42']))} 42 \u200e=7")
    assert (stock(db, its["40"]), stock(db, its["42"])) == ((4, 0), (7, 0))
    assert_stock_is_consistent(db)
