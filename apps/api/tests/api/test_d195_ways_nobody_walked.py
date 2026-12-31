"""Ways that nobody had walked to their end (D-195).

* A shop that suggests a product hears what MarkX decided, with the reason; one that writes only Amharic
  can suggest.
* The yearly check of a shop (blueprint D.3, AD-01) waits on the staff's first page once it is due, and so
  does a new paper of a shop.
* Telegram says what happened and leads there, where it said only that there is a message; and what the bot
  answers to a press that is too late, or by somebody who has left, is true and leads on.
* Who joins the staff is told so once, and not warned of themselves.
* A report about a review says whether buyers still read it, and shows all of it.

Every test here fails on the code before D-195.
"""

from __future__ import annotations

import uuid
from datetime import UTC, date, datetime, timedelta
from typing import Any

import pytest
from sqlalchemy import select, update
from sqlalchemy.orm import Session as DbSession

from markx.accounts.models import StaffRole
from markx.core.brand import BRAND, BRAND_AM
from markx.notifications import texts
from markx.notifications.models import Notification
from markx.offers import price_list
from markx.ops import waiting
from markx.sellers.models import Seller
from markx.telegram_bot import keyboards
from tests import telegram_play as tg
from tests.api.test_d188_a_price_list import _connect, _data, _many, _say
from tests.api.test_reviews import Bought
from tests.bazaar import A_PHONE, Bazaar
from tests.conftest import ApiClient, error_code
from tests.factories import (
    join_staff,
    propose_product,
    render_product_pictures,
    staff_client,
    upload_document,
)


def _suggest(bazaar: Bazaar, name_am: str, name_en: str) -> Any:
    body = {
        "category_id": bazaar.product["category_id"], "name_am": name_am, "name_en": name_en,
        "specs": {}, "variants": [],
    }  # fmt: skip
    sent = propose_product(bazaar.a, bazaar.a_id, body)
    if sent.status_code == 201:
        render_product_pictures(sent.json()["id"])
    return sent


def _heard(db: DbSession, client: ApiClient) -> list[tuple[str, dict[str, Any]]]:
    db.rollback()
    me = uuid.UUID(client.get("/me").json()["id"])
    return [
        (row.template, row.params)
        for row in db.scalars(
            select(Notification)
            .where(Notification.user_id == me, Notification.template.like("seller.product_%"))
            .order_by(Notification.created_at)
        )
    ]


@pytest.fixture
def bazaar(db: DbSession) -> Bazaar:
    return Bazaar(db)


@pytest.fixture
def plain(bazaar: Bazaar) -> Bazaar:
    """A category without details that must be filled in."""
    made = bazaar.staff.post(
        "/admin/catalog/categories",
        json={"slug": "baskets", "name_am": "ቅርጫቶች", "name_en": "Baskets"},
    )
    assert made.status_code == 201, made.text
    bazaar.product["category_id"] = made.json()["id"]
    return bazaar


def test_a_shop_hears_what_became_of_its_suggestion(plain: Bazaar, db: DbSession) -> None:
    yes = _suggest(plain, "የሐረር ቅርጫት", "Harar basket").json()
    no = _suggest(plain, "ቅርጫት", "Basket").json()
    twice = _suggest(plain, "የሐረር ሞሰብ", "Harari basket").json()
    assert _heard(db, plain.a) == []
    staff = plain.staff
    assert staff.post(f"/admin/catalog/products/{yes['id']}/approve").status_code == 200
    why = "The photo shows another thing."
    assert staff.post(
        f"/admin/catalog/products/{no['id']}/archive", json={"note": why}
    ).status_code == 200  # fmt: skip
    assert staff.post(
        f"/admin/catalog/products/{twice['id']}/merge", json={"into_product_id": yes["id"]}
    ).status_code == 200  # fmt: skip
    shop = {"seller_id": plain.a_id}
    assert _heard(db, plain.a) == [
        ("seller.product_added", {**shop, "product_am": "የሐረር ቅርጫት", "product_en": "Harar basket",
                                  "product_slug": "harar-basket"}),
        ("seller.product_declined", {**shop, "product_am": "ቅርጫት", "product_en": "Basket",
                                     "note": why}),
        ("seller.product_merged", {**shop, "product_am": "የሐረር ሞሰብ",
                                   "product_en": "Harari basket", "product_slug": "harar-basket"}),
    ]  # fmt: skip
    # Nobody else hears of it, and a product that is taken out later is no suggestion any more.
    assert _heard(db, plain.b) == []
    staff.post(f"/admin/catalog/products/{yes['id']}/archive", json={"note": why})
    assert len(_heard(db, plain.a)) == 3


