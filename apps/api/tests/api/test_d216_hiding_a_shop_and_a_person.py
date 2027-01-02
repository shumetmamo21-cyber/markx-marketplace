"""D-216: a person hides a shop, and what another person writes. Every test here fails on the code before."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session as DbSession

from markx.questions import service as questions
from markx.saying_no import service as saying_no
from markx.saying_no.models import HiddenShop, HiddenWriter
from markx.trust.models import Review
from markx.worker import outbox
from tests.api.test_d119_email_sign_in import PASSWORD, _register
from tests.api.test_reviews import Bought
from tests.bazaar import Bazaar
from tests.conftest import ApiClient, error_code
from tests.factories import add_to_cart, join_team, make_listing

HERE = "198.51.100.91"


@pytest.fixture
def bazaar(db: DbSession, telegram_linking: Any) -> Bazaar:
    made = Bazaar(db, stock=60)
    made.own = make_listing(  # type: ignore[attr-defined]
        made.a, made.a_id, made.catalog["electronics"], title_en="Lamp of Alpha", quantity=9
    )
    outbox.drain(limit=None)
    return made


def _hide(who: ApiClient, slug: str = "alpha") -> Any:
    return who.post("/hidden/shops", json={"store_slug": slug})


def _found(who: ApiClient, words: str) -> list[str]:
    answer = who.get("/search", params={"q": words, "lang": "en"}).json()
    return [one["slug"] for one in answer["results"]]


def _offers(who: ApiClient, slug: str) -> set[str]:
    return {
        one["store_slug"] for one in who.get(f"/catalog/products/{slug}/offers").json()["offers"]
    }


def _home(who: ApiClient) -> set[str]:
    answer = who.get("/search/home", params={"lang": "en"}).json()
    lists = [value for value in answer.values() if isinstance(value, list)]
    return {one["slug"] for found in lists for one in found if "slug" in one}


def _own(bazaar: Bazaar) -> str:
    found = ApiClient().get("/search", params={"q": "lamp", "lang": "en"}).json()["results"]
    return str(found[0]["slug"])


@pytest.mark.parametrize("with_an_account", [True, False])
def test_its_goods_offers_and_page_are_gone_for_this_person_alone(
    bazaar: Bazaar, with_an_account: bool
) -> None:
    who = bazaar.buyer()[0] if with_an_account else ApiClient(ip=HERE)
    stranger = ApiClient(ip=HERE)  # the honest neighbour at the same address
    shared, own = bazaar.product["slug"], _own(bazaar)
    before = {
        "search": _found(who, "lamp"), "offers": _offers(who, shared), "home": _home(who),
        "page": who.get("/catalog/stores/alpha").status_code,
        "product": who.get(f"/catalog/products/{own}").status_code,
    }  # fmt: skip
    assert before == {
        "search": [own], "offers": {"alpha", "beta"}, "home": {own, shared}, "page": 200,
        "product": 200,
    }  # fmt: skip

    assert _hide(who).status_code == 200
    assert _hide(who).status_code == 200  # twice is once
    assert _found(who, "lamp") == []
    assert _offers(who, shared) == {"beta"}
    assert _home(who) == {shared}
    for path in (
        "/catalog/stores/alpha",
        f"/catalog/products/{own}",
        "/catalog/stores/alpha/reviews",
    ):
        gone = who.get(path)
        assert (gone.status_code, error_code(gone)) == (404, "store_hidden"), path
        assert gone.json()["error"]["details"] == {"store_slug": "alpha", "store_name": "Alpha"}
    # What both shops sell stays, at the price of the one that is left.
    found = who.get("/search", params={"q": "samsung", "lang": "en"}).json()
    (card,) = [one for one in found["on_cards"] if one["product_id"] == bazaar.product["id"]]
    assert card["store_name"] == "Beta"
    assert card["price_santim"] == 1_790_000
    assert who.get("/search", params={"q": "lamp", "store": "alpha"}).status_code == 404

    assert _found(stranger, "lamp") == [own]
    assert _offers(stranger, shared) == {"alpha", "beta"}
    assert stranger.get("/catalog/stores/alpha").status_code == 200

    kept = who.get("/hidden").json()
    assert [one["store_name"] for one in kept["shops"]] == ["Alpha"]
    assert kept["people"] == []
    assert stranger.get("/hidden").json() == {"shops": [], "people": []}
    assert who.delete(f"/hidden/{kept['shops'][0]['id']}").status_code == 200
    assert _found(who, "lamp") == [own]
    assert who.get("/hidden").json()["shops"] == []


def test_what_only_it_sells_of_the_shared_catalogue_is_gone_too(bazaar: Bazaar) -> None:
    """Beta pauses: then Alpha alone sells the phone."""
    who = bazaar.buyer()[0]
    paused = bazaar.b.post(f"/seller/{bazaar.b_id}/offers/{bazaar.b128['id']}/pause")
    assert paused.status_code == 200, paused.text
    outbox.drain(limit=None)
    slug = bazaar.product["slug"]
    assert slug in _home(who)
    _hide(who)
    assert slug not in _home(who)
    assert slug not in _found(who, "samsung")
    who.delete("/hidden/shops/alpha")
    assert slug in _home(who)


def test_what_lies_in_the_cart_from_there_goes_out_and_comes_back_by_hand(bazaar: Bazaar) -> None:
    who = bazaar.buyer()[0]
    add_to_cart(who, bazaar.a128["id"])
    add_to_cart(who, bazaar.b128["id"])
    assert _hide(who).json() == {"out_of_the_cart": 1}
    groups = who.get("/cart").json()["groups"]
    assert [one["store_slug"] for one in groups] == ["beta"]
    again = who.put(f"/cart/items/{bazaar.a128['id']}", json={"quantity": 1})
    assert again.status_code == 404, again.text


def test_a_shop_of_ones_own_is_not_hidden_and_staff_see_everything(bazaar: Bazaar) -> None:
    refused = _hide(bazaar.a)
    assert (refused.status_code, error_code(refused)) == (403, "own_store_hidden")
    assert _hide(bazaar.a, "beta").status_code == 200
    assert _hide(bazaar.staff).status_code == 403
    assert _hide(ApiClient(), "no-such-shop").status_code == 404


def test_what_a_browser_hid_is_the_accounts_after_signing_in(bazaar: Bazaar, db: DbSession) -> None:
    visitor = ApiClient(ip=HERE)
    _hide(visitor)
    signed = visitor
    assert _register(signed, "hides@example.com").status_code == 201
    assert signed.get("/me").json()["hides"] is True
    assert [one["store_slug"] for one in signed.get("/hidden").json()["shops"]] == ["alpha"]
    db.rollback()
    rows = db.scalars(select(HiddenShop)).all()
    assert [(row.user_id is not None, row.browser_hash) for row in rows] == [(True, None)]


def _asked(bazaar: Bazaar, buyer: ApiClient, words: str) -> str:
    path = f"/catalog/products/{bazaar.product['slug']}/questions"
    made = buyer.post(
        path, json={"store_slug": "alpha", "question": words, "idempotency_key": uuid.uuid4().hex}
    )
    assert made.status_code == 201, made.text
    question = str(made.json()[0]["id"])
    answered = bazaar.a.post(
        f"/seller/{bazaar.a_id}/questions/{question}/answer", json={"answer": "Yes."}
    )
    assert answered.status_code == 200, answered.text
    return question


def _read(bazaar: Bazaar, who: ApiClient) -> list[str]:
    path = f"/catalog/products/{bazaar.product['slug']}/questions"
    return [one["question"] for one in who.get(path, params={"limit": 50}).json()]


def test_nothing_more_from_whoever_asked_and_nobody_learns_who_it_is(
    bazaar: Bazaar, db: DbSession
) -> None:
    rude, kind, reader = bazaar.buyer()[0], bazaar.buyer()[0], bazaar.buyer()[0]
    first = _asked(bazaar, rude, "Are you thieves?")
    _asked(bazaar, kind, "Is the box closed?")
    hid = reader.post("/hidden/people", json={"question_id": first})
    assert (hid.status_code, hid.json()) == (200, {"ok": True})
    _asked(bazaar, rude, "Answer me!")  # what they write afterwards too
    assert _read(bazaar, reader) == ["Is the box closed?"]
    assert len(_read(bazaar, kind)) == 3
    listed = reader.get("/hidden").json()
    assert [set(one) for one in listed["people"]] == [{"id", "product_name", "hidden_at"}]
    assert rude.get("/me").json()["id"] not in str(listed)

    # After 90 days MarkX forgets who asked (D-172), and what was hidden stays hidden.
    later = datetime.now(UTC) + timedelta(days=91)
    assert questions.forget_askers(db, later) == 3
    db.commit()
    assert _read(bazaar, reader) == ["Is the box closed?"]
    assert len(reader.get("/hidden").json()["people"]) == 3
    for one in reader.get("/hidden").json()["people"]:
        reader.delete(f"/hidden/{one['id']}")
    assert len(_read(bazaar, reader)) == 3


def test_ones_own_words_are_not_hidden_and_one_thing_is_named(bazaar: Bazaar) -> None:
    writer = bazaar.buyer()[0]
    question = _asked(bazaar, writer, "Is it new?")
    own = writer.post("/hidden/people", json={"question_id": question})
    assert (own.status_code, error_code(own)) == (403, "own_words_hidden")
    assert writer.post("/hidden/people", json={}).status_code == 422
    nobody = writer.post("/hidden/people", json={"review_id": str(uuid.uuid4())})
    assert (nobody.status_code, error_code(nobody)) == (404, "words_not_found")


def test_a_hidden_shop_says_nothing_on_a_shared_page_either(bazaar: Bazaar) -> None:
    reader = ApiClient(ip=HERE)
    _asked(bazaar, bazaar.buyer()[0], "Is the box closed?")
    assert _read(bazaar, reader) == ["Is the box closed?"]
    _hide(reader)
    assert _read(bazaar, reader) == []


def test_a_browsers_list_goes_with_its_cookie(bazaar: Bazaar, db: DbSession) -> None:
    _hide(ApiClient(ip=HERE))
    _hide(bazaar.buyer()[0])
    now = datetime.now(UTC)
    assert saying_no.forget_browsers(db, now + timedelta(days=364)) == 0
    assert saying_no.forget_browsers(db, now + timedelta(days=366)) == 1
    db.commit()
    assert db.scalar(select(func.count()).select_from(HiddenShop)) == 1


def test_the_role_for_analysis_reads_none_of_it(db: DbSession) -> None:
    for table in ("hidden_shops", "hidden_writers", "buyer_refusals"):
        may = db.scalar(text(f"select has_table_privilege('markx_readonly', '{table}', 'select')"))
        assert may is False, table
    assert db.scalar(select(func.count()).select_from(HiddenWriter)) == 0


# -- what the review found -----------------------------------------------------------------------------


def _search(who: ApiClient, **chosen: Any) -> dict[str, Any] | None:
    answer = who.get("/search", params={"q": "Galaxy", "lang": "en", **chosen}).json()
    return dict(answer["results"][0]) if answer["results"] else None


def test_filters_and_cards_count_only_what_this_person_sees(bazaar: Bazaar) -> None:
    """Alpha asks 18,500 birr and Beta 17,900."""
    who, beside = ApiClient(ip=HERE), ApiClient(ip=HERE)
    assert _hide(who, "beta").status_code == 200
    assert _search(who, max_price=1_800_000) is None
    found = _search(who, min_price=1_800_000)
    assert found is not None
    assert (found["min_price_santim"], found["seller_count"]) == (1_850_000, 1)
    theirs = _search(beside, max_price=1_800_000)
    assert theirs is not None
    assert (theirs["min_price_santim"], theirs["seller_count"]) == (1_790_000, 2)


def test_what_only_a_hidden_shop_has_in_stock_is_not_in_stock(bazaar: Bazaar) -> None:
    for offer in (bazaar.b128,):
        bazaar.b.put(f"/seller/{bazaar.b_id}/offers/{offer['id']}/stock", json={"on_hand": 0})
    outbox.drain(limit=None)
    who, beside = bazaar.buyer()[0], ApiClient()
    assert _hide(who).status_code == 200
    assert _search(who, in_stock=True) is None
    there = _search(who)
    assert there is not None
    assert (there["in_stock"], there["offer_count"]) == (False, 1)
    assert _search(beside, in_stock=True) is not None
    # Nor does a shop whose bill is late make it one that can be had.
    assert bazaar.product["slug"] not in {
        one["slug"]
        for row in ("popular", "newest", "best_prices")
        for one in who.get("/search/home", params={"lang": "en"}).json()[row]
    }


def test_what_was_not_found_because_it_is_hidden_is_no_gap(bazaar: Bazaar, db: DbSession) -> None:
    who = bazaar.buyer()[0]
    _hide(who)
    assert _found(who, "lamp") == []
    db.rollback()
    missing = db.execute(
        text("select count(*) from search_queries where normalized = 'lamp' and result_count = 0")
    ).scalar_one()
    assert missing == 0


def test_hidden_words_stay_hidden_when_their_writer_goes(bazaar: Bazaar, db: DbSession) -> None:
    bought = Bought(bazaar, [(bazaar.a128, 1)])
    writer, reader = bought.buyer, bazaar.buyer()[0]
    question = _asked(bazaar, writer, "Are you thieves?")
    wrote = bought.review(bought.items()[0], body="Thieves, all of them.")
    assert wrote.status_code in (200, 201), wrote.text
    review = db.scalars(select(Review.id)).one()
    assert "Are you thieves?" in _read(bazaar, reader)
    assert reader.post("/hidden/people", json={"question_id": question}).status_code == 200
    assert "Are you thieves?" not in _read(bazaar, reader)
    user_id = uuid.UUID(writer.get("/me").json()["id"])
    saying_no.forget_a_writer(db, user_id)
    db.execute(text("delete from hidden_writers where writer_user_id = :u"), {"u": user_id})
    db.execute(
        text("update product_questions set asker_user_id = null where asker_user_id = :u"),
        {"u": user_id},
    )
    db.commit()
    assert "Are you thieves?" not in _read(bazaar, reader)
    shown = reader.get(f"/catalog/products/{bazaar.product['slug']}/reviews").json()
    assert str(review) not in str(shown)
    rows = db.scalars(select(HiddenWriter)).all()
    assert {(row.writer_user_id, row.question_id is None, row.review_id) for row in rows} == {
        (None, False, None), (None, True, review),
    }  # fmt: skip
    assert len(reader.get("/hidden").json()["people"]) == 2


def test_an_unusual_cookie_switches_nothing_off_and_whoever_works_there_sees_the_shop(
    bazaar: Bazaar, db: DbSession
) -> None:
    from markx.saying_no import hidden

    visitor = ApiClient(ip=HERE)
    _hide(visitor)
    mine = "; ".join(f"{name}={value}" for name, value in visitor.http.cookies.items())
    strange = f'consent={{"a": "b c"}}; {mine}'.encode("latin-1")
    session, browser = hidden._from([(b"cookie", strange)])
    assert (session, browser is not None) == (None, True)
    # Somebody hid a shop, and works there later.
    later = bazaar.buyer()[0]
    _hide(later)
    assert later.get("/catalog/stores/alpha").status_code == 404
    join_team(bazaar.a, bazaar.a_id, later)
    assert later.get("/catalog/stores/alpha").status_code == 200


def test_after_signing_in_the_cart_has_nothing_of_a_hidden_shop(bazaar: Bazaar) -> None:
    account = ApiClient()
    _register(account, "cart@example.com")
    add_to_cart(account, bazaar.a128["id"])
    add_to_cart(account, bazaar.b128["id"])
    browser = ApiClient(ip=HERE)
    _hide(browser)
    signed = browser.post(
        "/auth/email/sign-in", json={"email": "cart@example.com", "password": PASSWORD}
    )
    assert signed.status_code == 200, signed.text
    assert [group["store_slug"] for group in browser.get("/cart").json()["groups"]] == ["beta"]
    # Nor from the cart of a visitor who signs in to an account that has hidden the shop.
    visitor = ApiClient(ip="198.51.100.97")
    add_to_cart(visitor, bazaar.a256["id"])
    signed = visitor.post(
        "/auth/email/sign-in", json={"email": "cart@example.com", "password": PASSWORD}
    )
    assert signed.status_code == 200, signed.text
    # The number in the page's head says the same before the cart is opened and after.
    counted = visitor.get("/cart/count").json()
    assert [group["store_slug"] for group in visitor.get("/cart").json()["groups"]] == ["beta"]
    assert visitor.get("/cart/count").json() == counted == {"items": 1}
