"""Small things of D-200 for staff, buyers and shops: a hidden review is told, the list of suggestions
says what each is, the email of a bill says where to pay, and a search that can write nothing alarms."""

from __future__ import annotations

from datetime import timedelta

import pytest
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from markx.billing import service as billing
from markx.core import settings_store
from markx.core.brand import NOW
from markx.notifications import email_texts, order_email_texts, texts
from markx.notifications.models import Notification
from markx.ops import checks
from markx.search import service as search
from markx.search.models import SearchDocument
from markx.worker.runner import run_once
from tests.api.test_d193_the_search_at_night import AT_TWO, BEFORE, SEARCH_JOBS
from tests.api.test_reviews import Bought
from tests.bazaar import Bazaar
from tests.factories import make_product, propose_product


@pytest.fixture
def bazaar(db: Session) -> Bazaar:
    return Bazaar(db)


def test_whose_review_is_hidden_reads_that_and_why(bazaar: Bazaar, db: Session) -> None:
    sale = Bought(bazaar, [(bazaar.a128, 1)])
    review = sale.review(
        sale.items()[0], product_rating=1, seller_rating=1, body="Rude words"
    ).json()
    why = "Rude words about a person"
    path = f"/admin/reviews/{review['id']}/moderate"
    hidden = bazaar.staff.post(path, json={"action": "hide", "reason": why})
    assert hidden.status_code == 200, hidden.text
    (told,) = [
        one
        for one in sale.buyer.get("/me/notifications").json()
        if one["template"] == "review.hidden"
    ]
    assert told["params"]["note"] == why
    assert told["params"]["product_en"]
    # Outside MarkX only that it is so: the reason may name somebody.
    for language in ("en", "am"):
        said = texts.render_telegram("review.hidden", told["params"], language)
        # Its shop still reads it, so nobody is told that nobody does.
        assert "nobody else" not in said
        assert "ማንም" not in said
        assert why not in said
        assert said != texts.render_telegram("nothing.of_this_name", {}, language)
    # Shown again: nobody is told a second time that it is hidden.
    assert (
        bazaar.staff.post(path, json={"action": "publish", "reason": "All right"}).status_code
        == 200
    )
    db.rollback()
    of_it = select(Notification).where(Notification.template == "review.hidden")
    assert len(db.scalars(of_it).all()) == 1


def test_the_list_of_suggestions_says_what_each_is(bazaar: Bazaar) -> None:
    body = {
        "category_id": str(bazaar.catalog["electronics"]), "name_en": "Harar basket", "name_am": "የሐረር ቅርጫት",
        "description_en": "Woven   by hand\nin Harar",
    }  # fmt: skip
    made = propose_product(bazaar.a, bazaar.a_id, body)
    assert made.status_code == 201, made.text
    sorts = set()
    for language in ("en", "am"):
        (row,) = bazaar.staff.get(
            f"/admin/catalog/products?status=pending_review&lang={language}"
        ).json()
        assert row["description"] == "Woven by hand in Harar"
        sorts.add(row["category"])
    assert len(sorts) == 2  # in the language of whoever reads
    assert "" not in sorts


@pytest.mark.parametrize("language", ["en", "am"])
def test_the_email_of_a_bill_has_a_line_for_each_way_to_pay(db: Session, language: str) -> None:
    ways = "telebirr 0911 000 000 (MarkX)\r\n\r\n  CBE 1000 2000 3000  \nBank of Abyssinia 55"
    settings_store.set_setting(db, "billing.markx_payment_details", ways)
    where = billing.payment_details(db)
    assert where == "telebirr 0911 000 000 (MarkX)\nCBE 1000 2000 3000\nBank of Abyssinia 55"
    params = {order_email_texts.WHERE_TO_PAY: where, "week": "2027-01-01", "count": 3}
    for template in sorted(order_email_texts.ASKS_FOR_THE_BILL):
        said = order_email_texts.lines(template, params, language)
        assert said[-3:] == tuple(where.split("\n")), template
        assert said[-4] == {"en": "Pay here:", "am": "እዚህ ይክፈሉ፦"}[language]
    # One that is paid asks for nothing.
    paid = order_email_texts.lines("bill.paid", params, language)
    assert "CBE 1000 2000 3000" not in paid


def test_a_search_that_can_write_no_entry_at_all_alarms(
    bazaar: Bazaar, db: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    for slug in ("one", "two"):
        make_product(bazaar.staff, bazaar.catalog, slug=f"phone-{slug}", name_en=f"Phone {slug}")
    run_once(AT_TWO - timedelta(days=2))
    many = len(db.scalars(select(SearchDocument.product_id)).all())
    assert many >= 1

    def every_one_fails(*_: object, **__: object) -> None:
        raise RuntimeError("nothing can be written")

    monkeypatch.setattr(search, "rebuild_document", every_one_fails)
    db.execute(update(SearchDocument).values(updated_at=BEFORE))
    db.commit()
    now = AT_TWO
    for _ in range(3):
        (done,) = [
            one for one in run_once(now, jobs=SEARCH_JOBS).jobs if one.name == "search.rebuild_all"
        ]
        assert not done.ok
        now += timedelta(hours=3)
    db.rollback()
    found = [one for one in checks.failing_jobs(db, now) if "search.rebuild_all" in one.summary]
    assert len(found) == 1
    # Nothing was written down as done: the night is made up for as soon as it works again.
    monkeypatch.undo()
    assert {
        one.name: one.result for one in run_once(now + timedelta(hours=9), jobs=SEARCH_JOBS).jobs
    }["search.rebuild_all"] == many


@pytest.mark.parametrize("language", ["en", "am"])
def test_an_email_does_not_speak_of_telegram_where_it_is_switched_off(language: str) -> None:
    def said(telegram: bool) -> str:
        made = email_texts.order_email(
            to="somebody@example.com", language=language, template="order.seller_confirmed",
            params={"order_code": f"{NOW.short}-ACD347"}, link="https://example.com/en/orders", connect=False,
            contact="", origin="https://example.com", telegram=telegram,
        )  # fmt: skip
        return made.text + made.html

    word = {"en": "Telegram", "am": "ቴሌግራም"}[language]
    assert word in said(True)
    assert word not in said(False)
    assert f"{NOW.short}-ACD347" in said(False)