@pytest.mark.parametrize("language", ["en", "am"])
def test_telegram_says_it_too_with_the_way_to_the_price(language: str) -> None:
    seller = uuid.uuid4()
    params = {"seller_id": str(seller), "product_slug": "harar-basket", "note": "secret why"}
    for template in ("seller.product_added", "seller.product_merged", "seller.product_declined"):
        said = texts.render_telegram(template, params, language)
        assert said != texts.GENERIC_TEXT[language]
        assert "secret why" not in said
        (((button,),),) = [
            keyboards.for_notification(template, params, language)["inline_keyboard"]
        ]  # type: ignore[index]
        assert ("harar-basket" in button["url"]) is (template != "seller.product_declined")


def test_a_shop_that_writes_only_amharic_can_suggest_a_product(plain: Bazaar) -> None:
    sent = _suggest(plain, "ነጭ ሽንኩርት", "ነጭ ሽንኩርት")
    assert sent.status_code == 201, sent.text
    assert sent.json()["slug"].startswith("nech-")
    # The same name once more gets another address, and a name without a sound one that MarkX makes.
    assert _suggest(plain, "ነጭ ሽንኩርት", "ነጭ ሽንኩርት").status_code in (201, 409)
    assert _suggest(plain, "፳፰", "28").status_code == 201
    # A link name that staff type themselves is still theirs to choose.
    own = plain.staff.post(
        "/admin/catalog/products",
        json={"category_id": plain.product["category_id"], "name_am": "ሀ", "name_en": "ሀ",
              "slug": "ነጭ", "specs": {}, "variants": []},
    )  # fmt: skip
    assert own.status_code == 422, error_code(own)


def test_the_yearly_check_waits_on_the_first_page_from_its_day(
    bazaar: Bazaar, db: DbSession
) -> None:
    admin = uuid.UUID(bazaar.staff.get("/me").json()["id"])
    now = datetime.now(UTC)

    def waits(at: datetime) -> list[waiting.Waiting]:
        db.rollback()
        return [
            one for one in waiting.what_waits(db, at, user_id=admin, role="super_admin")
            if one.key == "yearly_checks"
        ]  # fmt: skip

    assert waits(now) == []
    day = db.scalar(select(Seller.recheck_due_on).where(Seller.id == uuid.UUID(bazaar.a_id)))
    assert day is not None
    assert waits(now + timedelta(days=363)) == []
    (one,) = waits(now + timedelta(days=366))
    assert (one.path, one.count, one.since) == ("sellers?show=check", 2, day)
    # A closed shop needs none, and one that was checked waits for the next year.
    db.execute(update(Seller).values(recheck_due_on=date.today() - timedelta(days=1)))
    db.commit()
    assert bazaar.b.post(f"/seller/{bazaar.b_id}/close").status_code == 200
    assert [w.count for w in waits(now)] == [1]
    done = bazaar.staff.post(
        f"/admin/sellers/{bazaar.a_id}/recheck", json={"reason": "Licence renewed"}
    )
    assert done.status_code == 200
    assert waits(now) == []


