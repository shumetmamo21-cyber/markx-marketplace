"""D-169: a buyer finds it, in any words.

The proof stands on a pretend market: goods and searches that were made up by helpers who had
not seen the list of words (`search_eval/pretend_market/README.md`). No search here is real.
"""

from __future__ import annotations

import time
from collections import Counter
from datetime import UTC, datetime
from typing import Any

import pytest
from sqlalchemy import func, select, text, update
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session as DbSession

from markx.accounts.models import StaffRole
from markx.amharic import texts
from markx.audit.models import AuditLog
from markx.catalog.models import ProductTranslation
from markx.core.db import get_engine, get_side_engine, session_scope
from markx.offers.models import Inventory
from markx.search import selectors, service
from markx.search.models import SearchDocument, SearchQuery, SearchWords
from markx.search.vocabulary import lock_the_list
from markx.worker.jobs import JOBS
from markx.worker.runner import run_once
from tests import market
from tests.conftest import ApiClient, error_code
from tests.factories import staff_client
from tests.market import Good


def _good(slug: str, category: str, en: str = "", am: str = "", brand: str = "") -> Good:
    return Good(slug, category, en, am, brand, 100, slug, slug)


def _found(db: DbSession, typed: str, **asked: Any) -> dict[str, Any]:
    out = selectors.search(db, typed, language="am", log=False, **asked)
    db.rollback()
    return out


def _slugs(db: DbSession, typed: str) -> list[str]:
    return [card["slug"] for card in _found(db, typed)["results"]]


# -- the proof -----------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("goods", "searches"),
    [
        ("goods.csv", ("queries.csv", "queries_held_back.csv")),
        ("goods_new.csv", ("queries_new.csv",)),
        ("goods_last.csv", ("queries_last.csv",)),
    ],
)
def test_of_a_hundred_searches_ninety_find_it_among_the_first_three(
    db: DbSession, goods: str, searches: tuple[str, ...]
) -> None:
    stock = market.goods(goods)
    one_language = Counter((bool(good.name_en), bool(good.name_am)) for good in stock)
    assert min(one_language[True, False], one_language[False, True]) >= len(stock) * 0.33 - 1
    family = {good.slug: good.family for good in stock}
    market.open_market(db, stock)
    for name in searches:
        asked = market.searches(name)
        assert {one.kind for one in asked} == {"amharic", "english", "latin_amharic"}
        missed, another_kind = [], []
        for one in asked:
            top = _slugs(db, one.query)
            if not one.expected & set(top[:3]):
                missed.append(one.query)
            if top and family[top[0]] not in {family[slug] for slug in one.expected}:
                another_kind.append((one.query, top[0]))
        assert len(missed) <= len(asked) * 0.1, missed
        # "Men's Ethiopian suit" for a suit stands in another family of the labels.
        assert [query for query, _ in another_kind if query != "ሱፍ ሙሉ ልብስ"] == [], another_kind


def test_with_five_thousand_goods_a_search_is_quick(db: DbSession) -> None:
    market.open_market(db, market.goods())
    market.many(db, 10)
    took = []
    for one in market.searches():
        begun = time.perf_counter()
        selectors.search(db, one.query, language="am", log=False)
        took.append(time.perf_counter() - begun)
        db.rollback()
    took.sort()
    assert took[int(len(took) * 0.95)] < 0.3, [round(one, 3) for one in took[-20:]]


def test_no_query_is_compiled_first_however_dear_the_database_takes_it_for() -> None:
    """For 20 rows of a search PostgreSQL once worked 677 of 677 thousandths of a second at compiling
    the query (D-182): it had guessed how many rows there are, and guesses so on every table that it
    has not counted yet."""
    for engine in (get_engine(), get_side_engine()):
        with engine.connect() as connection:
            for above in ("jit_above_cost", "jit_inline_above_cost", "jit_optimize_above_cost"):
                connection.execute(text(f"set local {above} = 0"))
            plan = connection.execute(
                text("explain (analyze) select count(*) from categories where position >= 0")
            ).scalars()
            assert not [line for line in plan if line.startswith("JIT")]


# -- the searches the founder named ----------------------------------------------------------


@pytest.fixture
def shelf(db: DbSession) -> DbSession:
    market.open_market(
        db,
        [
            _good("charger-am", "electronics-accessories", am="የስልክ ቻርጀር"),
            _good("fridge-am", "kitchen", am="ማቀዝቀዣ 200 ሊትር"),
            _good("chair-en", "furniture", en="Office chair"),
            _good("womens-shoes", "shoes", am="የሴቶች ጫማ"),
            _good("mens-shoes", "shoes", en="Men's shoes, brown"),
            _good("phone", "phones", en="Samsung Galaxy A16", brand="Samsung"),
            _good("phone-case", "electronics-accessories", en="Phone case, silicone"),
            _good("scarf", "clothing", en="Silk scarf, red"),
            _good("dinner-set", "kitchen", en="Dinner set, 12 pieces"),
            _good("speaker", "tv-and-audio", en="Bluetooth speaker"),
        ],
    )
    return db


