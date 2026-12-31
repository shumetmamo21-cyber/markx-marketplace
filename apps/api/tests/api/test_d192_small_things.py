"""Small things that people would notice (D-192, 2 and 6 to 10). They fail on the code before."""

from __future__ import annotations

import json
import re
import uuid
from datetime import datetime, timedelta
from typing import Any

import pytest
from sqlalchemy import select, text
from sqlalchemy.orm import Session as DbSession

from markx.accounts.models import User
from markx.accounts.permissions import SellerRole
from markx.core.brand import BRAND, BRAND_AM
from markx.core.ethiopian import moment_in_words
from markx.core.ids import uuid7
from markx.notifications import delivery, order_email, texts
from markx.notifications.models import (
    DeliveryChannel,
    Notification,
    NotificationDelivery,
)
from markx.notifications.push import dev_push_outbox_path
from markx.orders import last_days, service, settling, when_sent
from markx.sellers import service as sellers
from markx.sellers.models import Seller, SellerMember, Store
from markx.telegram_bot import price_list
from markx.telegram_bot import texts as bot
from markx.telegram_bot.service import SHOPS_ON_A_PAGE
from markx.trust.models import DisputeCase
from markx.worker import outbox
from tests import telegram_play as tg
from tests.api.test_d184_the_clock_and_who_is_told import (
    DAY,
    _accepted,
    _day,
    _order,
    _run,
    _shop,
    _told,
    at,
)
from tests.api.test_d188_a_price_list import _asked, _connect, _data, _lines, _plain, _why
from tests.api.test_d188_a_price_list import _say as _write
from tests.bazaar import A_PHONE, Bazaar
from tests.conftest import ApiClient, error_code
from tests.factories import (
    add_to_cart,
    application_body,
    checkout,
    image_bytes,
    invite_seller,
    make_listing,
    say_where_buyers_pay,
    start_application,
)

OWNER_TG = 788_000_021
CODE = "MX-7K3F9Q"


@pytest.fixture
def bazaar(db: DbSession, telegram_linking: Any) -> Bazaar:
    made = Bazaar(db, stock=60)
    outbox.drain(limit=None)
    return made


# == 2. the link of a shop from its name ==========================================================


def test_an_application_with_an_amharic_name_gets_its_link_by_sound(
    bazaar: Bazaar, db: DbSession
) -> None:
    owner, seller_id = start_application(bazaar.staff, "0911000301", trade_name="ሰላም ሞባይል")
    assert owner.get(f"/seller/{seller_id}/store").json()["slug"] == "selam-mobayl"
    # The same name again: some letters follow, as they always did.
    other, other_id = start_application(
        bazaar.staff, "0911000302", trade_name="ሰላም ሞባይል", tin="0099887701"
    )
    second = other.get(f"/seller/{other_id}/store").json()["slug"]
    assert re.fullmatch(r"selam-mobayl-[0-9a-f]{6}", second)
    # The name may change later; the link that people have goes on working.
    assert (
        owner.patch(f"/seller/{seller_id}/legal", json={"trade_name": "ሰላም ስልክ"}).status_code == 200
    )
    assert owner.get(f"/seller/{seller_id}/store").json()["slug"] == "selam-mobayl"


def test_the_form_asks_which_link_a_name_would_get(bazaar: Bazaar, db: DbSession) -> None:
    def link(name: str) -> str:
        answer = bazaar.a.get("/seller/link", params={"name": name})
        assert answer.status_code == 200, answer.text
        return str(answer.json()["slug"])

    assert link("ሰላም ሞባይል") == "selam-mobayl"
    assert link("Selam ሞባይል") == "selam-mobayl"
    assert re.fullmatch(r"alpha-[0-9a-f]{6}", link("Alpha"))  # taken
    # Too short to be a link by itself, and still its sound.
    assert (link("ሀ"), link("HP")) == ("ha-store", "hp-store")
    # Only where nothing can be read aloud.
    assert (link("★★★"), link("።፣")) == ("store", "store")
    # MarkX's own name never comes about by the way: "ማርክ" is "mark".
    assert link("ማርክX") == "store"
    long = link("ሰላም " * 40)
    assert len(long) <= 50
    assert re.fullmatch(r"[a-z0-9]+(-[a-z0-9]+)*", long)
    assert ApiClient().get("/seller/link", params={"name": "ሰላም"}).status_code == 401


