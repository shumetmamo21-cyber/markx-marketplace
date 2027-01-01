"""D-188: a shop's price list for its own Telegram channel (blueprint S-10). Every test here fails on
the code before D-188.

Whatever stands in a list is laid beside what a buyer meets: the shop's page, the product's page and
the cart. Telegram is played (`tests/telegram_play.py`): nothing is sent to it or received from it."""

from __future__ import annotations

import json
import re
import uuid
from collections import Counter
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlsplit

import pytest
from sqlalchemy import select, text, update
from sqlalchemy.orm import Session as DbSession

from markx.accounts import service as accounts
from markx.accounts.models import User
from markx.catalog.models import Product, ProductImage, ProductTranslation, ProductVariant
from markx.core import settings_store
from markx.core.config import get_config
from markx.core.ethiopian import date_in_words
from markx.core.money import Money
from markx.offers import price_list
from markx.offers.models import Inventory, Offer
from markx.sellers.hours import ADDIS_ABABA
from markx.sellers.models import Seller, SellerMember, Store
from markx.telegram_bot import keyboards
from tests import telegram_play as tg
from tests.bazaar import A_PHONE, B_PHONE, Bazaar
from tests.conftest import TEST_BOT_USERNAME, ApiClient, error_code
from tests.factories import (
    add_to_cart,
    checkout,
    image_bytes,
    make_listing,
    make_offer,
    make_product,
    say_where_buyers_pay,
    start_application,
)

ORIGIN = get_config().public_origin.rstrip("/")
ALL_DAY = {"open": "00:00", "close": "24:00"}
OWNER_TG, HELPER_TG = 788_000_001, 788_000_002
MESSAGES = Path(__file__).resolve().parents[3] / "web" / "messages"
_numbers = iter(range(1_000_000))


@pytest.fixture
def bazaar(db: DbSession, telegram_linking: Any) -> Bazaar:
    return Bazaar(db)


def _asked(shop: ApiClient, shop_id: str, **asked: str) -> dict[str, Any]:
    answer = shop.get(
        f"/seller/{shop_id}/price-list", params={"list_lang": "en", "lang": "en"} | asked
    )
    assert answer.status_code == 200, answer.text
    return dict(answer.json())


def _plain(words: str | None) -> str:
    """Without the spaces at which no line breaks: they hold an amount together."""
    return (words or "").replace("\u00a0", " ")


def _lines(made: dict[str, Any]) -> list[str]:
    return [line for line in _plain(made["text"]).split("\n") if line.startswith("• ")]


def _why(made: dict[str, Any]) -> dict[str, str]:
    return {one["offer_id"]: one["reason"] for one in made["left_out"]}


def _connect(db: DbSession, phone: str, telegram_id: int, language: str = "en") -> None:
    db.rollback()
    user = db.scalar(select(User).where(User.phone == "+251" + phone[1:]))
    assert user is not None
    user.telegram_id = user.bound_telegram_id = telegram_id
    user.telegram_linked_at = datetime.now(UTC)
    user.language = language
    db.commit()


def _say(telegram_id: int, words: str) -> dict[str, Any]:
    return tg.webhook(tg._envelope(telegram_id, text=words))


def _data(answer: dict[str, Any]) -> list[str]:
    rows = answer.get("reply_markup", {"inline_keyboard": []})["inline_keyboard"]
    return [button.get("callback_data") or button["url"] for row in rows for button in row]


def _named(message: dict[str, Any]) -> list[tuple[str, str]]:
    """What each link of a message stands on, read as Telegram reads it: in UTF-16 units."""
    units = message["text"].encode("utf-16-le")
    return [
        (
            units[2 * one["offset"] : 2 * (one["offset"] + one["length"])].decode("utf-16-le"),
            one["url"],
        )
        for one in message["entities"]
    ]