@pytest.mark.parametrize(
    ("typed", "first"),
    [
        ("charger", "charger-am"), ("fridge", "fridge-am"), ("ወንበር", "chair-en"),
        ("ሴት ጫማ", "womens-shoes"), ("yeset chama", "womens-shoes"), ("ጫማዎች ለወንዶች", "mens-shoes"),
        ("የጫማ", "mens-shoes"), ("ጫማው", "mens-shoes"), ("chargr", "charger-am"),
        ("ስልክ", "phone"), ("silk samsung", "phone"), ("silk scarf", "scarf"),
        ("dinner set", "dinner-set"), ("makezkeza", "fridge-am"),
    ],
)  # fmt: skip
def test_the_other_language_and_the_small_endings(shelf: DbSession, typed: str, first: str) -> None:
    assert first in _slugs(shelf, typed)[:2], _slugs(shelf, typed)
    if typed not in ("የጫማ", "ጫማው"):
        assert _slugs(shelf, typed)[0] == first


def test_another_kind_of_goods_never_stands_on_top(shelf: DbSession) -> None:
    """A phone case holds the word and is no phone; a speaker stands beside the TVs."""
    found = _slugs(shelf, "phone")
    assert found[0] == "phone"
    assert set(found[1:]) <= {"phone-case", "charger-am"}
    television = _found(shelf, "tv")
    assert (television["total"], television["results"]) == (0, [])
    leads_to = [*television["did_you_mean"], *television["near"]]
    assert "speaker" in [card["slug"] for card in leads_to]


def test_the_name_of_the_category_above_finds_goods_too(shelf: DbSession) -> None:
    for typed in ("electronics", "ኤሌክትሮኒክስ"):
        assert {"phone", "phone-case", "charger-am", "speaker"} == set(_slugs(shelf, typed))
    # After everything that fits better.
    assert _slugs(shelf, "furniture") == ["chair-en"]


# -- no dead ends ----------------------------------------------------------------------------


def test_a_brand_that_nobody_sells_is_named(shelf: DbSession, db: DbSession) -> None:
    found = _found(shelf, "puma shoes")
    assert {card["slug"] for card in found["results"]} == {"womens-shoes", "mens-shoes"}
    assert found["without"] == ["puma"]
    # Staff read it among what was not found.
    ApiClient().get("/search", params={"q": "puma shoes"})
    db.rollback()
    assert db.scalars(select(SearchQuery.result_count)).all() == [0]


def test_a_filter_that_hides_them_is_no_missing_brand(shelf: DbSession, db: DbSession) -> None:
    visitor = ApiClient()
    hidden = visitor.get("/search", params={"q": "samsung phone", "max_price": 100}).json()
    assert (hidden["total"], hidden["without"]) == (0, [])
    for typed in ("samsung phone", "sams phone"):
        whole = visitor.get("/search", params={"q": typed}).json()
        assert (whole["total"], whole["without"]) == (1, []), typed


def test_nothing_but_signs_finds_nothing(shelf: DbSession) -> None:
    visitor = ApiClient()
    for typed in ("s", "'s", "S s", "?!", "😀"):
        assert visitor.get("/search", params={"q": typed}).json()["results"] == [], typed
        assert visitor.get("/search/suggest", params={"q": typed}).json() == [], typed
    # No words at all are every product, as before.
    assert visitor.get("/search").json()["total"] == 10


def test_what_an_earlier_version_wrote_is_written_anew_at_once(
    shelf: DbSession, db: DbSession
) -> None:
    """A search document of before D-169 has the full words only, and no kind."""
    db.execute(
        update(SearchDocument).values(
            tsv=func.to_tsvector("simple", SearchDocument.search_text), kinds=None, form=0
        )
    )
    db.commit()
    # Found already, by the word as it was typed.
    assert "mens-shoes" in _slugs(shelf, "shoes")
    unread = select(func.count()).select_from(SearchDocument).where(SearchDocument.kinds.is_(None))
    assert db.scalar(unread) == 10
    assert service.rebuild_older(db) == 10
    db.commit()
    assert db.scalar(unread) == 0
    assert service.rebuild_older(db) == 0
    assert "search.rebuild_older" in {job.name for job in JOBS}


