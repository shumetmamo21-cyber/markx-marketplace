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
from markx.worker import outbox
from tests.api.test_d119_email_sign_in import _register
from tests.bazaar import Bazaar
from tests.conftest import ApiClient, error_code
from tests.factories import add_to_cart, make_listing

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