def _agrees(shop: ApiClient, shop_id: str, slug: str, chat: int) -> dict[str, Any]:
    """The list, in both languages, is what buyers can order, at the price that they read."""
    public = ApiClient()
    for language in ("am", "en"):
        made = _asked(shop, shop_id, list_lang=language, lang="en")
        page = public.get(f"/catalog/stores/{slug}/offers?limit=500&lang={language}").json()
        can = [one for one in page if one["in_stock"] and one["takes_orders"]]
        expected = Counter(
            (
                one["product_name"],
                f"{ORIGIN}/{language}/p/{one['product_slug']}?variant={one['variant_id']}",
                Money(one["price_santim"]).format(language),  # type: ignore[arg-type]
            )
            for one in can
        )
        if made["text"] is None:
            assert not expected
        else:
            message = tg.press(chat, f"l:{uuid.UUID(shop_id).hex}:{language}")
            # Nothing digital goes to Telegram, where nobody can buy it (D-204, D-207); else it is the same.
            digital = {
                f"{ORIGIN}/{language}/p/{one['product_slug']}?variant={one['variant_id']}"
                for one in can
                if one["digital_delivery"]
            }
            mark = {"en": "digital item", "am": "ዲጂታል ዕቃ"}[language]
            there = [line for line in _lines(made) if mark not in line]
            assert len(_lines(made)) - len(there) == len(digital)
            assert _lines(message) == there
            if not digital:
                assert message["text"] == made["text"]
            *names, last = _named(message)
            assert last == (f"{ORIGIN}/{language}/s/{slug}",) * 2
            prices = [line.rsplit(" – ", 1)[1] for line in there]
            found = Counter((n, u, p) for (n, u), p in zip(names, prices, strict=True))
            assert found == Counter(one for one in expected.elements() if one[1] not in digital)
            for name, url, price in found:
                address = urlsplit(url)
                product = public.get(
                    f"/catalog/products/{address.path.split('/')[-1]}?lang={language}"
                ).json()
                assert product["name"] == name
                offers = public.get(f"/catalog/products/{product['slug']}/offers").json()["offers"]
                assert price in {
                    Money(one["price_santim"]).format(language)  # type: ignore[arg-type]
                    for one in offers
                    if one["store_slug"] == slug and one["in_stock"] and one["takes_orders"]
                    and one["variant_id"] == parse_qs(address.query)["variant"][0]
                }  # fmt: skip
        assert made["shown"] == len(can)
        # Whatever is left out cannot be ordered, and nothing is in both.
        ids = {one["id"] for one in can}
        assert not ids & set(_why(made))
    buyer = ApiClient()
    buyer.sign_in(f"0977{next(_numbers):06d}")
    for one in can:
        add_to_cart(buyer, one["id"])
        cart = buyer.get("/cart").json()
        (line,) = [item for part in cart["groups"] for item in part["items"]]
        # Of what is made to order the buyer still has to say what it should be.
        assert line["problem"] == ("buyer_note_required" if one["made_to_order_days"] else None)
        assert line["available"] >= 1
        assert buyer.delete("/cart").status_code == 200
    for offer_id in _why(made):
        put = buyer.put(f"/cart/items/{offer_id}", json={"quantity": 1})
        if put.status_code == 200:  # it lies in the cart, and cannot be ordered from it
            (line,) = [item for part in put.json()["groups"] for item in part["items"]]
            assert line["available"] == 0
            assert put.json()["can_check_out"] is False
            assert buyer.delete("/cart").status_code == 200
        else:
            assert put.status_code in (404, 409), put.text
    return made


# -- 1: what stands in it ---------------------------------------------------------------------------


def test_the_list_as_it_stands_in_the_channel(bazaar: Bazaar, db: DbSession) -> None:
    _connect(db, A_PHONE, OWNER_TG)
    make_offer(
        bazaar.a, bazaar.a_id, bazaar.v128, condition="used", price_santim=1_200_050, quantity=1
    )
    make_listing(bazaar.a, bazaar.a_id, bazaar.catalog["electronics"], title_am="የጥጥ ጋቢ")
    make_listing(
        bazaar.a, bazaar.a_id, bazaar.catalog["electronics"], title_en="A carved chair",
        title_am="ወንበር", quantity=0, made_to_order_days=9, price_santim=900_000,
    )  # fmt: skip
    today = datetime.now(ADDIS_ABABA).date()
    text_en = _asked(bazaar.a, bazaar.a_id)["text"]
    assert "\n• Hand-woven cotton gabi – ETB\u00a02,500\n" in text_en
    assert _plain(text_en) == (
        f"Alpha\nPrice list, {date_in_words(today, 'en')}\n\n"
        "Electronics\n"
        "• A carved chair (made to order) – ETB 9,000\n"
        "• Hand-woven cotton gabi – ETB 2,500\n\n"
        "Phones\n"
        "• Samsung Galaxy A16 (Black · 128 GB, used) – ETB 12,000.50\n"
        "• Samsung Galaxy A16 (Black · 128 GB) – ETB 18,500\n"
        "• Samsung Galaxy A16 (Black · 256 GB) – ETB 21,000\n\n"
        f"See and order here:\n{ORIGIN}/en/s/alpha"
    )
    amharic = _asked(bazaar.a, bazaar.a_id, list_lang="am")["text"]
    assert _plain(amharic) == (
        f"Alpha\nየዋጋ ዝርዝር፣ {date_in_words(today, 'am')}\n\n"
        "ኤሌክትሮኒክስ\n"
        "• ወንበር (በትዕዛዝ የሚሠራ) – 9,000 ብር\n"
        "• የጥጥ ጋቢ – 2,500 ብር\n\n"
        "ስልኮች\n"
        "• ሳምሰንግ ጋላክሲ A16 (ጥቁር · 128 ጊባ፣ ያገለገለ) – 12,000.50 ብር\n"
        "• ሳምሰንግ ጋላክሲ A16 (ጥቁር · 128 ጊባ) – 18,500 ብር\n"
        "• ሳምሰንግ ጋላክሲ A16 (ጥቁር · 256 ጊባ) – 21,000 ብር\n\n"
        f"ለማየትና ለማዘዝ፦\n{ORIGIN}/am/s/alpha"
    )
    _agrees(bazaar.a, bazaar.a_id, "alpha", OWNER_TG)