def test_a_category_without_goods_leads_to_what_is_near(shelf: DbSession) -> None:
    visitor = ApiClient()
    bags = visitor.get("/search", params={"category": "bags-and-jewellery"}).json()
    assert bags["total"] == 0
    # From the category above it, that has some.
    assert {card["slug"] for card in bags["near"]} == {"womens-shoes", "mens-shoes", "scarf"}
    assert {fact["product_id"] for fact in bags["on_cards"]} == {
        card["product_id"] for card in bags["near"]
    }
    books = visitor.get("/search", params={"category": "books-and-stationery"}).json()
    assert len(books["near"]) == selectors.NEAR_SHOWN
    # Nothing among books is near a shoe, and the page does not say so.
    assert (bags["near_is_elsewhere"], books["near_is_elsewhere"]) == (False, True)


def test_categories_with_goods_come_first(shelf: DbSession, db: DbSession) -> None:
    visitor = ApiClient()
    first = visitor.get("/catalog/categories", params={"goods_first": True}).json()
    slugs = [one["slug"] for one in first]
    with_goods = {"electronics", "fashion", "home"}
    assert set(slugs[:3]) == with_goods
    # Each group in its own order, and everything is there.
    own = [one["slug"] for one in visitor.get("/catalog/categories").json()]
    assert slugs == [s for s in own if s in with_goods] + [s for s in own if s not in with_goods]
    fashion = next(one for one in first if one["slug"] == "fashion")
    assert {one["slug"] for one in fashion["children"][:2]} == {"clothing", "shoes"}
    detail = visitor.get("/catalog/categories/fashion").json()
    assert {one["slug"] for one in detail["children"][:2]} == {"clothing", "shoes"}


def test_with_few_goods_no_row_repeats_another(shelf: DbSession) -> None:
    rows = selectors.shelves(shelf, "en", once=True)
    shown = [card["slug"] for name in ("popular", "newest", "best_prices") for card in rows[name]]
    assert len(shown) == len(set(shown)) == 10
    assert [len(rows[name]) for name in ("popular", "newest", "best_prices")] == [4, 3, 3]


# -- the list belongs to staff ---------------------------------------------------------------


def _words(client: ApiClient, q: str, **asked: Any) -> list[dict[str, Any]]:
    response = client.get("/admin/search/words", params={"q": q, **asked})
    assert response.status_code == 200, response.text
    return list(response.json()["words"])


def test_staff_add_correct_and_switch_off(shelf: DbSession, db: DbSession) -> None:
    tuner = staff_client(db, "0911000300", StaffRole.CATALOGUE)
    whole = tuner.get("/admin/search/words").json()
    assert whole["goods"] >= 500
    assert whole["total"] > whole["goods"]

    # A new word: before it nobody is found, and right after it everybody.
    assert _slugs(shelf, "ገበርቻ") == []
    added = tuner.post(
        "/admin/search/words",
        json={"english": ["gebercha seat"], "amharic": ["ገበርቻ"], "category": "furniture",
              "broader": ["chair"]},
    )  # fmt: skip
    assert added.status_code == 201, added.text
    assert (added.json()["code"], added.json()["by_staff"]) == ("gebercha-seat", True)
    corrected = tuner.put(
        "/admin/search/words/office-chair",
        json={"english": ["office chair"], "amharic": ["የቢሮ ወንበር", "ገበርቻ ወንበር"], "latin": [],
              "category": "furniture", "broader": ["chair"]},
    )  # fmt: skip
    assert corrected.status_code == 200, corrected.text
    assert corrected.json()["from_markx"]
    db.commit()
    assert _slugs(shelf, "ገበርቻ ወንበር") == ["chair-en"]
    # What staff wrote wins: words that were not kept mean nothing any more.
    (kept,) = [one for one in _words(tuner, "office chair") if one["code"] == "office-chair"]
    assert kept["latin"] == []

    # A word that staff gave to one meaning is given to no second one.
    twice = tuner.put("/admin/search/words/sofa", json={"english": ["sofa"], "amharic": ["ገበርቻ"]})
    assert error_code(twice) == "word_exists"

    # Switched off, the word is found only where it stands.
    off = tuner.post("/admin/search/words/fridge/switch", json={"is_active": False})
    assert off.status_code == 200, off.text
    db.commit()
    assert _slugs(shelf, "fridge") == []
    assert [one["code"] for one in _words(tuner, "", only="off")] == ["fridge"]
    assert {one["code"] for one in _words(tuner, "", only="staff")} == {
        "fridge", "office-chair", "gebercha-seat",
    }  # fmt: skip
    # Taken back, MarkX's own holds again.
    assert tuner.delete("/admin/search/words/fridge").status_code == 200
    db.commit()
    assert _slugs(shelf, "fridge") == ["fridge-am"]
    actions = db.scalars(select(AuditLog.action).where(AuditLog.action.like("search.%"))).all()
    assert sorted(actions) == [
        "search.save_words", "search.save_words", "search.switch_words", "search.take_words_back",
    ]  # fmt: skip