def test_a_new_paper_of_a_shop_waits_there_too(bazaar: Bazaar, db: DbSession) -> None:
    admin = uuid.UUID(bazaar.staff.get("/me").json()["id"])

    def waits() -> list[int]:
        db.rollback()
        found = waiting.what_waits(db, datetime.now(UTC), user_id=admin, role="super_admin")
        return [one.count for one in found if one.key == "yearly_checks"]

    assert waits() == []
    sent = upload_document(bazaar.a, bazaar.a_id, "business_licence", expires_on="2028-01-01")
    assert sent.status_code == 201, sent.text
    assert waits() == [1]
    (row,) = bazaar.staff.get("/admin/sellers", params={"recheck_due": True}).json()
    assert row["id"] == bazaar.a_id
    looked = bazaar.staff.post(
        f"/admin/sellers/{bazaar.a_id}/documents/{sent.json()['id']}/review",
        json={"decision": "accepted"},
    )
    assert looked.status_code == 200, looked.text
    assert waits() == []


def test_a_shop_hears_that_its_new_paper_was_refused(bazaar: Bazaar, db: DbSession) -> None:
    def told() -> list[dict[str, Any]]:
        db.rollback()
        rows = db.scalars(
            select(Notification).where(Notification.template == "seller.paper_refused")
        )
        return [row.params for row in rows]

    paper = upload_document(bazaar.a, bazaar.a_id, "business_licence").json()["id"]
    review = f"/admin/sellers/{bazaar.a_id}/documents/{paper}/review"
    no = {"decision": "rejected", "note": "The date cannot be read."}
    for _ in range(2):  # pressed twice, told once
        assert bazaar.staff.post(review, json=no).status_code == 200
    assert told() == [{"seller_id": bazaar.a_id, "note": no["note"]}]
    assert bazaar.staff.post(review, json={"decision": "accepted"}).status_code == 200
    assert len(told()) == 1


@pytest.mark.parametrize("language", ["en", "am"])
def test_telegram_says_what_happened_and_leads_there(language: str) -> None:
    seller = str(uuid.uuid4())
    leads = {
        "seller.suspended": f"seller/{seller}", "seller.reinstated": f"seller/{seller}",
        "seller.verification_level_changed": f"seller/{seller}",
        "seller.payout_account_changed": f"seller/{seller}/payout",
        "seller.paper_refused": f"seller/{seller}/documents",
        "review.received_for_seller": f"seller/{seller}/reviews",
        "offer.removed_by_staff": f"seller/{seller}/offers",
        "offer.restored_by_staff": f"seller/{seller}/offers",
        "review.seller_replied": "reviews", "report.resolved": "account?show=messages",
        "invitation.not_confirmed": "account?show=messages",
        "auth.telegram_removal_started": "account?show=security",
        "auth.telegram_removed": "account?show=security",
    }  # fmt: skip
    for template, path in leads.items():
        params = {"seller_id": seller} if path.startswith("seller/") else {}
        said = texts.render_telegram(template, params, language)
        assert said != texts.GENERIC_TEXT[language], template
        assert said.startswith({"en": f"{BRAND}", "am": f"{BRAND_AM}"}[language])
        keys = keyboards.for_notification(template, params, language)
        assert keys is not None, template
        ((button,),) = keys["inline_keyboard"]
        assert button["url"].endswith(f"/{language}/{path}"), template


def test_whoever_joins_the_staff_is_not_warned_of_themselves(bazaar: Bazaar, db: DbSession) -> None:
    other = staff_client(db, "0911000211")
    person = ApiClient()
    person.sign_in("0911000212")
    join_staff(bazaar.staff, person, StaffRole.SUPER_ADMIN)

    def told(who: ApiClient) -> list[str]:
        db.rollback()
        me = uuid.UUID(who.get("/me").json()["id"])
        rows = db.scalars(select(Notification.template).where(Notification.user_id == me))
        return sorted(one for one in rows if one.startswith("staff."))

    assert told(person) == ["staff.invitation_confirmed"]
    assert "staff.team_joined" in told(other)