def test_the_day_is_the_day_in_addis_ababa(bazaar: Bazaar, db: DbSession) -> None:
    seller = db.get_one(Seller, uuid.UUID(bazaar.a_id))
    late = datetime(2027, 9, 11, 21, 30, tzinfo=UTC)  # half past midnight in Addis Ababa
    made = {one: price_list.make(db, seller, one, now=late) for one in ("en", "am")}
    assert "Price list, 12 Sept 2027\n" in str(made["en"].text)
    assert "የዋጋ ዝርዝር፣ 1 መስከረም 2020 (12 ሴፕቴ 2027)\n" in str(made["am"].text)


def test_only_what_buyers_can_order_and_why_the_rest_is_left_out(
    bazaar: Bazaar, db: DbSession
) -> None:
    _connect(db, A_PHONE, OWNER_TG)
    shop, shop_id, electronics = bazaar.a, bazaar.a_id, bazaar.catalog["electronics"]
    made = {
        name: make_listing(shop, shop_id, electronics, title_en=name, **more)
        for name, more in {
            "fine": {}, "sold out": {}, "all kept": {"quantity": 1},
            "paused": {}, "old price": {}, "taken down": {}, "ended": {}, "no photo": {},
            "made to order": {"quantity": 0, "made_to_order_days": 5},
            "digital": {
                "handmade": False, "quantity": 0, "digital_delivery": "key",
                "delivers_by_seller_rider": False, "offers_shop_collection": False,
            },
        }.items()
    }  # fmt: skip
    offer = {name: one["offer_id"] for name, one in made.items()}
    say_where_buyers_pay(shop, shop_id)  # a digital product stands there only then (D-192)
    buyer, address = bazaar.buyer()
    add_to_cart(buyer, offer["all kept"])
    assert checkout(buyer, address, {"alpha": "seller_rider"}).status_code == 201
    none_left = shop.put(f"/seller/{shop_id}/offers/{offer['sold out']}/stock", json={"on_hand": 0})
    assert none_left.status_code == 200, none_left.text
    assert shop.post(f"/seller/{shop_id}/offers/{offer['paused']}/pause").status_code == 200
    assert (
        bazaar.staff.post(
            f"/admin/offers/{offer['taken down']}/remove", json={"reason": "Not what it says"}
        ).status_code
        == 200
    )
    assert (
        shop.post(f"/seller/{shop_id}/listings/{made['ended']['product_id']}/end").status_code
        == 200
    )
    # A shared product without a photo, one that MarkX archived, and a version it no longer has.
    shared = [
        make_product(bazaar.staff, bazaar.catalog, name_en=name, name_am=name, model=name)
        for name in ("bare", "archived", "old version")
    ]
    others = [
        make_offer(shop, shop_id, one["variants"][0]["id"], price_santim=500_000)["id"]
        for one in shared
    ]
    db.rollback()
    db.execute(
        update(Offer)
        .where(Offer.id == uuid.UUID(offer["old price"]))
        .values(status="stale", price_confirmed_at=datetime.now(UTC) - timedelta(days=200))
    )
    for product_id in (made["no photo"]["product_id"], shared[0]["id"]):
        db.execute(
            update(ProductImage)
            .where(ProductImage.product_id == uuid.UUID(product_id))
            .values(status="processing")
        )
    db.execute(
        update(Product).where(Product.id == uuid.UUID(shared[1]["id"])).values(status="archived")
    )
    db.execute(
        update(ProductVariant)
        .where(ProductVariant.id == uuid.UUID(shared[2]["variants"][0]["id"]))
        .values(is_active=False)
    )
    # Its price was confirmed long ago, and still stands on the site: it can be ordered.
    db.execute(
        update(Offer)
        .where(Offer.id == uuid.UUID(offer["fine"]))
        .values(price_confirmed_at=datetime.now(UTC) - timedelta(days=40))
    )
    db.commit()
    seen = _agrees(shop, shop_id, "alpha", OWNER_TG)
    assert [line.split(" – ")[0] for line in _lines(seen)] == [
        "• digital (digital item)", "• fine", "• made to order (made to order)",
        "• Samsung Galaxy A16 (Black · 128 GB)", "• Samsung Galaxy A16 (Black · 256 GB)",
    ]  # fmt: skip
    assert _why(seen) == {
        offer["sold out"]: "sold_out", offer["all kept"]: "sold_out", offer["paused"]: "paused",
        offer["old price"]: "old_price", offer["taken down"]: "taken_down",
        offer["no photo"]: "no_photo", others[0]: "no_photo_markx",
        others[1]: "not_in_catalogue", others[2]: "not_in_catalogue",
    }  # fmt: skip
    # Each with a sentence for the shop, in its own language, whatever that of the list is.
    for one in seen["left_out"]:
        assert one["words"].endswith(".")
        assert one["name"]
    for one in _asked(shop, shop_id, lang="am")["left_out"]:
        assert re.search("[ሀ-፿]", one["words"])
    # From its row the shop's list of offers begins with that offer.
    for one in seen["left_out"]:
        listed = shop.get(
            f"/seller/{shop_id}/offers",
            params={"newest_first": True, "before": one["offers_before"], "limit": 1},
        ).json()
        assert one["reason"] == "taken_down" or listed[0]["id"] == one["offer_id"]
    # The same reasons in the bot, under the choice and never in the list.
    choice = tg.press(OWNER_TG, f"m:{uuid.UUID(shop_id).hex}")
    # And under it, not in the list, that other shops may stand on the page of a product.
    assert "When several shops sell it, all of them stand there" in choice["text"]
    assert "several shops" not in seen["text"]
    for one in seen["left_out"]:
        assert f"{one['name']}" in choice["text"]
        assert one["words"] in choice["text"]