def test_what_the_shop_writes_itself_stays_and_the_rules_for_links_hold(
    bazaar: Bazaar, db: DbSession
) -> None:
    own = application_body(trade_name="ሰላም ሞባይል", store_slug="my-own-link", tin="0099887702")
    fresh = ApiClient()
    invite_seller(bazaar.staff, "0911000304")
    fresh.sign_in("0911000304")
    assert (
        fresh.post("/seller/applications", json={**own, "store_slug": "Not A Link"}).status_code
        == 422
    )
    taken = fresh.post("/seller/applications", json={**own, "store_slug": "alpha"})
    assert (taken.status_code, error_code(taken)) == (409, "store_slug_taken")
    made = fresh.post("/seller/applications", json=own)
    assert made.status_code == 201, made.text
    assert db.scalars(select(Store.slug).where(Store.name == "ሰላም ሞባይል")).one() == "my-own-link"


# == 6. which orders keep a shop open =============================================================


def test_a_shop_that_cannot_close_reads_which_orders_are_open(
    bazaar: Bazaar, db: DbSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    placed = []
    for n in range(3):
        buyer, address_id = bazaar.buyer(f"09110004{n:02d}")
        add_to_cart(buyer, bazaar.a128["id"], 1)
        answer = checkout(buyer, address_id, {"alpha": "shop_collection"})
        assert answer.status_code == 201, answer.text
        order = answer.json()
        placed.append({"id": order["seller_orders"][0]["id"], "code": order["code"]})
    refused = bazaar.a.post(f"/seller/{bazaar.a_id}/close")
    assert error_code(refused) == "open_orders_remain"
    assert refused.json()["error"]["details"] == {"open_orders": 3, "orders": placed}
    # Each of them is a page of the shop.
    for one in placed:
        page = bazaar.a.get(f"/seller/{bazaar.a_id}/orders/{one['id']}")
        assert page.json()["order_code"] == one["code"]
    monkeypatch.setattr(sellers, "OPEN_ORDERS_NAMED", 2)
    details = bazaar.a.post(f"/seller/{bazaar.a_id}/close").json()["error"]["details"]
    assert details == {"open_orders": 3, "orders": placed[:2]}


# == 7. until when a buyer answers an offer =======================================================


def test_the_message_about_an_offer_says_until_when_and_what_then(
    bazaar: Bazaar, db: DbSession
) -> None:
    """The day that the page says too, also when the message comes late and after the second one."""
    order = _order(bazaar, "shop_collection")
    part, (item,) = order["part"], order["seller_orders"][0]["items"]
    _shop(bazaar, part, "confirm", "ready")
    code = order["buyer"].get(f"/me/orders/{order['id']}").json()["seller_orders"][0]
    path = f"/seller/{bazaar.a_id}/orders/{part}"
    handed = bazaar.a.post(f"{path}/handover", json={"code": code["handover_code"]})
    assert handed.status_code == 200, handed.text
    reported = order["buyer"].post(
        f"/me/orders/{order['id']}/seller-orders/{part}/problem",
        json={
            "problem_type": "damaged", "description": "The glass is broken.", "wish": "part_back",
            "goods": {item["id"]: 1},
        },
    )  # fmt: skip
    assert reported.status_code == 200, reported.text
    offered = bazaar.a.post(
        f"{path}/problem/answer", json={"way": "part_back", "amount_santim": 50_000}
    )
    assert offered.status_code == 200, offered.text
    about = {"seller_order_id": part, "order_code": order["code"]}
    case = db.scalars(
        select(DisputeCase).where(DisputeCase.seller_order_id == uuid.UUID(part))
    ).one()
    first = case.offered_at
    assert first is not None

    def said(template: str, later: timedelta) -> dict[str, Any] | None:
        db.expire_all()
        return when_sent.as_it_is_now(db, template, about, first + later)

    until = first + settling.SILENT_AFTER
    page = order["buyer"].get(f"/me/orders/{order['id']}").json()["seller_orders"][0]
    assert datetime.fromisoformat(page["problem"]["silent_at"]) == until
    for later in (timedelta(0), timedelta(hours=23)):  # Telegram was away for a day
        now_said = said("order.problem_offer", later)
        assert now_said is not None
        for language, then in (("en", f"{BRAND} staff decide"), ("am", f"የ{BRAND_AM} ሰራተኞች ይወስናሉ")):
            words = texts.render_telegram("order.problem_offer", now_said, language)
            assert moment_in_words(until, language) in words, words
            assert then in words, words
    # Asked once more, a little late: the day moves with it, as on the page.
    case.asked_again_at = first + timedelta(days=2, hours=5)
    db.commit()
    again = said("order.problem_offer_again", timedelta(days=2, hours=6))
    assert again is not None
    assert datetime.fromisoformat(again["answer_until"]) == first + timedelta(days=3, hours=5)
    # Once somebody has answered, or the time is over, neither goes out.
    assert said("order.problem_offer", timedelta(days=4)) is None
    yes = order["buyer"].post(
        f"/me/orders/{order['id']}/seller-orders/{part}/problem/answer",
        json={"offer_number": 1, "yes": True},
    )
    assert yes.status_code == 200, yes.text
    assert said("order.problem_offer", timedelta(hours=1)) is None
    assert not order_email.still_true(db, "order.problem_offer", about, first)


# == 8. words =====================================================================================


def test_nothing_that_was_picked_up_is_called_delivered() -> None:
    """The same message goes to whoever had it brought and to whoever picked it up."""
    decided = [name for name in texts.TELEGRAM_TEXTS if name.startswith("order.decided_")]
    assert len(decided) == 4
    for name in [*decided, "order.delivered"]:
        words = texts.TELEGRAM_TEXTS.get(name) or texts.ORDER_TEXTS[name]
        assert "delivered" not in words["en"], name
        assert "handed over" in words["en"], name
        assert "ደረሰ" not in words["am"], name
        assert "ደርሷል" not in words["am"], name
    assert bot.say("state_delivered", "en") == "handed over"
    assert "ደርሷል" not in bot.say("state_delivered", "am")


def test_the_button_of_the_shop_says_i_have_packed_and_the_state_says_packed() -> None:
    assert "አሽጌያለሁ" in bot.say("btn_ready", "am")
    for state in ("state_ready", "state_ready_collection"):
        assert "ታሽጓል" in bot.say(state, "am")


def _hours(shop: ApiClient, seller_id: str) -> None:
    put = shop.put(f"/seller/{seller_id}/hours", json={"week": [DAY] * 7})
    assert put.status_code == 200, put.text


def _reminder(bazaar: Bazaar, db: DbSession) -> tuple[dict[str, Any], Notification]:
    """An order that waits at the shop, and the message of it, written on a day of rest."""
    _hours(bazaar.a, bazaar.a_id)
    order = _order(bazaar, "shop_collection")
    _accepted(bazaar, order["part"], at(0, "00:01"), ready=at(0, "00:02"))
    rest = {"name_en": "Rest", "name_am": "ዕረፍት"}
    assert bazaar.staff.put(f"/admin/rest-days/{_day(2)}", json=rest).status_code == 200
    assert _run(db, service.remind_of_the_last_days, at(2, "12:00")) == 1
    assert "closed_until" in dict(_told(db, last_days.PICK_UP_WAITS))[last_days.PICK_UP_WAITS]
    db.rollback()
    return order, db.scalars(
        select(Notification).where(
            Notification.template == last_days.PICK_UP_WAITS, Notification.channel == "in_app"
        )
    ).one()


@pytest.mark.parametrize(("clock", "closed"), [("23:00", "08:30 of the next day"), ("34:00", None)])
def test_a_reminder_says_what_is_so_when_it_goes_out(
    bazaar: Bazaar, db: DbSession, clock: str, closed: str | None
) -> None:
    _, message = _reminder(bazaar, db)
    hour = int(clock[:2])
    now = at(2, "00:00") + timedelta(hours=hour)
    said = last_days.as_it_is_now(db, message.template, message.params, now)
    assert said is not None
    # Telegram was away until the next morning: the shop is open by then, and it says no more.
    assert ("closed_until" in said) == (closed is not None)
    english = texts.render_telegram(message.template, said, "en")
    assert ("The shop is closed" in english) == (closed is not None)
    assert "It is kept for you until" in english


def test_a_reminder_of_goods_that_are_gone_does_not_go_out(bazaar: Bazaar, db: DbSession) -> None:
    order, message = _reminder(bazaar, db)
    db.execute(
        text(
            "update users set telegram_id = 788000099, bound_telegram_id = 788000099,"
            " telegram_linked_at = now() where id = :id"
        ),
        {"id": message.user_id},
    )
    db.commit()
    code = order["buyer"].get(f"/me/orders/{order['id']}").json()["seller_orders"][0]
    handed = bazaar.a.post(
        f"/seller/{bazaar.a_id}/orders/{order['part']}/handover",
        json={"code": code["handover_code"]},
    )
    assert handed.status_code == 200, handed.text
    outbox.drain(limit=None)
    sent = [json.loads(line) for line in dev_push_outbox_path().read_text().splitlines()]
    assert not [one for one in sent if one["template"] == message.template]
    # What came after it did go out: Telegram was there all the time.
    assert [one for one in sent if one["template"] == "order.delivered"]
    db.rollback()
    row = db.scalars(
        select(NotificationDelivery).where(
            NotificationDelivery.notification_id == message.id,
            NotificationDelivery.channel == DeliveryChannel.TELEGRAM,
        )
    ).one()
    assert (row.status, row.reason) == ("skipped", delivery.Reason.NO_LONGER_TRUE)
    # Nor by email, and a guest who keeps the order hears nothing of it either.
    now = at(2, "13:00")
    about = {"seller_order_id": order["part"]}
    assert not order_email.still_true(db, message.template, about, now)


def test_a_reminder_of_the_last_days_is_not_sent_once_they_are_over(
    bazaar: Bazaar, db: DbSession
) -> None:
    order, _ = _reminder(bazaar, db)
    about = {"seller_order_id": order["part"], "order_code": order["code"]}
    last = last_days.PICK_UP_LAST
    said = last_days.as_it_is_now(db, last, about, at(12, "10:00"))
    assert said is not None
    assert said["last_day"] == _day(13)
    assert last_days.as_it_is_now(db, last, about, at(13, "10:00")) is not None
    assert last_days.as_it_is_now(db, last, about, at(14, "10:00")) is None
    # The shop's own says nothing of whether the shop is open, and any other message stays.
    shop = last_days.as_it_is_now(db, last_days.PICK_UP_LAST_FOR_SELLER, about, at(2, "12:00"))
    assert shop is not None
    assert "closed_until" not in shop
    assert last_days.as_it_is_now(db, "order.placed", {"a": 1}, at(20, "12:00")) == {"a": 1}


# == 9. a digital product in the price list ========================================================


def test_a_digital_product_stands_in_the_list_once_buyers_can_pay(
    bazaar: Bazaar, db: DbSession
) -> None:
    _connect(db, A_PHONE, OWNER_TG)
    book = make_listing(
        bazaar.a, bazaar.a_id, bazaar.catalog["electronics"], title_en="A book", handmade=False,
        quantity=0, digital_delivery="file", delivers_by_seller_rider=False,
        offers_shop_collection=False,
    )  # fmt: skip
    path = f"/seller/{bazaar.a_id}"
    added = bazaar.a.post(
        f"{path}/listings/{book['product_id']}/digital-file",
        files={"file": ("book.png", image_bytes(), "image/png")},
    )
    assert added.status_code == 200, added.text
    for asked in ({}, {"category": "electronics"}):
        seen = _asked(bazaar.a, bazaar.a_id, **asked)
        assert not [line for line in _lines(seen) if "A book" in line]
        assert _why(seen) == {book["offer_id"]: "nowhere_to_pay"}
    (left,) = seen["left_out"]
    assert "has not said yet where they pay" in left["words"]
    in_the_bot = tg.press(OWNER_TG, f"l:{uuid.UUID(bazaar.a_id).hex}:en")
    assert "A book" not in in_the_bot["text"]
    choice = tg.press(OWNER_TG, f"m:{uuid.UUID(bazaar.a_id).hex}")
    assert left["words"] in choice["text"]
    # The very sentence comes true.
    say_where_buyers_pay(bazaar.a, bazaar.a_id)
    seen = _asked(bazaar.a, bazaar.a_id)
    assert (seen["left_out"], "• A book (digital item) – ETB 2,500" in _lines(seen)) == ([], True)


def test_a_shop_that_sells_only_digital_goods_reads_why_there_is_no_list(
    bazaar: Bazaar, db: DbSession
) -> None:
    for offer in bazaar.a.get(f"/seller/{bazaar.a_id}/offers").json():
        assert bazaar.a.delete(f"/seller/{bazaar.a_id}/offers/{offer['id']}").status_code in (
            200,
            204,
        )
    book = make_listing(
        bazaar.a, bazaar.a_id, bazaar.catalog["electronics"], title_en="A key", handmade=False,
        quantity=0, digital_delivery="key", delivers_by_seller_rider=False,
        offers_shop_collection=False,
    )  # fmt: skip
    seen = _asked(bazaar.a, bazaar.a_id)
    assert (seen["text"], seen["reason"], _why(seen)) == (
        None, "nothing", {book["offer_id"]: "nowhere_to_pay"},
    )  # fmt: skip


# == 10. whoever works in many shops ===============================================================


def _works_in(db: DbSession, many: int) -> list[Seller]:
    """The owner of Alpha works in `many` shops in all."""
    user = db.scalars(select(User).where(User.phone == "+251" + A_PHONE[1:])).one()
    alpha = db.scalars(select(Seller).join(Store).where(Store.slug == "alpha")).one()
    for n in range(many - 1):
        shop = Seller(
            id=uuid7(), kind="business", legal_name=f"Shop {n:02d} PLC", trade_name=f"Shop {n:02d}",
            tin=f"77000000{n:02d}", contact_phone="+251911000000", town_id=alpha.town_id,
            shop_address="Merkato", status="active", review_state="approved", verification_level=2,
        )  # fmt: skip
        db.add(shop)
        db.flush()
        db.add(Store(seller_id=shop.id, slug=f"shop-{n:02d}", name=f"Shop {n:02d}"))
        db.add(SellerMember(seller_id=shop.id, user_id=user.id, role=SellerRole.CATALOGUE))
    db.commit()
    return list(
        db.scalars(
            select(Seller)
            .join(SellerMember, SellerMember.seller_id == Seller.id)
            .where(SellerMember.user_id == user.id)
        )
    )


def test_whoever_works_in_many_shops_reaches_each_of_them_in_the_bot(
    bazaar: Bazaar, db: DbSession
) -> None:
    _connect(db, A_PHONE, OWNER_TG)
    many = SHOPS_ON_A_PAGE + 5
    _works_in(db, many)
    first = _write(OWNER_TG, "/offers")
    assert f"You work in {many} shops." in first["text"]
    # Page after page, until there is none: each shop once, and by its name.
    seen: list[str] = []
    page = first
    while True:
        buttons = [row[0] for row in page["reply_markup"]["inline_keyboard"]]
        seen += [one["callback_data"] for one in buttons if one["callback_data"].startswith("s:")]
        more = [one["callback_data"] for one in buttons if "More shops" in one["text"]]
        if not more:
            break
        page = tg.press(OWNER_TG, more[0])
    assert len(seen) == len(set(seen)) == many
    named = dict(db.execute(select(Store.seller_id, Store.name)).all())
    names = [named[uuid.UUID(one[2:])] for one in seen]
    assert names == sorted(names, key=str.casefold)
    for data in seen:
        shop = uuid.UUID(data[2:])
        there = tg.press(OWNER_TG, data)
        assert named[shop] in there["text"]
        if shop == uuid.UUID(bazaar.a_id):
            assert bazaar.a128["id"].replace("-", "")[-6:].upper() in there["text"]
            assert f"l:{shop.hex}" in _data(there)
            assert tg.press(OWNER_TG, f"l:{shop.hex}")["text"].startswith("Alpha")
        assert "p:0" in _data(there)
    # Pressed late, once the person has left a shop: the choice again, without it.
    gone = uuid.UUID(seen[-1][2:])
    db.execute(
        text("update seller_members set is_active = false where seller_id = :id"), {"id": gone}
    )
    db.commit()
    again = tg.press(OWNER_TG, seen[-1])
    assert f"You work in {many - 1} shops." in again["text"]
    # A page that is not there any more is the first one, and nobody else gets a shop by its number.
    assert _data(tg.press(OWNER_TG, "p:99")) == _data(tg.press(OWNER_TG, "p:0"))
    assert "Alpha" not in str(tg.press(788_000_777, f"s:{uuid.UUID(bazaar.a_id).hex}"))


def test_in_a_few_shops_nothing_is_asked(bazaar: Bazaar, db: DbSession) -> None:
    _connect(db, A_PHONE, OWNER_TG)
    shops = _works_in(db, price_list.SHOPS_NAMED)
    answer = _write(OWNER_TG, "/offers")
    assert "Your listings" in _plain(answer["text"])
    assert [f"l:{shop.id.hex}" in _data(answer) for shop in shops] == [True] * len(shops)
