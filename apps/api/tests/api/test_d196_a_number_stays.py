"""An order's number that was given under another name works everywhere, for ever; and no shop takes a
name that this marketplace ever had (D-196)."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from markx.core import codes, settings_store
from markx.core.brand import EVER, NOW, Name
from markx.notifications import texts
from markx.notifications.models import Notification
from markx.orders import service as orders
from markx.sellers.names import says_ours
from tests.bazaar import Bazaar
from tests.conftest import ApiClient, error_code
from tests.factories import application_body
from tests.money import complete_sale, say_where_shops_pay

ELSEWHEN = "QJ-7K3F9Q"  # letters that no name of ours ever had
HERE = f"{NOW.short}-7K3F9Q"


@pytest.fixture
def bazaar(db: Session) -> Bazaar:
    return Bazaar(db, stock=20)


def _numbered(monkeypatch: pytest.MonkeyPatch, *given: str) -> None:
    left = list(given)
    monkeypatch.setattr(orders, "new_order_code", lambda: left.pop(0))


def test_a_number_from_another_time_is_read_wherever_a_number_is(
    bazaar: Bazaar, db: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    say_where_shops_pay(db)
    monkeypatch.setattr(orders, "new_order_code", lambda: ELSEWHEN)
    part = complete_sale(bazaar, db)
    # The shop, and staff who type it into their search.
    assert bazaar.a.get(f"/seller/{bazaar.a_id}/orders/{part}").json()["order_code"] == ELSEWHEN
    found = bazaar.staff.get(f"/admin/orders/{ELSEWHEN}")
    assert found.status_code == 200, found.text
    assert found.json()["seller_orders"][0]["id"] == part
    # The buyer's own page and messages.
    buyer = ApiClient()
    buyer.sign_in("0911555001")
    (mine,) = buyer.get("/me/orders").json()
    assert mine["code"] == ELSEWHEN
    assert ELSEWHEN in buyer.get("/me/notifications").text
    # What went out by Telegram, in both languages.
    told = db.scalars(select(Notification).where(Notification.params["order_code"].is_not(None)))
    news = {one.template: one.params for one in told}
    assert {"order.placed", "order.placed_for_seller"} <= news.keys(), news.keys()
    for template, params in news.items():
        for language in ("en", "am"):
            assert ELSEWHEN in str(texts.render_telegram(template, params, language)), template
    # The files of staff, and the line of a bill.
    today = datetime.now(timezone(timedelta(hours=3))).date().isoformat()
    for kind in ("seller-orders", "fees"):
        made = bazaar.staff.get(f"/admin/exports/{kind}?first_day={today}&last_day={today}")
        assert ELSEWHEN in made.text, kind


def test_the_database_takes_any_two_letters_and_nothing_else(db: Session) -> None:
    rule = db.scalar(
        text(
            "select pg_get_constraintdef(oid) from pg_constraint where conname = 'ck_orders_code_format'"
        )
    )
    assert rule is not None
    assert "[A-Z]{2}-" in rule
    assert "NOT VALID" not in rule
    for wrong in ("Q-7K3F9Q", "qj-7K3F9Q", "QJ7K3F9Q", "QJ-7K3F90"):
        assert not codes.is_order_code(wrong)
        assert not db.scalar(
            text("select :code ~ '^[A-Z]{2}-[34679ACDEFGHJKMNPQRTUVWXY]{6}$'"), {"code": wrong}
        )


def test_whoever_types_a_number_is_understood(monkeypatch: pytest.MonkeyPatch) -> None:
    before = Name("Zuq", "ዙቅ", "ZQ", "a")
    monkeypatch.setattr(codes, "EVER", (NOW, before))
    assert codes.order_codes_meant("zq 7k3f9q") == ["ZQ-7K3F9Q"]
    assert codes.order_codes_meant(f"{NOW.short}7K3F9Q") == [HERE]
    # Without its first letters it may be of either time, today's first.
    assert codes.order_codes_meant("7k3f9q") == [HERE, "ZQ-7K3F9Q"]
    # Six signs that begin like a short form are the number itself (they were refused before).
    begins = (
        f"{NOW.short}7K3F" if all(c in codes.ORDER_CODE_ALPHABET for c in NOW.short) else "ACDEFG"
    )
    assert codes.order_codes_meant(begins)[0] == f"{NOW.short}-{begins}"
    assert codes.order_codes_meant("QJ-7K3F9Q") == []
    assert codes.normalize_order_code("7k3f9q") == HERE


NAMES = (Name("Zuq", "ዙቅ", "ZQ", "a"), Name("Abuvo Telisk", "አቡቮ ተሊስክ", "AT", "an"), *EVER)


@pytest.mark.parametrize(
    ("name", "ours"),
    [
        ("Zuq", True), ("The Zuq Shop", True), ("ZuqShop", True), ("z u q", True), ("የዙቅ ሱቅ", True),
        ("ዙቅን", True), ("Mezzuqi Coffee", False), ("Zuqama", False), ("መዙቅ", False),
        ("Abuvo Telisk Official", True), ("abuvotelisk", True), ("የአቡቮ ተሊስክ ሱቅ", True),
        ("Abuvo Trading", False), ("ተሊስክ ሱቅ", False), ("MarkX", True), ("LandmarkX", False),
        ("Selam Mobile", False),
    ],
)  # fmt: skip
def test_no_shop_has_a_name_of_ours_neither_todays_nor_an_earlier_one(
    name: str, ours: bool
) -> None:
    ever = (
        NAMES
        if any(one.latin == "MarkX" for one in NAMES)
        else (*NAMES, Name("MarkX", "ማርክኤክስ", "MX", "a"))
    )
    assert says_ours(name, ever) is ours


@pytest.mark.parametrize("ours", ["{name}", "{name}-official", "the-{name}"])
def test_nor_a_link_that_says_it(db: Session, bazaar: Bazaar, ours: str) -> None:
    settings_store.set_setting(db, "sellers.invite_only", False)
    db.commit()
    for one in EVER:
        slug = ours.format(name="-".join(one.latin.lower().split()))
        body = application_body(tin="0011111111", store_slug=slug, trade_name="Selam Mobile")
        answer = bazaar.buyer()[0].post("/seller/applications", json=body)
        assert error_code(answer) == "store_name_ours", slug
