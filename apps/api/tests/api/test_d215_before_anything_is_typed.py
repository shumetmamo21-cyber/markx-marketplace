"""D-215: a buyer may order what the shop has, and what stands in the way is said before anything is typed.
Every test here fails on the code before."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from typing import Any

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session as DbSession

from markx.core import settings_store
from markx.orders.models import Order
from tests import telegram_play as telegram
from tests.api.test_d108_guest_checkout import _place, _quote
from tests.api.test_d119_email_sign_in import _registered
from tests.bazaar import Bazaar, assert_stock_is_consistent, stock
from tests.conftest import ApiClient, error_code
from tests.factories import (
    add_to_cart,
    address_body,
    checkout,
    make_listing,
    new_idempotency_key,
)

HERE = "198.51.100.78"
TG = 700_215_001


@pytest.fixture
def bazaar(db: DbSession, telegram_linking: Any) -> Bazaar:
    return Bazaar(db, stock=60)


def _room(browser: ApiClient, **asked: Any) -> dict[str, Any]:
    answer = browser.get("/checkout/room", params={"lang": "en", **asked})
    assert answer.status_code == 200, answer.text
    return dict(answer.json())


def _confirm(browser: ApiClient, shared: str, tg: int = TG) -> str:
    """Before a number is typed: the button, the bot, and Telegram's own "share my number"."""
    made = browser.post("/checkout/number", json={})
    assert made.status_code == 200, made.text
    telegram.open_link(made.json()["link"].split("start=")[1], tg)
    assert _stands(browser) == ("waiting", None)
    return str(telegram.share_phone(tg, shared)["text"])


def _stands(browser: ApiClient) -> tuple[str, str | None]:
    answer = browser.post("/checkout/number/standing", json={}).json()
    return answer["state"], answer["ending"]


def test_a_product_says_it_for_so_many_and_the_cart_for_all_of_it(bazaar: Bazaar) -> None:
    visitor, offer = ApiClient(ip=HERE), bazaar.b128["id"]
    one = _room(visitor, offer_id=offer)
    assert (one["pieces_of_product"], one["pieces_of_shop"]) == (5, 10)
    assert (one["at_most_santim"], one["open_orders_at_most"]) == (5_000_000, 1)
    assert (one["words"], one["confirm"], one["confirmed"]) == ([], None, None)
    six = _room(visitor, offer_id=offer, quantity=6)
    assert six["words"] == [
        "With a phone number that nobody has confirmed you can order at most 5 of one product before the "
        "shop has answered.",
        "Confirm your number in Telegram with one press, and you can order as many as the shop has, for up "
        "to ETB 200,000. Your cart stays as it is.",
        "Without Telegram: order up to 5 now, and the rest as soon as the shop has accepted your order.",
    ]
    assert six["confirm"]["button"] == "Confirm my number in Telegram"
    assert six["confirm"]["phone"] is None
    # Three of them come to 53,700 birr: the sum is in the way, and not the number.
    assert "ETB 50,000" in _room(visitor, offer_id=offer, quantity=3)["words"][0]
    # The cart says the same of what is in it; also of two things of one shop.
    add_to_cart(visitor, bazaar.a128["id"], 1)
    assert _room(visitor)["words"] == []
    add_to_cart(visitor, bazaar.a128["id"], 6)
    assert "at most 5 of one product" in _room(visitor)["words"][0]


