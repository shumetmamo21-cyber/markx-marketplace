"""D-211: small things. Every test here fails on the code before."""

from __future__ import annotations

import json
import re
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session as DbSession

from markx.accounts.models import User
from markx.core import at_the_field
from markx.notifications import texts
from markx.ops import checks
from markx.sellers.models import Seller
from markx.telegram_bot import keyboards, products
from tests import telegram_play as telegram
from tests.api.test_d108_guest_checkout import _place, _quote
from tests.api.test_d176_goods_that_are_wrong import PART, _done, _offer, _report, _there, _yes
from tests.api.test_disputes import Delivered
from tests.bazaar import Bazaar
from tests.conftest import ApiClient, error_code
from tests.factories import add_to_cart, address_body, create_listing, listing_body

REPO = Path(__file__).parents[4]


@pytest.fixture
def bazaar(db: DbSession, telegram_linking: Any) -> Bazaar:
    return Bazaar(db, stock=9)


def _a_category(bazaar: Bazaar) -> str:
    return str(bazaar.product["category"]["id"])


def _fields(answer: Any) -> list[dict[str, Any]]:
    assert answer.status_code == 422, answer.text
    return list(answer.json()["error"]["details"]["fields"])


# -- what is wrong stands at the field -----------------------------------------------------------------


def test_a_refused_field_is_named_with_what_is_wrong(bazaar: Bazaar) -> None:
    buyer, _ = bazaar.buyer()
    right = address_body(bazaar.area_id)
    for field, value, kind, n in (
        ("phone2", "12", "too_short", 9), ("landmark", "x", "too_short", 3),
        ("recipient_name", "", "too_short", 2), ("driver_notes", "x" * 5000, "too_long", None),
    ):  # fmt: skip
        (said,) = _fields(buyer.post("/me/addresses", json={**right, field: value}))
        assert (said["field"], said["kind"]) == (field, kind)
        assert n is None or said["n"] == n
        # What was typed is never sent back.
        assert value == "" or value not in str(said)


def test_the_second_number_leads_to_the_second_field(bazaar: Bazaar) -> None:
    """A number that is long enough and is none: a service says it, and names the field too."""
    buyer, _ = bazaar.buyer()
    wrong = "0111 234 567"
    for field in ("phone", "phone2"):
        answer = buyer.post("/me/addresses", json={**address_body(bazaar.area_id), field: wrong})
        assert error_code(answer) == "phone_invalid"
        assert _fields(answer) == [{"field": field, "kind": "said"}]
    guest = ApiClient()
    add_to_cart(guest, bazaar.a128["id"])
    answer = _quote(guest, bazaar, phone2=wrong)
    assert _fields(answer) == [{"field": "phone2", "kind": "said"}]


def test_a_refusal_of_something_else_names_no_field(bazaar: Bazaar) -> None:
    assert at_the_field.of_a_service("out_of_stock", {"a": 1}) == {"a": 1}
    assert "fields" not in str(ApiClient().get("/me").json())


def test_a_word_that_is_never_sold_is_named_where_it_stands(bazaar: Bazaar, db: DbSession) -> None:
    def refused(**more: Any) -> Any:
        body = listing_body(_a_category(bazaar), **more)
        answer = create_listing(bazaar.a, bazaar.a_id, body)
        assert error_code(answer) == "restricted_goods"
        (said,) = _fields(answer)
        return said["field"]

    bazaar.staff.post(
        "/admin/catalog/restricted-terms", json={"term": "pistol", "reason": "Never sold."}
    )
    assert refused(title_en="A pistol") == "title"
    assert refused(description_en="Nearly a pistol.") == "description"
    # Written in both languages, and wrong in one of them.
    assert refused(title_am="A pistol") == "title_am"
    assert refused(description_am="Nearly a pistol.") == "description_am"
    size = {"differs_in": [{"kind": "size"}], "choices": [{"words": ["pistol"], "quantity": 1}]}
    assert refused(**size) == "choices"


def test_more_choices_than_one_product_has_are_said_in_words(bazaar: Bazaar) -> None:
    """The form of the request refused them before the service could say it."""
    body = listing_body(
        _a_category(bazaar), differs_in=[{"kind": "size"}],
        choices=[{"words": [str(n)], "quantity": 1} for n in range(61)],
    )  # fmt: skip
    answer = create_listing(bazaar.a, bazaar.a_id, body)
    assert error_code(answer) == "choices_too_many"
    assert _fields(answer) == [{"field": "choices", "kind": "said"}]


def test_of_several_rows_the_right_one_is_named(bazaar: Bazaar) -> None:
    week: list[Any] = [{"open": "08:00", "close": "18:00"}] * 7
    week[2] = {"open": "18:00", "close": "09:00"}
    answer = bazaar.a.put(f"/seller/{bazaar.a_id}/hours", json={"week": week})
    assert error_code(answer) == "hours_end_before_begin"
    assert _fields(answer) == [{"field": "week.2.close", "kind": "said"}]
    week[2] = {"open": "08:00", "close": "18:00", "break_from": "12:00", "break_to": "19:00"}
    answer = bazaar.a.put(f"/seller/{bazaar.a_id}/hours", json={"week": week})
    assert _fields(answer) == [{"field": "week.2.break_to", "kind": "said"}]
    places = [
        {"region": "oromia", "fee_santim": 10_000, "days": 2},
        {"region": "amhara", "fee_santim": 9_000_000, "days": 2},
    ]
    said = {
        "own_town": "none",
        "own": None,
        "other_towns": "some",
        "carrier": "transport",
        "others": None,
        "prices": places,
    }
    answer = bazaar.a.put(f"/seller/{bazaar.a_id}/delivery", json=said)
    assert error_code(answer) == "delivery_fee_too_high"
    assert _fields(answer) == [{"field": "prices.1.fee_santim", "kind": "said"}]


