"""The bot (D-200): one message after a decline, "Decline" that comes too late, what a buyer and a shop
need, no "0 confirmed", and a setting by its words."""

from __future__ import annotations

import re
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from markx.accounts.models import StaffRole, User
from markx.core import setting_words, settings_store
from markx.notifications import step_texts, texts
from markx.notifications.models import Notification
from markx.orders.models import SellerOrder
from tests.api.test_telegram_bot import (
    A_PHONE,
    OWNER_TG,
    _buttons,
    _connect,
    _order,
    _press,
    _say,
    _seller_order,
    _status,
)
from tests.bazaar import Bazaar
from tests.factories import add_to_cart, checkout, staff_client

BUYER_TG = 7_000_000_200


@pytest.fixture(autouse=True)
def _telegram_on(telegram_linking: object) -> None:
    """The bot configured with test-only values."""


@pytest.fixture
def bazaar(db: Session) -> Bazaar:
    return Bazaar(db)


def _of_the_buyer(db: Session, buyer: str) -> list[tuple[str, dict[str, object]]]:
    db.rollback()
    return [
        (row.template, row.params)
        for row in db.scalars(
            select(Notification)
            .join(User, User.id == Notification.user_id)
            .where(User.phone == buyer, Notification.channel == "in_app")
            .order_by(Notification.created_at, Notification.id)
        )
        if row.template != "order.placed"
    ]


@pytest.mark.parametrize("silent", [False, True])
def test_after_a_decline_the_buyer_gets_one_message_that_says_all_of_it(
    bazaar: Bazaar, db: Session, silent: bool
) -> None:
    from markx.orders import service as orders

    buyer, address = bazaar.buyer("0911555200")
    add_to_cart(buyer, bazaar.b128["id"])  # Alpha has it too
    order = checkout(buyer, address, {"beta": "shop_collection"}).json()
    part = order["seller_orders"][0]
    if silent:
        orders.expire_unanswered_orders(db, now=datetime.now(UTC) + timedelta(days=30))
        db.commit()
    else:
        path = f"/seller/{bazaar.b_id}/orders/{part['id']}/decline"
        assert bazaar.b.post(path, json={"reason": "Sold out"}).status_code == 200
    ((template, params),) = _of_the_buyer(db, "+251911555200")
    assert template == ("order.seller_did_not_answer" if silent else "order.seller_declined")
    assert params["elsewhere"] == 1
    for language in ("en", "am"):
        said = texts.render_telegram(template, params, language)
        assert texts.ELSEWHERE[language] in said
        # Without it nobody reads of another shop.
        alone = texts.render_telegram(template, {**params, "elsewhere": 0}, language)
        assert said == f"{alone}\n{texts.ELSEWHERE[language]}"


def test_decline_on_an_order_that_was_answered_says_so_before_it_asks_why(
    bazaar: Bazaar, db: Session
) -> None:
    _connect(db, A_PHONE, OWNER_TG, "en")
    seller_order = _seller_order(db, _order(bazaar))
    _press(OWNER_TG, f"a:{seller_order.id.hex}")
    assert _status(db, seller_order) == "confirmed"
    said = _press(OWNER_TG, f"d:{seller_order.id.hex}")
    assert "no longer waiting" in said["text"]
    assert not [one for one in _buttons(said["reply_markup"]) if one.startswith("dr:")]
    # And one whose time is over, though nobody has ended it yet.
    late = _seller_order(db, _order(bazaar))
    db.execute(
        update(SellerOrder)
        .where(SellerOrder.id == late.id)
        .values(response_deadline=datetime.now(UTC) - timedelta(minutes=1))
    )
    db.commit()
    said = _press(OWNER_TG, f"d:{late.id.hex}")
    assert "time to answer" in said["text"]
    assert not [one for one in _buttons(said["reply_markup"]) if one.startswith("dr:")]


def test_start_shows_a_buyer_what_a_buyer_needs_and_a_shop_what_a_shop_needs(
    bazaar: Bazaar, db: Session
) -> None:
    bazaar.buyer("0911555201")
    _connect(db, "0911555201", BUYER_TG, "en")
    _connect(db, A_PHONE, OWNER_TG, "am")
    for word in ("/start", "/help"):
        buyer, shop = _say(BUYER_TG, word), _say(OWNER_TG, word)
        assert "the news of your orders" in buyer["text"]
        assert not [w for w in ("/price", "/stock", "/checkin", "/away") if w in buyer["text"]]
        links = [b["url"] for row in buyer["reply_markup"]["inline_keyboard"] for b in row]
        assert [link.split("/en", 1)[1] for link in links] == ["/orders", "", "/help"]
        assert all(w in shop["text"] for w in ("/orders", "/price", "/stock", "/checkin", "/away"))
    # Whoever asks for the orders of a shop and has none finds their own.
    assert "/en/orders" in str(_say(BUYER_TG, "/orders")["reply_markup"])


def test_nobody_reads_that_nothing_was_confirmed(bazaar: Bazaar, db: Session) -> None:
    _connect(db, A_PHONE, OWNER_TG, "en")
    assert "2 listing(s) confirmed" in _say(OWNER_TG, "/checkin")["text"]
    for offer in (bazaar.a128, bazaar.a256):
        path = f"/seller/{bazaar.a_id}/offers/{offer['id']}/pause"
        assert bazaar.a.post(path).status_code == 200
    said = _say(OWNER_TG, "/checkin")["text"]
    assert "0" not in said
    assert said == "Nothing of yours is on sale now, so there is no price to confirm."


def test_a_changed_setting_is_named_by_its_words(db: Session) -> None:
    first = staff_client(db, "0911000801", StaffRole.SUPER_ADMIN)
    staff_client(db, "0911000802", StaffRole.SUPER_ADMIN)
    path = "/admin/settings/sellers.new_shop_open_on_sunday"
    assert first.put(path, json={"value": True}).status_code == 200
    db.rollback()
    row = db.scalar(select(Notification).where(Notification.template == step_texts.SETTING))
    assert row is not None
    for language, words in (
        ("en", "“whether a new shop begins with Sunday as an open day”"),
        ("am", "«አዲስ ሱቅ እሁድን እንደ ክፍት ቀን ይዞ ይጀምር እንደሆነ»"),
    ):
        said = texts.render_telegram(row.template, row.params, language)
        assert words in said
        assert "new_shop_open_on_sunday" not in said
        assert words.strip("“”«»") == row.params[f"words_{language}"]


@pytest.mark.parametrize("language", ["en", "am"])
def test_every_setting_has_words_that_fit_into_a_message(language: str) -> None:
    for key in settings_store.SETTINGS:
        words = setting_words.in_words(key, language)
        assert 10 < len(words) <= 142, key
        assert not [w for w in ("PROVISIONAL", "ጊዜያዊ (", "\n") if w in words], key
        assert key not in words
        # Alone in a message it must say what it is, and name no value that once was.
        leans = r"the same|of th|how many of th|minutes such|ተመሳሳዩ|ከእነዚህ|እንዲህ ያለ|ይህ "
        assert not re.match(leans, words), key
        assert not re.search(r"[a-z_]+\.[a-z_]{6,}|\([^)]*$| below|ከታች ባለ", words), key
        if key not in ("billing.founding_period_ends", "billing.founding_free_months"):
            assert not re.search(r"founder.?s? (?:chose|decision)|መሥራቹ የመረጡ|የመሥራቹ ውሳኔ", words), key