def test_without_telegram_it_says_how_to_order_all_the_same(
    bazaar: Bazaar, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("markx.orders.number.available", lambda: False)
    said = _room(ApiClient(ip=HERE), offer_id=bazaar.b128["id"], quantity=6)
    assert said["confirm"] is None
    assert said["words"][1:] == [
        "Order up to 5 now, and the rest as soon as the shop has accepted your order."
    ]
    assert "Telegram" not in " ".join(said["words"])


def test_a_guest_confirms_the_number_before_it_is_typed_and_orders_twelve(
    bazaar: Bazaar, db: DbSession
) -> None:
    settings_store.set_setting(db, "risk.confirmed_max_order_value_santim", 25_000_000)
    db.commit()
    guest = ApiClient(ip=HERE)
    add_to_cart(guest, bazaar.a128["id"], 12)
    assert _room(guest)["confirm"] is not None
    said = _confirm(guest, "251911777301")
    assert "+251 91 ••• ••01" in said or "01" in said
    assert _stands(guest) == ("confirmed", "7301")
    now = _room(guest)
    assert (now["pieces_of_product"], now["pieces_of_shop"], now["open_orders_at_most"]) == (None, None, 3)  # fmt: skip
    assert (now["words"], now["confirm"], now["confirmed_ending"]) == ([], None, "7301")
    assert now["confirmed"] == "Your number that ends in 7301 is confirmed. Write it in your order."
    # All of the number is said to nobody: whoever sent the link to somebody else would learn it.
    assert "+2519117773" not in guest.get("/checkout/room").text
    # The cart is as it was, and the order goes through with this number.
    assert guest.get("/cart").json()["groups"][0]["items"][0]["quantity"] == 12
    assert _quote(guest, bazaar, phone="0911777301").status_code == 200
    placed = _place(guest, bazaar, phone="0911777301")
    assert placed.status_code == 201, placed.text
    assert stock(db, bazaar.a128["id"]) == (60, 12)
    # With another number nobody has confirmed anything, and the refusal has the way for that one.
    other = ApiClient(ip=HERE)
    _confirm(other, "251911777302", TG + 1)
    add_to_cart(other, bazaar.a256["id"], 6)
    refused = _place(other, bazaar, phone="0911777303", expected_total=6 * 2_100_000 + 15_000)
    assert refused.status_code == 409
    details = refused.json()["error"]["details"]
    assert details["confirm"]["phone"] == "+251911777303"
    assert_stock_is_consistent(db)


def test_an_open_order_is_said_before_the_next_one_is_begun(bazaar: Bazaar) -> None:
    guest = ApiClient(ip=HERE)
    add_to_cart(guest, bazaar.a128["id"], 1)
    assert _place(guest, bazaar, phone="0911777311").status_code == 201
    said = _room(guest, offer_id=bazaar.b128["id"])
    assert said["words"] == [
        "An order that was placed in this browser is still open.",
        "With a phone number that nobody has confirmed you can have one open order at a time.",
        "Confirm your number in Telegram with one press, and you can have 3 open orders at a time. Your "
        "cart stays as it is.",
        "Without Telegram: as soon as it is handed over to you, you can order again.",
    ]
    _confirm(guest, "251911777311")
    assert _room(guest, offer_id=bazaar.b128["id"])["words"] == []
    for _ in range(2):
        add_to_cart(guest, bazaar.a128["id"], 1)
        assert _place(guest, bazaar, phone="0911777311").status_code == 201
    add_to_cart(guest, bazaar.a128["id"], 1)
    fourth = _place(guest, bazaar, phone="0911777311")
    assert fourth.status_code == 409
    assert fourth.json()["error"]["details"]["limit"] == 3
    # Nobody else behind this address reads anything of it.
    assert _room(ApiClient(ip=HERE), offer_id=bazaar.b128["id"])["words"] == []


@pytest.mark.founders_new_account_days
def test_an_account_reads_what_is_true_for_it(bazaar: Bazaar, db: DbSession) -> None:
    # Telegram gave the number, and it is new: as many as there are, for 200,000 birr, three at a time.
    known, _ = bazaar.buyer()
    room = _room(known, offer_id=bazaar.b128["id"], quantity=11)
    assert (room["pieces_of_product"], room["at_most_santim"], room["words"]) == (
        None,
        20_000_000,
        [],
    )
    dear = _room(known, offer_id=bazaar.b128["id"], quantity=12)
    assert dear["words"] == ["For now you can order for at most ETB 200,000 at a time."]
    assert dear["confirm"] is None
    # An email address alone: as a guest.
    person = _registered("room@example.com", ip=HERE)
    assert _room(person, offer_id=bazaar.b128["id"])["pieces_of_product"] == 5
    place = person.post(
        "/me/addresses", json=address_body(bazaar.area_id, phone="0911777321")
    ).json()["id"]
    add_to_cart(person, bazaar.a256["id"], 7)
    _confirm(person, "251911777321")
    assert _room(person)["words"] == []
    assert checkout(person, place, {"alpha": "seller_rider"}).status_code == 201
    assert stock(db, bazaar.a256["id"]) == (60, 7)


def test_staff_and_a_number_of_another_country(bazaar: Bazaar) -> None:
    assert bazaar.staff.get("/checkout/room").status_code == 403
    guest = ApiClient(ip=HERE)
    said = _confirm(guest, "4915112345678")
    assert "no Ethiopian mobile number" in said
    assert _stands(guest) == ("another_number", None)
    assert _room(guest, offer_id=bazaar.b128["id"])["pieces_of_product"] == 5
    assert (
        error_code(guest.get("/checkout/room", params={"offer_id": bazaar.a_id}))
        == "offer_not_found"
    )


def test_two_want_the_last_twelve_at_the_same_moment(db: DbSession) -> None:
    bazaar = Bazaar(db, stock=12)
    settings_store.set_setting(db, "risk.confirmed_max_order_value_santim", 30_000_000)
    db.commit()
    for turn in range(4):
        buyers = [bazaar.buyer() for _ in range(4)]
        for (client, _), pieces in zip(buyers, (12, 12, 7, 6), strict=True):
            add_to_cart(client, bazaar.a128["id"], pieces)
        with ThreadPoolExecutor(4) as together:
            answers = list(
                together.map(
                    lambda one: checkout(one[0], one[1], {"alpha": "seller_rider"}), buyers
                )
            )
        sold = [
            pieces for answer, pieces in zip(answers, (12, 12, 7, 6), strict=True)
            if answer.status_code == 201
        ]  # fmt: skip
        assert sold, [answer.text for answer in answers]
        assert sum(sold) <= 12
        assert {error_code(one) for one in answers if one.status_code != 201} <= {"out_of_stock"}
        db.rollback()
        assert stock(db, bazaar.a128["id"]) == (12, sum(sold)), turn
        assert_stock_is_consistent(db)
        for answer, (client, _) in zip(answers, buyers, strict=True):
            if answer.status_code == 201:
                order = answer.json()
                part = order["seller_orders"][0]["id"]
                ended = client.post(
                    f"/me/orders/{order['id']}/seller-orders/{part}/cancel", json={}
                )
                assert ended.status_code == 200, ended.text
        assert stock(db, bazaar.a128["id"]) == (12, 0)


def test_something_digital_takes_the_number_of_this_browser(bazaar: Bazaar, db: DbSession) -> None:
    """It goes to no address and has no number on it. The played market found that it could not be ordered at
    all once a number was confirmed here."""
    made = make_listing(
        bazaar.a, bazaar.a_id, bazaar.catalog["electronics"], title_en="A licence key", quantity=0,
        digital_delivery="key", delivers_by_seller_rider=False, offers_shop_collection=False,
    )  # fmt: skip
    person = _registered("digital@example.com", ip=HERE)
    _confirm(person, "251911777331")
    for _ in range(3):
        add_to_cart(person, made["offer_id"])
        chosen = {"deliveries": [{"store_slug": "alpha", "method": "digital"}]}
        quote = person.post("/checkout/quote", json=chosen)
        assert quote.status_code == 200, quote.text
        placed = person.post(
            "/checkout",
            json={
                **chosen, "payment_method": "telebirr", "idempotency_key": new_idempotency_key(),
                "expected_total_santim": quote.json()["grand_total_santim"],
            },
        )  # fmt: skip
        assert placed.status_code == 201, placed.text
    (order, *_) = db.scalars(select(Order))
    assert order.number_confirmed is True
    assert order.confirmed_phone_hash is not None


# -- what the review of D-215 found -------------------------------------------------------------


def _ask(browser: ApiClient, phone: str | None, path: str = "/checkout/number/standing") -> Any:
    return browser.post(path, json={} if phone is None else {"phone": phone})


def test_whoever_sent_the_link_to_somebody_else_does_not_find_out_their_number(
    bazaar: Bazaar,
) -> None:
    """The page learns the last four digits. By trying the others it learned the rest."""
    curious = ApiClient(ip=HERE)
    _confirm(curious, "251911777301")
    assert _stands(curious) == ("confirmed", "7301")
    for other in range(5):
        assert _ask(curious, f"09{other + 1}2777301").json()["state"] == "none"
    # The right one comes too late: nothing is confirmed here any more, on no way.
    assert _ask(curious, "0911777301").json()["state"] == "none"
    assert _stands(curious) == ("none", None)
    add_to_cart(curious, bazaar.a128["id"], 6)
    refused = _quote(curious, bazaar, phone="0911777301")
    assert refused.status_code == 409
    assert _room(curious)["confirmed"] is None


def test_the_quote_counts_the_numbers_that_are_tried_too(bazaar: Bazaar) -> None:
    curious = ApiClient(ip=HERE)
    _confirm(curious, "251911777302")
    add_to_cart(curious, bazaar.a256["id"], 3)  # 63,000 birr: only with a confirmed number
    for other in range(5):
        assert _quote(curious, bazaar, phone=f"09{other + 1}2777302").status_code == 409
    assert _quote(curious, bazaar, phone="0911777302").status_code == 409


def test_an_honest_buyer_types_a_wrong_number_first_and_others_afterwards(bazaar: Bazaar) -> None:
    buyer = ApiClient(ip=HERE)
    _confirm(buyer, "251911777303")
    for _ in range(9):  # the same wrong one, however often it is sent
        assert _ask(buyer, "0911777300").json()["state"] == "none"
    assert _ask(buyer, "0911777303").json()["state"] == "confirmed"
    # Once it was typed it is no secret here: orders for other numbers take nothing away.
    for other in range(9):
        assert _ask(buyer, f"091177740{other}").json()["state"] == "none"
    assert _ask(buyer, "0911777303").json()["state"] == "confirmed"


def test_to_look_at_pages_uses_no_link_up_and_the_open_one_stays_good(bazaar: Bazaar) -> None:
    looking = ApiClient(ip=HERE)
    links = {_ask(looking, None, "/checkout/number").json()["link"] for _ in range(30)}
    assert len(links) == 1
    (link,) = links
    telegram.open_link(link.split("start=")[1], TG)
    # The page is loaded again while the person is in Telegram.
    assert _ask(looking, None, "/checkout/number").json()["link"] == link
    telegram.share_phone(TG, "251911777304")
    assert _stands(looking) == ("confirmed", "7304")
    # One that did not work is another one.
    first = _ask(looking, "0911777305", "/checkout/number").json()["link"]
    again = looking.post("/checkout/number", json={"phone": "0911777305", "again": True})
    assert again.json()["link"] != first
    # Another browser has another link.
    assert _ask(ApiClient(ip=HERE), None, "/checkout/number").json()["link"] not in {link, first}


def test_what_was_ordered_here_without_an_account_is_said_to_the_account_too(
    bazaar: Bazaar,
) -> None:
    from tests.api.test_d119_email_sign_in import _register

    browser = ApiClient(ip=HERE)
    add_to_cart(browser, bazaar.a128["id"], 2)
    assert _place(browser, bazaar, phone="0911777306").status_code == 201
    add_to_cart(browser, bazaar.a128["id"], 4)
    assert _register(browser, "cups@example.com").status_code == 201
    assert _room(browser)["words"][0].startswith("With a phone number that nobody has confirmed")
    assert _room(browser)["confirm"] is not None


def test_nothing_is_said_of_an_offer_that_its_page_does_not_show(bazaar: Bazaar) -> None:
    bazaar.b.post(f"/seller/{bazaar.b_id}/offers/{bazaar.b128['id']}/pause")
    answer = ApiClient().get("/checkout/room", params={"offer_id": bazaar.b128["id"]})
    assert (answer.status_code, error_code(answer)) == (404, "offer_not_found")


def test_a_link_opened_with_the_wrong_telegram_makes_room_for_another(bazaar: Bazaar) -> None:
    """Two accounts on one phone: the second one gets a link that works, and not the same one again."""
    browser = ApiClient(ip=HERE)
    link = _ask(browser, None, "/checkout/number").json()["link"]
    telegram.open_link(link.split("start=")[1], TG)
    telegram.open_link(link.split("start=")[1], TG + 1)
    assert _stands(browser) == ("none", None)
    another = _ask(browser, None, "/checkout/number").json()["link"]
    assert another != link
    telegram.open_link(another.split("start=")[1], TG + 1)
    telegram.share_phone(TG + 1, "251911777307")
    assert _stands(browser) == ("confirmed", "7307")