def test_a_file_that_is_missing_is_not_said_to_be_paused(bazaar: Bazaar, db: DbSession) -> None:
    """The review's A1: "Resume" would be refused."""
    _connect(db, A_PHONE, OWNER_TG)
    book = make_listing(
        bazaar.a, bazaar.a_id, bazaar.catalog["electronics"], title_en="A book", handmade=False,
        quantity=0, digital_delivery="file", delivers_by_seller_rider=False,
        offers_shop_collection=False,
    )  # fmt: skip
    path = f"/seller/{bazaar.a_id}"
    refused = bazaar.a.post(f"{path}/offers/{book['offer_id']}/resume")
    assert error_code(refused) == "digital_file_missing"
    (left,) = _agrees(bazaar.a, bazaar.a_id, "alpha", OWNER_TG)["left_out"]
    assert (left["offer_id"], left["reason"]) == (book["offer_id"], "no_file")
    added = bazaar.a.post(
        f"{path}/listings/{book['product_id']}/digital-file",
        files={"file": ("book.png", image_bytes(), "image/png")},
    )
    assert added.status_code == 200, added.text
    # What the sentence promises: it is on sale, once buyers know where to pay (D-192).
    say_where_buyers_pay(bazaar.a, bazaar.a_id)
    seen = _agrees(bazaar.a, bazaar.a_id, "alpha", OWNER_TG)
    assert (seen["left_out"], "• A book (digital item) – ETB 2,500" in _lines(seen)) == ([], True)


def test_what_staff_took_out_is_not_offered_again_as_an_own_item(bazaar: Bazaar) -> None:
    """The review's D5, and the same for one that is paused: "Resume" would not bring it back."""
    chairs = [
        make_listing(bazaar.a, bazaar.a_id, bazaar.catalog["electronics"], title_en=name)
        for name in ("A chair", "A paused chair")
    ]
    path = f"/seller/{bazaar.a_id}/offers/{chairs[1]['offer_id']}"
    assert bazaar.a.post(f"{path}/pause").status_code == 200
    for chair in chairs:
        gone = bazaar.staff.post(
            f"/admin/catalog/products/{chair['product_id']}/archive", json={"note": "Not allowed"}
        )
        assert gone.status_code == 200, gone.text
    assert _why(_asked(bazaar.a, bazaar.a_id)) == {
        chair["offer_id"]: "taken_down" for chair in chairs
    }


def test_no_sign_in_a_name_turns_the_price_around(bazaar: Bazaar, db: DbSession) -> None:
    """The review's D1."""
    turns = "\u202e\u2066\u200f"
    db.execute(update(Store).where(Store.name == "Alpha").values(name=f"Al{turns}pha"))
    db.execute(update(ProductTranslation).values(name=f"Pho{turns}ne"))
    db.commit()
    text_en = _asked(bazaar.a, bazaar.a_id)["text"]
    assert text_en.startswith("Alpha\n")
    assert "• Phone (Black · 128 GB) – ETB" in text_en
    assert not set(turns) & set(text_en)