def test_a_report_about_a_review_says_whether_buyers_read_it(bazaar: Bazaar, db: DbSession) -> None:
    bought = Bought(bazaar, [(bazaar.a128, 1)])
    (item,) = bought.items()
    words = "Good phone. " * 30 + "The end."
    review = bought.review(item, body=words).json()
    sent = ApiClient().post(
        "/reports",
        json={"target_type": "review", "target_id": review["id"], "reason": "offensive"},
    )
    assert sent.status_code == 201, sent.text

    def seen() -> tuple[str, str]:
        (row,) = bazaar.staff.get("/admin/reports").json()
        return row["review_status"], row["excerpt"]

    assert seen() == ("published", words.strip())
    hidden = bazaar.staff.post(
        f"/admin/reviews/{review['id']}/moderate", json={"action": "hide", "reason": "Offensive"}
    )
    assert hidden.status_code == 200
    assert seen()[0] == "hidden"


# -- the bot --------------------------------------------------------------------------------

TG = 7_900_195


@pytest.fixture
def owner(db: DbSession, telegram_linking: Any, bazaar: Bazaar) -> Bazaar:
    _connect(db, A_PHONE, TG)
    return bazaar


def _text(answer: dict[str, Any]) -> str:
    return str(answer["text"])


def test_too_late_a_day_brings_the_days_as_they_are_now(owner: Bazaar) -> None:
    long_ago = f"w:{uuid.UUID(owner.a_id).hex}:20260101"
    answer = tg.press(TG, long_ago)
    assert "too near or too far" in _text(answer)
    assert sum(one.startswith("w:") for one in _data(answer)) > 5


def test_we_are_open_after_the_day_says_that_nothing_is_to_be_done(owner: Bazaar) -> None:
    answer = tg.press(TG, f"h:{uuid.UUID(owner.a_id).hex}:20260101")
    assert "Nothing is to be done" in _text(answer)


def test_whoever_left_the_team_reads_nothing_of_an_order(owner: Bazaar, db: DbSession) -> None:
    other = uuid.UUID(owner.b_id).hex  # a shop in which they do not work looks the same
    for data in (f"w:{other}", f"w:{other}:now", f"w:{other}:20270115", f"h:{other}:20270115"):
        said = _text(tg.press(TG, data))
        assert said == "Your role in this store does not allow this.", data


def test_away_of_a_suspended_shop_does_not_speak_of_the_role(owner: Bazaar) -> None:
    stopped = owner.staff.post(
        f"/admin/sellers/{owner.a_id}/suspend", json={"reason": "Papers in question"}
    )
    assert stopped.status_code == 200, stopped.text
    assert "approved and active" in _text(_say(TG, "/away"))


def test_a_shop_that_is_away_finds_the_press_to_come_back(owner: Bazaar) -> None:
    day = (datetime.now(UTC) + timedelta(days=5)).date().isoformat()
    gone = owner.a.put(f"/seller/{owner.a_id}/away", json={"back_on": day})
    assert gone.status_code == 200, gone.text
    shop = uuid.UUID(owner.a_id).hex
    for data in (f"m:{shop}", f"l:{shop}"):
        answer = tg.press(TG, data)
        assert "We are back" in _text(answer)
        assert f"w:{shop}:now" in _data(answer), data


def test_the_products_do_not_end_silently(owner: Bazaar, db: DbSession) -> None:
    _many(db, owner, 43, "Pen {:03d}")
    first = _text(_say(TG, "/offers"))
    assert first.splitlines()[-1] == "1-20 of 45. The next ones: /offers 2"
    second, third = _text(_say(TG, "/offers 2")), _text(_say(TG, "/offers 3"))
    assert second.splitlines()[-1] == "21-40 of 45. The next ones: /offers 3"
    assert third.splitlines()[-1] == "41-45 of 45."
    pens = [
        line.split(":")[0] for words in (first, second, third)
        for line in words.splitlines() if "Pen" in line
    ]  # fmt: skip
    assert len(pens) == len(set(pens)) == 43
    assert _text(_say(TG, "/offers 9")) == first  # beyond the last: from the beginning


def test_the_choice_of_a_long_price_list_says_how_many_one_message_holds(
    owner: Bazaar, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(price_list, "MOST_PRODUCTS", 1)
    words = _text(tg.press(TG, f"m:{uuid.UUID(owner.a_id).hex}"))
    assert "Products in it now: 2." in words
    assert "One message holds 1 of them. The other 1 stand on your shop's page" in words
