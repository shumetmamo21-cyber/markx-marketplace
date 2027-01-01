"""D-207: what the last check found when it played a real week with all parts together. Every test
here fails on the code before it. Telegram and the mail server are played."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

import pytest
from sqlalchemy import text, update
from sqlalchemy.orm import Session as DbSession

from markx.accounts.models import User
from markx.notifications import application_texts, order_email, push
from markx.phones import news as phone_news
from markx.search import service as search
from markx.sellers.models import ReviewState, Seller
from tests import telegram_play as tg
from tests.api.test_d115_digital import _digital
from tests.api.test_d162_before_real_customers import _fact, _marks
from tests.api.test_d166_news_reach_whoever_has_no_telegram import _mails, _set, _work
from tests.api.test_d180_all_of_ethiopia import place_it, quote
from tests.api.test_d188_a_price_list import _asked, _connect
from tests.api.test_d202_inside_telegram import (
    A_TG,
    B_TG,
    SHOP_TG,
    _create,
    _open,
    _state,
    prepared,
)
from tests.api.test_d204_digital_goods_only_on_the_site import _for_sale
from tests.bazaar import A_PHONE, Bazaar
from tests.conftest import ApiClient
from tests.factories import (
    add_to_cart,
    address_body,
    application_body,
    approve_seller,
    image_bytes,
    make_listing,
    say_deliveries,
    say_where_buyers_pay,
    staff_client,
    start_application,
    submit_application,
    town_zones,
)
from tests.standins.smtp import SmtpStandIn

__all__ = ["prepared"]
inside_telegram = pytest.mark.usefixtures("telegram_linking")
APPLICATION = application_texts.APPROVED, application_texts.REJECTED, application_texts.NEEDS_MORE


@pytest.fixture
def bazaar(db: DbSession) -> Bazaar:
    return Bazaar(db)


def _applies_inside(db: DbSession, telegram_id: int, **more: Any) -> tuple[ApiClient, str]:
    """A shop owner who has only Telegram, and no number on the account."""
    db.execute(text("update settings set value = 'false' where key = 'sellers.invite_only'"))
    db.commit()
    page = ApiClient()
    _open(page, telegram_id, **more)
    _create(page)
    made = page.post("/seller/applications", json=application_body())
    assert made.status_code == 201, made.text
    return page, str(made.json()["id"])


# -- 1. what MarkX decided reaches the shop --------------------------------------------------------


@inside_telegram
@pytest.mark.founders_telegram_choice
def test_telegram_is_asked_before_an_application_is_sent(db: DbSession) -> None:
    page, _ = _applies_inside(db, A_TG)
    # Nobody who never let the bot write to them is promised its messages.
    news = page.get("/me/news").json()
    assert (news["by"], news["telegram_refuses"]) == ("none", True)
    assert _state(page)["ask_for_shop"] is True
    assert page.post("/telegram-app/may-write").status_code == 200
    assert _state(page)["ask_for_shop"] is False
    assert page.get("/me/news").json()["by"] == "telegram"
    # Whom the bot may write to already is not asked, and nobody who is only looking around.
    other = ApiClient()
    _open(other, B_TG, allows_write_to_pm=True)
    assert _state(other)["ask_for_shop"] is False
    _create(other)
    assert _state(other)["ask_for_shop"] is False
    assert other.get("/me/news").json()["by"] == "telegram"


@pytest.mark.parametrize("language", ["en", "am"])
def test_an_owner_without_telegram_hears_it_by_email_once(
    bazaar: Bazaar, db: DbSession, email_on: SmtpStandIn, language: str
) -> None:
    owner, shop = start_application(bazaar.staff, "0911000078", tin="0000000078")
    _set(db, "0911000078", "owner@example.com", language=language)
    submit_application(owner, shop)
    more = bazaar.staff.post(
        f"/admin/sellers/{shop}/request-documents", json={"reason": "The licence cannot be read."}
    )
    assert more.status_code == 200, more.text
    _work()
    assert owner.post(f"/seller/{shop}/submit").status_code == 200
    approve_seller(bazaar.staff, shop)
    _work()
    _work()
    said = [one for one in email_on.taken if one.recipient == "owner@example.com"]
    subjects = [application_texts.SUBJECTS[APPLICATION[at]][language] for at in (2, 0)]
    assert [str(one.message["Subject"]).split(": ", 1)[-1] for one in said] == subjects
    for one, template in zip(said, (APPLICATION[2], APPLICATION[0]), strict=True):
        words = one.part("plain").replace("\n", " ")
        assert application_texts.WORDS[template][language] in words
        assert f"/{language}/seller/{shop}" in words
        # Why stands on the page alone.
        assert "licence cannot be read" not in words


def test_a_no_reaches_the_owner_too(bazaar: Bazaar, db: DbSession, email_on: SmtpStandIn) -> None:
    """Saying no closes the shop as well, and that took the news of it away."""
    owner, shop = start_application(bazaar.staff, "0911000079", tin="0000000079")
    _set(db, "0911000079", "owner@example.com")
    submit_application(owner, shop)
    no = bazaar.staff.post(f"/admin/sellers/{shop}/reject", json={"reason": "No such address."})
    assert no.status_code == 200, no.text
    _work()
    assert [one.split(": ", 1)[-1] for one in _mails(email_on, "owner@example.com")] == [
        application_texts.SUBJECTS[application_texts.REJECTED]["en"]
    ]


def test_what_was_decided_is_said_only_while_it_is_so(bazaar: Bazaar, db: DbSession) -> None:
    about = {"seller_id": str(bazaar.a_id)}
    for state, true in (
        (ReviewState.APPROVED, 0), (ReviewState.REJECTED, 1), (ReviewState.NEEDS_DOCUMENTS, 2),
        (ReviewState.PENDING, None),
    ):  # fmt: skip
        db.execute(
            update(Seller)
            .where(Seller.id == uuid.UUID(str(bazaar.a_id)))
            .values(review_state=state.value, status="applied", verification_level=0)
        )
        for at, template in enumerate(APPLICATION):
            still = order_email.still_true(db, template, about, datetime.now(UTC))
            assert still is (at == true), (state, template)
    db.rollback()
    # A shop that was closed afterwards hears no more that it is approved.
    db.execute(
        update(Seller).where(Seller.id == uuid.UUID(str(bazaar.a_id))).values(status="closed")
    )
    assert not order_email.still_true(db, APPLICATION[0], about, datetime.now(UTC))
    db.rollback()
    assert not order_email.still_true(db, APPLICATION[0], {"seller_id": str(uuid.uuid4())}, datetime.now(UTC))  # fmt: skip
    # A phone that says yes to news is told too.
    assert set(APPLICATION) <= phone_news.TEMPLATES


def test_the_first_steps_do_not_call_telegram_done_while_it_refuses(
    bazaar: Bazaar, db: DbSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("markx.sellers.first_steps.linking_available", lambda: True)

    def done() -> bool:
        steps = bazaar.a.get(f"/seller/{bazaar.a_id}/first-steps").json()
        return bool(next(one["done"] for one in steps if one["key"] == "telegram"))

    _connect(db, A_PHONE, SHOP_TG)
    assert done() is True
    db.execute(update(User).where(User.telegram_id == SHOP_TG).values(telegram_refused_at=datetime.now(UTC)))  # fmt: skip
    db.commit()
    assert done() is False


# -- 2. what MarkX checked -------------------------------------------------------------------------


@inside_telegram
@pytest.mark.founders_telegram_choice
def test_no_number_is_called_confirmed_that_nobody_confirmed(bazaar: Bazaar, db: DbSession) -> None:
    page, shop = _applies_inside(db, A_TG, allows_write_to_pm=True)
    submit_application(page, shop)
    approve_seller(bazaar.staff, shop)
    slug = db.scalar(text("select slug from stores where seller_id = :s"), {"s": shop})
    assert ApiClient().get(f"/catalog/stores/{slug}").json()["checks"]["phone_confirmed"] is False
    assert bazaar.staff.get(f"/admin/sellers/{shop}").json()["checks"]["phone_confirmed"] is False
    # Whoever signed in with a code for the number has confirmed it.
    assert ApiClient().get("/catalog/stores/alpha").json()["checks"]["phone_confirmed"] is True


# -- 3. what goes to Telegram has nothing that nobody can buy there ----------------------------------


@inside_telegram
@pytest.mark.usefixtures("prepared")
def test_the_price_list_for_telegram_names_nothing_digital(bazaar: Bazaar, db: DbSession) -> None:
    say_where_buyers_pay(bazaar.a, bazaar.a_id)
    plain = _asked(bazaar.a, bazaar.a_id)
    assert plain["digital_not_in_telegram"] is False
    _for_sale(bazaar, db)
    name = "Sunrise over Entoto"
    made = _asked(bazaar.a, bazaar.a_id)
    assert name in made["text"]  # on the site it is sold
    assert name not in made["text_for_telegram"]
    assert made["digital_not_in_telegram"] is True
    assert made["text_for_telegram"] == plain["text_for_telegram"]
    # In the bot, which says why.
    _connect(db, A_PHONE, SHOP_TG)
    sent = tg.press(SHOP_TG, f"l:{uuid.UUID(str(bazaar.a_id)).hex}:en")
    assert sent["text"] == made["text_for_telegram"]
    asked = tg.press(SHOP_TG, f"m:{uuid.UUID(str(bazaar.a_id)).hex}")
    assert name in asked["text"]
    assert "sold on the site alone" in asked["text"]


@inside_telegram
@pytest.mark.parametrize("ready", [True, False])
def test_a_shop_with_digital_goods_alone_reads_what_is_true(
    bazaar: Bazaar, db: DbSession, request: pytest.FixtureRequest, ready: bool
) -> None:
    if ready:
        request.getfixturevalue("prepared")
    say_where_buyers_pay(bazaar.a, bazaar.a_id)
    _for_sale(bazaar, db)
    for offer in bazaar.a.get(f"/seller/{bazaar.a_id}/offers").json():
        if offer["digital_delivery"] is None:
            path = f"/seller/{bazaar.a_id}/offers/{offer['id']}/pause"
            assert bazaar.a.post(path).status_code == 200
    _connect(db, A_PHONE, SHOP_TG)
    shop = uuid.UUID(str(bazaar.a_id)).hex
    answers = [tg.press(SHOP_TG, f"{verb}:{shop}{more}")["text"] for verb, more in (("l", ":en"), ("m", ""))]  # fmt: skip
    for said in answers:
        assert "buyers can order none" not in said
        assert "buyers cannot order it now" not in said
        if ready:
            assert "sold on the site alone" in said
    if not ready:
        # Every link leads to the site then, which sells it.
        assert "Sunrise over Entoto" in answers[0]
    # Its links lead to the site everywhere, and so do those of the product; a shop with more keeps its own.
    stores = {
        slug: ApiClient().get(f"/catalog/stores/{slug}").json()["only_digital"]
        for slug in ("alpha", "beta")
    }
    assert stores == {"alpha": True, "beta": False}
    if ready:
        product = next(iter(ApiClient().get("/catalog/stores/alpha/offers").json()))["product_slug"]
        for kind, slug, on_the_site in (
            ("store", "alpha", True), ("product", product, True), ("store", "beta", False),
            ("product", bazaar.product["slug"], False),
        ):  # fmt: skip
            sent = bazaar.a.post(
                "/telegram-app/send-file",
                data={"kind": kind, "slug": slug, "lang": "en", "as_photo": "true"},
                files={"file": ("sign.png", image_bytes(), "image/png")},
            )
            assert sent.status_code == 200, sent.text
            last = [one for one in push.read_dev_push_outbox() if one.get("to_chat")][-1]
            assert last["caption"].startswith("https://t.me/") is not on_the_site, (kind, slug)
    # Inside Telegram the page says the same, and on the site the list is there.
    assert "Sunrise over Entoto" in _asked(bazaar.a, bazaar.a_id)["text"]
    bazaar.a.http.cookies.set("markx_in_tg", "1")
    there = _asked(bazaar.a, bazaar.a_id)
    assert (there["text"], there["reason"]) == (None, "digital")
    assert "sold on the site alone" in there["words"]


# -- 4. a buyer in Addis Ababa before staff have entered a neighbourhood ------------------------------


def test_another_place_in_addis_ababa_is_in_addis_ababa(bazaar: Bazaar, db: DbSession) -> None:
    db.execute(text("update delivery_areas set is_active = false"))
    area = town_zones(db, "other_addis_ababa")["other_addis_ababa"]
    say_deliveries(bazaar.a, bazaar.a_id, own=("seller_rider", 150, 1))
    places = ApiClient().get("/delivery/places").json()["places"]
    assert [(one["region"], one["is_other"]) for one in places] == [("addis_ababa", True)]
    buyer = ApiClient()
    buyer.sign_in("0911666098")
    made = buyer.post("/me/addresses", json=address_body(area, place_name="Kality"))
    assert made.status_code == 201, made.text
    add_to_cart(buyer, bazaar.a128["id"])
    asked = quote(buyer, made.json()["id"], {"alpha": "seller_rider"})
    assert asked.status_code == 200, asked.text
    (group,) = asked.json()["groups"]
    assert (group["delivery_fee_santim"], group["to_other_town"]) == (15_000, False)
    placed = place_it(buyer, made.json()["id"], {"alpha": "seller_rider"})
    assert placed.status_code == 201, placed.text
    # What the product's page and the cards say of it is the same.
    offers = ApiClient().get(
        f"/catalog/products/{bazaar.product['slug']}/offers", params={"zone": "other_addis_ababa"}
    )
    one = next(o for o in offers.json()["offers"] if o["store_slug"] == "alpha")
    assert (one["delivery_fee_santim"], one["in_the_same_town"]) == (15_000, True)


def test_the_founder_reads_that_neighbourhoods_are_missing(bazaar: Bazaar, db: DbSession) -> None:
    founder = staff_client(db, "0911000171")
    there = _fact(_marks(founder)[11], "neighbourhoods")
    assert there["yes"] is True
    assert there["have"] > 0
    db.execute(text("update delivery_areas set is_active = false"))
    db.commit()
    assert _fact(_marks(founder)[11], "neighbourhoods")["yes"] is False


# -- 6. "Show more" on the home page ends ------------------------------------------------------------


@pytest.mark.parametrize("shell", ["in_tg", "shell"])
def test_the_home_page_counts_only_what_it_shows(bazaar: Bazaar, db: DbSession, shell: str) -> None:
    say_where_buyers_pay(bazaar.a, bazaar.a_id)
    _digital(bazaar, "key")
    make_listing(bazaar.a, bazaar.a_id, bazaar.catalog["electronics"])
    search.rebuild_all(db)
    db.commit()
    page = ApiClient()
    on_the_site = page.get("/search/home", params={"lang": "en"}).json()
    assert len(on_the_site["others"]) == on_the_site["others_total"]
    page.http.cookies.set(f"markx_{shell}", "app")
    there = page.get("/search/home", params={"lang": "en"}).json()
    assert len(there["others"]) == there["others_total"] == on_the_site["others_total"] - 1