def test_a_change_of_the_shop_is_in_the_next_list(bazaar: Bazaar, db: DbSession) -> None:
    _connect(db, A_PHONE, OWNER_TG)
    path = f"/seller/{bazaar.a_id}/offers/{bazaar.a128['id']}"
    assert bazaar.a.patch(path, json={"price_santim": 1_799_900}).status_code == 200
    assert "– ETB 17,999\n" in _plain(_agrees(bazaar.a, bazaar.a_id, "alpha", OWNER_TG)["text"])
    assert bazaar.a.put(f"{path}/stock", json={"on_hand": 0}).status_code == 200
    seen = _agrees(bazaar.a, bazaar.a_id, "alpha", OWNER_TG)
    assert (len(_lines(seen)), _why(seen)) == (1, {bazaar.a128["id"]: "sold_out"})


# -- 2: nobody can order from it now ------------------------------------------------------------------


def _none(bazaar: Bazaar, reason: str) -> str:
    """No list, on the website and in the bot, and the same reason in both."""
    seen = _agrees(bazaar.a, bazaar.a_id, "alpha", OWNER_TG)
    assert (seen["text"], seen["reason"], seen["left_out"]) == (None, reason, [])
    answer = tg.press(OWNER_TG, f"l:{uuid.UUID(bazaar.a_id).hex}")
    assert answer["text"] == seen["words"]
    assert "entities" not in answer
    # Where the words say "press We are back", the button is there (D-195).
    back = [f"w:{uuid.UUID(bazaar.a_id).hex}:now"] if reason == "away" else []
    assert _data(answer) == [*back, f"{ORIGIN}/en/seller/{bazaar.a_id}/price-list"]
    return str(seen["words"])


def test_no_list_while_the_shop_is_away_or_closed_for_long(bazaar: Bazaar, db: DbSession) -> None:
    _connect(db, A_PHONE, OWNER_TG)
    say = f"/seller/{bazaar.a_id}"
    assert bazaar.a.put(f"{say}/hours", json={"week": [ALL_DAY] * 7}).status_code == 200
    _agrees(bazaar.a, bazaar.a_id, "alpha", OWNER_TG)
    # Closed at this hour alone: an order waits for it, and the list is there.
    now = datetime.now(ADDIS_ABABA)
    week: list[Any] = [ALL_DAY] * 7
    week[now.weekday()] = None
    assert bazaar.a.put(f"{say}/hours", json={"week": week}).status_code == 200
    assert _agrees(bazaar.a, bazaar.a_id, "alpha", OWNER_TG)["shown"] == 2
    # Closed for longer than an order may wait.
    settings_store.set_setting(db, "orders.longest_wait_days", 1)
    db.commit()
    week = [None] * 7
    week[(now + timedelta(days=4)).weekday()] = ALL_DAY
    assert bazaar.a.put(f"{say}/hours", json={"week": week}).status_code == 200
    assert "Orders are possible again from " in _none(bazaar, "closed")
    assert bazaar.a.put(f"{say}/hours", json={"week": [ALL_DAY] * 7}).status_code == 200
    away = bazaar.a.put(
        f"{say}/away", json={"back_on": (now.date() + timedelta(days=5)).isoformat()}
    )
    assert away.status_code == 200, away.text
    assert "is away until " in _none(bazaar, "away")
    db.rollback()
    db.execute(
        update(Seller)
        .where(Seller.id == uuid.UUID(bazaar.a_id))
        .values(back_on=None, away_by="markx")
    )
    db.commit()
    assert "without an answer" in _none(bazaar, "away")


def test_no_list_while_buyers_do_not_see_the_shop(bazaar: Bazaar, db: DbSession) -> None:
    _connect(db, A_PHONE, OWNER_TG)
    row = update(Seller).where(Seller.id == uuid.UUID(bazaar.a_id))
    db.execute(row.values(bill_paused_at=datetime.now(UTC)))
    db.commit()
    assert "bill" in _none(bazaar, "bill")
    db.execute(row.values(bill_paused_at=None))
    settings_store.set_setting(db, "sellers.min_level_to_publish", 3)
    db.commit()
    _none(bazaar, "level")
    settings_store.set_setting(db, "sellers.min_level_to_publish", 1)
    db.commit()
    _agrees(bazaar.a, bazaar.a_id, "alpha", OWNER_TG)
    stopped = bazaar.staff.post(
        f"/admin/sellers/{bazaar.a_id}/suspend", json={"reason": "Goods not as described"}
    )
    assert stopped.status_code == 200, stopped.text
    assert "suspended" in _none(bazaar, "suspended")
    applicant, new_id = start_application(bazaar.staff, "0911000077", tin="0000000077")
    assert _asked(applicant, new_id)["reason"] == "not_open"