# -- the bot ---------------------------------------------------------------------------------------------


@pytest.mark.parametrize("language", ["am", "en"])
def test_the_first_answer_of_the_bot_opens_markx(bazaar: Bazaar, language: str) -> None:
    said = telegram.send_message(
        700_211_001,
        {"text": "/start", "from": {"id": 700_211_001, "is_bot": False, "language_code": language}},
    )
    (first, *_) = said["reply_markup"]["inline_keyboard"][0]
    assert first == keyboards.start_row(language)[0]
    assert first["url"].endswith(f"/{language}")


def test_a_shops_help_opens_markx_too(bazaar: Bazaar, db: DbSession) -> None:
    me = bazaar.a.get("/me").json()["id"]
    db.execute(
        update(User)
        .where(User.id == me)
        .values(
            telegram_id=700_211_002, bound_telegram_id=700_211_002, telegram_linked_at=func.now()
        )
    )
    db.commit()
    said = telegram.send_message(700_211_002, {"text": "/help"})
    assert said["reply_markup"]["inline_keyboard"][0][0]["text"] in {"Open MarkX", "ማርክኤክስን ክፈት"}


def test_the_message_about_a_new_order_says_how_many_pieces(bazaar: Bazaar, db: DbSession) -> None:
    guest = ApiClient()
    add_to_cart(guest, bazaar.a128["id"], 2)
    placed = _place(guest, bazaar, phone="0911777009")
    assert placed.status_code == 201, placed.text
    from markx.orders.models import SellerOrder

    part = db.scalars(select(SellerOrder)).one()
    assert products.in_all(db, part.id, "en") == 2
    params = {
        "order_code": placed.json()["order_code"], "seller_id": str(part.seller_id),
        "seller_order_id": str(part.id), "product_names": "Galaxy", "pieces": 2,
    }  # fmt: skip
    for language, words in (("en", "Pieces in all: 2"), ("am", "በጠቅላላ፦ 2 ፍሬ")):
        said = texts.render_telegram("order.placed_for_seller", params, language)
        assert said.splitlines()[-1] == words
        assert words not in texts.render_telegram("order.confirmed", params, language)
    # Where not all of it is sold by the piece (D-215), and nothing but that.
    for language, words in (("en", "In all: 2 pieces, 12 kilos"), ("am", "በጠቅላላ፦ 2 ፍሬ፣ 12 ኪሎ")):
        params["pieces"] = words.split(": ")[-1].split("፦ ")[-1]
        said = texts.render_telegram("order.placed_for_seller", params, language)
        assert said.splitlines()[-1] == words
    with pytest.raises(texts.UnsafeText):
        texts.render_telegram("order.placed_for_seller", {**params, "pieces": "<b>12</b>"}, "en")


# -- a shop's figures, and its telephone number ---------------------------------------------------------


def test_a_shops_figures_count_the_money_that_was_given_back(bazaar: Bazaar, db: DbSession) -> None:
    def given_back() -> tuple[int, int]:
        figures = bazaar.a.get(f"/seller/{bazaar.a_id}/performance").json()
        return figures["given_back_santim"], figures["completed_value_santim"]

    d = Delivered(bazaar)
    assert given_back() == (0, 0)
    item = d.part()["items"][0]["id"]
    assert bazaar.a.post(f"{d.seller}/payment", json={"method": "cash"}).status_code == 200
    assert _report(d, wish="part_back", goods={item: 1}).status_code == 200
    assert _offer(bazaar, d, {**PART, "reason": "For the scratch."}).status_code == 200
    _yes(d)
    _done(bazaar, d)
    assert given_back() == (0, 0)  # agreed, and not yet there
    ended = _there(d).json()["seller_orders"][0]
    assert ended["status"] == "completed"
    assert given_back() == (700_000, ended["items_total_santim"] - 700_000)


def test_whose_number_was_confirmed_is_said_when_buyers_get_another(
    bazaar: Bazaar, db: DbSession
) -> None:
    def checks() -> dict[str, bool]:
        return dict(ApiClient().get("/catalog/stores/alpha").json()["checks"])

    assert (checks()["phone_confirmed"], checks()["owner_phone_confirmed"]) == (True, False)
    db.execute(update(Seller).where(Seller.id == bazaar.a_id).values(contact_phone="+251922000999"))
    db.commit()
    assert (checks()["phone_confirmed"], checks()["owner_phone_confirmed"]) == (False, True)


# -- a website that hangs ------------------------------------------------------------------------------


def test_a_website_that_hangs_again_and_again_raises_an_alarm(
    db: DbSession, client: ApiClient
) -> None:
    def found() -> list[tuple[str, str]]:
        return [(one.key, one.severity) for one in checks.website_hangs(db, datetime.now(UTC))]

    # Exactly what the process that looks after the others sends, and nothing that this test adds.
    it = (REPO / "apps" / "web" / "deploy" / "processes.mjs").read_text()
    (sent,) = re.findall(r'website/hung`, \{ method: "POST", headers: (\{[^}]*\})', it)
    website = ApiClient(send_client_header=False)
    assert client.post("/website/hung").status_code == 404  # only the website itself
    for expected in ([], [], [("website.hangs", "warning")]):
        assert website.post("/website/hung", headers=json.loads(sent)).status_code == 204
        assert found() == expected
    for _ in range(7):
        website.post("/website/hung", headers=json.loads(sent))
    assert found() == [("website.hangs", "critical")]
    assert checks.website_hangs in checks.WATCH
    # A day later nothing of it is left.
    assert not checks.website_hangs(db, datetime.now(UTC) + timedelta(hours=26))