def test_a_change_of_the_list_reads_its_goods_anew(shelf: DbSession, db: DbSession) -> None:
    """What a product is goes by the list: the worker reads those with the word again."""
    run_once(datetime.now(UTC), jobs=())
    tuner = staff_client(db, "0911000300", StaffRole.CATALOGUE)
    tuner.post("/admin/search/words/speaker/switch", json={"is_active": False})
    run_once(datetime.now(UTC), jobs=())
    db.rollback()
    named = select(ProductTranslation.name, SearchDocument.kinds).join(
        SearchDocument, SearchDocument.product_id == ProductTranslation.product_id
    )
    kinds = dict(db.execute(named).all())
    assert "speaker" not in (kinds["Bluetooth speaker"] or [])
    assert "phone-case" in kinds["Phone case, silicone"]


def test_two_who_change_the_list_do_it_one_after_the_other(shelf: DbSession, db: DbSession) -> None:
    """Whoever is second waits until the first is done, so the newest time in the table is that
    of the last change, and nobody keeps an older list for the newest."""
    with session_scope() as first:
        lock_the_list(first)
        db.execute(text("set local lock_timeout = '200ms'"))
        with pytest.raises(OperationalError):
            lock_the_list(db)
    db.rollback()
    lock_the_list(db)
    db.rollback()


def test_what_does_not_fit_is_refused(shelf: DbSession, db: DbSession) -> None:
    tuner = staff_client(db, "0911000300", StaffRole.CATALOGUE)
    path = "/admin/search/words"
    for body, code in [
        ({"english": ["ወንበር"]}, "word_other_letters"),
        ({"amharic": ["chair"]}, "word_other_letters"),
        ({"amharic": ["ገበርቻ"]}, "word_needs_latin"),
        ({"english": []}, "words_empty"),
        ({"english": ["charger"]}, "word_exists"),
        # It stands in the list already, among the words for a phone.
        ({"english": ["mobile"], "amharic": ["ተንቀሳቃሽ"]}, "word_exists"),
        ({"english": ["chargers"]}, "word_exists"),
        ({"english": ["one two three four five six"]}, "word_too_long"),
        ({"english": ["blorb"], "broader": ["nothing"]}, "word_not_found"),
        ({"english": ["blorb"], "category": "nothing"}, "category_not_found"),
    ]:
        assert error_code(tuner.post(path, json=body)) == code, body
    assert error_code(tuner.put(f"{path}/nothing", json={"english": ["x y"]})) == "word_not_found"
    assert error_code(tuner.delete(f"{path}/charger")) == "word_not_found"
    operations = staff_client(db, "0911000301", StaffRole.OPERATIONS)
    assert operations.get(path).status_code == 403
    assert operations.post(path, json={"english": ["blorb"]}).status_code == 403
    assert ApiClient().get(path).status_code == 401
    db.rollback()
    assert db.scalars(select(SearchWords.code)).all() == []


def test_the_words_are_a_chapter_of_the_amharic(shelf: DbSession, db: DbSession) -> None:
    before = [one for one in texts.every_text(db) if one.part == texts.WORDS_PART]
    assert len(before) > 500
    assert {one.part for one in texts.chapters(texts.every_text(db))} >= {1, texts.WORDS_PART}
    chair = next(one for one in before if one.word == "chair")
    assert "ወንበር" in chair.am
    tuner = staff_client(db, "0911000300", StaffRole.CATALOGUE)
    tuner.put("/admin/search/words/chair", json={"english": ["chair"], "amharic": ["ወንበር", "መቀመጫ"]})
    db.rollback()
    after = {one.word: one for one in texts.every_text(db) if one.part == texts.WORDS_PART}
    # What staff wrote is read in place of MarkX's own, and is corrected on the page "Search".
    assert (after["chair"].am, after["chair"].in_database) == ("ወንበር; መቀመጫ", "word:chair")
    assert len(after) == len(before)


def test_goods_that_cannot_be_ordered_are_no_way_on(shelf: DbSession, db: DbSession) -> None:
    db.execute(Inventory.__table__.update().values(on_hand=0))
    service.rebuild_all(db)
    db.commit()
    assert _found(shelf, "tv")["near"] == []