def test_no_list_without_a_product_that_can_be_ordered(bazaar: Bazaar) -> None:
    for offer in (bazaar.a128, bazaar.a256):
        path = f"/seller/{bazaar.a_id}/offers/{offer['id']}"
        assert bazaar.a.post(f"{path}/pause").status_code == 200
    seen = _asked(bazaar.a, bazaar.a_id)
    assert (seen["text"], seen["reason"]) == (None, "nothing")
    assert set(_why(seen).values()) == {"paused"}  # what to do about it stays there
    for offer in (bazaar.a128, bazaar.a256):
        path = f"/seller/{bazaar.a_id}/offers/{offer['id']}"
        assert bazaar.a.delete(path).status_code == 200
    seen = _asked(bazaar.a, bazaar.a_id)
    assert (seen["reason"], seen["left_out"]) == ("empty", [])


# -- 3: of one category -------------------------------------------------------------------------------


def test_of_one_category(bazaar: Bazaar, db: DbSession) -> None:
    _connect(db, A_PHONE, OWNER_TG, "am")
    gabi = make_listing(bazaar.a, bazaar.a_id, bazaar.catalog["electronics"], title_am="የጥጥ ጋቢ")
    everything = _asked(bazaar.a, bazaar.a_id)
    assert everything["groups"] == [
        {"slug": "electronics", "name": "Electronics", "count": 1},
        {"slug": "phones", "name": "Phones", "count": 2},
    ]
    only = _asked(bazaar.a, bazaar.a_id, category="electronics")
    assert (_lines(only), only["groups"]) == (
        ["• Hand-woven cotton gabi – ETB 2,500"], everything["groups"],
    )  # fmt: skip
    # In the bot: a button for each category in each language, by its name in that one.
    choice = tg.press(OWNER_TG, f"m:{uuid.UUID(bazaar.a_id).hex}")
    assert choice["method"] == "sendMessage"  # /offers stays where it is
    am, en, electronics, in_english, phones, _, page = _data(choice)
    rows = choice["reply_markup"]["inline_keyboard"]
    assert [one["text"] for one in rows[2]] == ["ስልኮች (2)", "Phones (2)"]
    assert (am[-3:], en[-3:]) == (":am", ":en")
    assert page == f"{ORIGIN}/am/seller/{bazaar.a_id}/price-list"
    there = tg.press(OWNER_TG, electronics)
    assert (
        there["text"]
        == _asked(bazaar.a, bazaar.a_id, list_lang="am", category="electronics")["text"]
    )
    assert tg.press(OWNER_TG, in_english)["text"] == only["text"]
    assert "ሳምሰንግ" in tg.press(OWNER_TG, phones)["text"]
    # Sold out since the button was made.
    path = f"/seller/{bazaar.a_id}/offers/{gabi['offer_id']}"
    assert bazaar.a.post(f"{path}/pause").status_code == 200
    assert "ሌላ ምድብ" in tg.press(OWNER_TG, electronics)["text"]
    assert _asked(bazaar.a, bazaar.a_id, category="electronics")["reason"] == "group"
    assert _asked(bazaar.a, bazaar.a_id, category="no-such")["reason"] == "group"


# -- 4: one message of Telegram -------------------------------------------------------------------------


def _many(db: DbSession, bazaar: Bazaar, count: int, name: str) -> None:
    """So many products more of Alpha, all like its phone but for the name."""
    db.rollback()
    phone = db.get_one(Product, uuid.UUID(bazaar.product["id"]))
    picture = db.scalars(select(ProductImage).where(ProductImage.product_id == phone.id)).first()
    assert picture is not None
    for number in range(count):
        product = Product(
            category_id=phone.category_id, slug=f"many-{number}", status="draft", specs=phone.specs
        )
        db.add(product)
        db.flush()
        for language in ("en", "am"):
            db.add(
                ProductTranslation(
                    product_id=product.id, language=language, name=name.format(number)
                )
            )
        copied = {
            column.name: getattr(picture, column.name)
            for column in ProductImage.__table__.columns
            if column.name not in ("id", "product_id", "created_at", "updated_at")
        }
        for key in ("file_key", "source_key"):
            copied[key] = f"{copied[key]}-{number}"
        db.add(ProductImage(**copied, product_id=product.id))
        variant = ProductVariant(product_id=product.id, attribute_values={}, attribute_key="{}")
        db.add(variant)
        db.flush()
        product.status = "approved"
        offer = Offer(
            seller_id=uuid.UUID(bazaar.a_id), variant_id=variant.id, condition="new",
            price_santim=100_000 + number, status="active",
        )  # fmt: skip
        db.add(offer)
        db.flush()
        db.add(Inventory(offer_id=offer.id, on_hand=3, reserved=0))
    db.commit()


# Short names stop at the links, long ones at the letters; an emoji counts twice.
@pytest.mark.parametrize(
    ("count", "name", "language"),
    [
        (120, "Pen {:03d}", "en"),
        (120, "እስክሪብቶ {:03d}", "am"),
        (
            60,
            "A very long name of a product 📱🎉 <b>& _more_ of it [x](y) " * 2 + "{:03d}",
            "am",
        ),
        (30, "🎁" * 90 + " {:03d}", "en"),
    ],
    ids=["short", "short in Amharic", "long", "emoji"],
)
def test_a_long_list_ends_with_how_many_more_and_the_shop(
    bazaar: Bazaar, db: DbSession, count: int, name: str, language: str
) -> None:
    _connect(db, A_PHONE, OWNER_TG)
    _many(db, bazaar, count, name)
    made = _asked(bazaar.a, bazaar.a_id, list_lang=language)
    total = count + 2
    assert made["shown"] + made["more"] == total
    assert made["more"] > 0
    assert len(_lines(made)) == made["shown"]
    more = {"en": f"and {made['more']} more products", "am": f"እና ሌሎች {made['more']} ምርቶች"}[
        language
    ]
    link = f"{ORIGIN}/{language}/s/alpha"
    before, invitation = made["text"].split(f"\n\n{more}\n\n")
    assert invitation.split("\n")[1:] == [link]
    # Nothing is begun that is not finished.
    assert all(re.search(r"(ETB [\d,.]+|[\d,.]+ ብር)$", line) for line in _lines(made))
    assert _plain(before).endswith(_lines(made)[-1])
    # The limits of Telegram, and that nothing more would have fitted.
    size = len(made["text"].encode("utf-16-le")) // 2
    assert size <= 4096
    message = tg.press(OWNER_TG, f"l:{uuid.UUID(bazaar.a_id).hex}:{language}")
    assert message["text"] == made["text"]
    assert len(message["entities"]) == made["shown"] + 1 <= 91
    assert [name for name, _ in _named(message)][:-1] == [
        line[2:].split(" (Black")[0].split(" (ጥቁር")[0].rsplit(" – ", 1)[0] for line in _lines(made)
    ]
    longest = max(len(line.encode("utf-16-le")) // 2 for line in _lines(made)) + 1
    assert made["shown"] == price_list.MOST_PRODUCTS or size + longest + 12 > 4096


def test_whether_a_list_of_one_category_holds_what_did_not_fit(
    bazaar: Bazaar, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The review's A2: `never` counts what stands in no list at all."""

    def counts(**asked: str) -> tuple[int, int, int]:
        made = _asked(bazaar.a, bazaar.a_id, **asked)
        return made["shown"], made["more"], made["never"]

    assert counts() == (2, 0, 0)
    monkeypatch.setattr(price_list, "MOST_PRODUCTS", 1)
    # Two products of the only category: no list has both.
    assert counts() == (1, 1, 1)
    assert counts(category="phones") == (1, 1, 1)
    make_listing(bazaar.a, bazaar.a_id, bazaar.catalog["electronics"])
    # The gabi stands first; a list of the phones has one of them, and none has both.
    assert counts() == (1, 2, 1)
    assert counts(category="phones") == (1, 1, 1)
    monkeypatch.setattr(price_list, "MOST_PRODUCTS", 2)
    assert counts() == (2, 1, 0)


def test_one_more_product_is_said_as_one(bazaar: Bazaar, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(price_list, "MOST_PRODUCTS", 1)
    assert "\n\nand 1 more product\n\n" in _asked(bazaar.a, bazaar.a_id)["text"]
    assert "\n\nእና ሌላ 1 ምርት\n\n" in _asked(bazaar.a, bazaar.a_id, list_lang="am")["text"]


def test_a_list_that_just_fits_says_nothing_of_more(
    bazaar: Bazaar, monkeypatch: pytest.MonkeyPatch
) -> None:
    whole = _asked(bazaar.a, bazaar.a_id)["text"]
    monkeypatch.setattr(price_list, "MESSAGE_LIMIT", len(whole))
    assert _asked(bazaar.a, bazaar.a_id)["text"] == whole
    monkeypatch.setattr(price_list, "MESSAGE_LIMIT", len(whole) - 1)
    made = _asked(bazaar.a, bazaar.a_id)
    assert (made["shown"], made["more"], len(made["text"]) < len(whole)) == (1, 1, True)


# -- 5: in the bot ----------------------------------------------------------------------------------------


def test_in_the_bot_it_is_a_message_of_its_own(bazaar: Bazaar, db: DbSession) -> None:
    _connect(db, A_PHONE, OWNER_TG, "am")
    db.execute(update(Store).where(Store.name == "Alpha").values(name="A <b>& _Sons_ 📱"))
    db.execute(
        update(ProductTranslation).values(name="<i>Phone</i> & [case](x) *100%* 📱_new_\n@somebody")
    )
    db.commit()
    offers = _say(OWNER_TG, "/offers")
    one = uuid.UUID(bazaar.a_id).hex
    assert _data(offers) == ["checkin", f"l:{one}", f"m:{one}"]
    message = tg.press(OWNER_TG, f"l:{one}")
    # Nothing else in it: no button, no markup to read, and not in place of another message.
    assert set(message) == {"method", "chat_id", "text", "entities", "link_preview_options"}
    assert (message["method"], message["chat_id"]) == ("sendMessage", OWNER_TG)
    assert message["text"].startswith("A <b>& _Sons_ 📱\nየዋጋ ዝርዝር፣ ")
    assert {name for name, _ in _named(message)[:-1]} == {
        "<i>Phone</i> & [case](x) *100%* 📱_new_ @somebody"
    }
    # The picture under it is the shop's page.
    assert message["link_preview_options"] == {"url": f"{ORIGIN}/am/s/alpha"}
    # Pressed twice, or sent twice by Telegram: the list as it is then.
    assert tg.press(OWNER_TG, f"l:{one}") == message


def test_two_shops_and_who_may_have_it(bazaar: Bazaar, db: DbSession) -> None:
    helper = accounts.get_or_create_user_by_phone(db, accounts.parse_phone("0911000088"), "en")
    for shop_id, role in ((bazaar.a_id, "orders"), (bazaar.b_id, "manager")):
        db.add(SellerMember(seller_id=uuid.UUID(shop_id), user_id=helper.id, role=role))
    db.commit()
    _connect(db, "0911000088", HELPER_TG)
    alpha, beta = uuid.UUID(bazaar.a_id).hex, uuid.UUID(bazaar.b_id).hex
    offers = _say(HELPER_TG, "/offers")
    assert _data(offers) == ["checkin", f"l:{alpha}", f"m:{alpha}", f"l:{beta}", f"m:{beta}"]
    named = [row[0]["text"] for row in offers["reply_markup"]["inline_keyboard"]]
    assert "📋 Price list: Beta" in named
    assert tg.press(HELPER_TG, f"l:{alpha}")["text"].startswith("Alpha\n")
    assert tg.press(HELPER_TG, f"l:{beta}")["text"].startswith("Beta\n")
    # On the website too, whoever may see the products: here only orders.
    browser = ApiClient()
    browser.sign_in("0911000088")
    assert browser.get(f"/seller/{bazaar.a_id}/offers").status_code == 200
    assert _asked(browser, bazaar.a_id)["shown"] == 2
    # Nobody else: another shop's owner, and somebody who has left.
    _connect(db, B_PHONE, OWNER_TG)
    for data in (f"l:{alpha}", f"m:{alpha}", f"l:{alpha}:en:{'0' * 12}"):
        answer = tg.press(OWNER_TG, data)
        assert "ETB" not in answer["text"]
        assert "Alpha" not in answer["text"]
        assert _data(answer) == []
    assert error_code(bazaar.b.get(f"/seller/{bazaar.a_id}/price-list")) == "seller_not_found"
    assert ApiClient().get(f"/seller/{bazaar.a_id}/price-list").status_code == 401
    db.execute(update(SellerMember).where(SellerMember.role == "orders").values(is_active=False))
    db.commit()
    assert "ETB" not in tg.press(HELPER_TG, f"l:{alpha}")["text"]


def test_the_website_names_the_bot_to_whoever_has_connected_telegram(
    bazaar: Bazaar, db: DbSession
) -> None:
    assert _asked(bazaar.a, bazaar.a_id)["bot"] is None
    _connect(db, A_PHONE, OWNER_TG)
    assert _asked(bazaar.a, bazaar.a_id)["bot"] == TEST_BOT_USERNAME


def test_the_message_with_the_choice_fits_too(bazaar: Bazaar, db: DbSession) -> None:
    _connect(db, A_PHONE, OWNER_TG, "am")
    _many(db, bazaar, 25, "የምርቱ በጣም ረጅም ስም " * 9 + "{}")
    db.execute(text("update offers set status = 'stale' where price_santim < 1000000"))
    db.commit()
    choice = tg.press(OWNER_TG, f"m:{uuid.UUID(bazaar.a_id).hex}")
    assert len(choice["text"].encode("utf-16-le")) // 2 <= 4096
    assert "እና ሌሎች 15" in choice["text"]
    for button in _data(choice):
        assert button.startswith("http") or len(button.encode()) <= keyboards.MAX_CALLBACK_BYTES


def test_the_words_are_those_of_the_pages() -> None:
    from markx.telegram_bot.texts import TEXTS

    for language in ("am", "en"):
        pages = json.loads((MESSAGES / f"{language}.json").read_text(encoding="utf-8"))
        for condition in ("used", "refurbished", "open_box"):
            said = TEXTS[f"list_{condition}"][language]
            assert said.casefold() == pages["condition"][condition].casefold()
        assert pages["seller"]["resume"] in TEXTS["left_paused"][language]
        assert pages["hours"]["back"] in TEXTS["no_list_away"][language]
        assert pages["hours"]["back"] in TEXTS["no_list_away_by_markx"][language]
