"""Small things the last report left (D-150).

* Whoever only left a number and was called about "not yet" is to be called again when
  MarkX has the product, once.
* The proposals of shops: the one that waits longest first, and none left out.
* A shop's name with one or two Latin letters gives no address.
* The search's suggestions say which language a name is in, where it is not the page's.
* The closing words of the launch script say what Telegram answers about the alarms.
* The Amharic texts write MarkX's name in one way.

Every test here fails on the code before D-150, but for the one that says who is not called
again.
"""

from __future__ import annotations

import re
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from sqlalchemy import select, text, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session as DbSession

import markx
from markx.accounts.permissions import StaffRole
from markx.audit.models import AuditLog
from markx.catalog.models import Product, ProductRequest
from markx.core.brand import BRAND
from markx.core.config import get_config
from markx.core.ethiopic import other_language
from markx.ops import notify
from markx.ops.waiting import what_waits
from markx.orders.models import OrderItem
from markx.worker.runner import run_once
from tests.api.test_d106_release1_features import _order
from tests.api.test_d140_who_asks_for_a_product_gets_an_answer import (
    LEFT,
    _answer,
    _ask,
    _groups,
    _list,
    _slug,
)
from tests.api.test_d147_one_sitting import amharic
from tests.bazaar import Bazaar
from tests.conftest import ApiClient, error_code
from tests.factories import create_listing, make_listing, propose_product
from tests.standins.telegram import TelegramStandIn


@pytest.fixture
def bazaar(db: DbSession) -> Bazaar:
    return Bazaar(db)


# == called about "not yet", called again when MarkX has it =====================================


def _to_call(db: DbSession, bazaar: Bazaar) -> int:
    staff = uuid.uuid4()
    found = what_waits(db, datetime.now(UTC), user_id=staff, role=StaffRole.SUPER_ADMIN.value)
    return next((one.count for one in found if one.key == "to_call"), 0)


def test_whoever_was_called_about_not_yet_is_to_be_called_again_once(
    bazaar: Bazaar, db: DbSession
) -> None:
    asked = _ask(ApiClient(), "Loom", phone=LEFT)
    path = f"/admin/product-requests/{asked}/called"
    assert _answer(bazaar.staff, asked, answer="not_yet").status_code == 200
    assert bazaar.staff.post(path).status_code == 200
    assert (_groups(bazaar.staff, "to_call"), _to_call(db, bazaar)) == ([], 0)
    first = db.scalars(select(ProductRequest)).one()
    then, who = first.called_at, first.called_by_user_id
    db.rollback()

    assert _answer(bazaar.staff, asked, answer="added", product=_slug(db)).status_code == 200
    (waits,) = _groups(bazaar.staff, "to_call")
    (one,) = waits["requests"]
    assert (one["id"], one["answer"], one["to_call"], one["called_at"]) == (
        asked, "added", True, None)  # fmt: skip
    assert datetime.fromisoformat(one["called_before_at"]) == then
    assert (_list(bazaar.staff, "open")["to_call"], _to_call(db, bazaar)) == (1, 1)
    # The first call is not forgotten: when, and by whom.
    db.rollback()
    row = db.scalars(select(ProductRequest)).one()
    assert (row.not_yet_called_at, row.not_yet_called_by_user_id) == (then, who)
    db.rollback()

    # Once: after this call they are not called any more, whatever anybody presses.
    assert bazaar.staff.post(path).status_code == 200
    assert bazaar.staff.post(path).status_code == 200
    assert _answer(bazaar.staff, asked, answer="added", product=_slug(db)).status_code == 409
    assert (_groups(bazaar.staff, "to_call"), _to_call(db, bazaar)) == ([], 0)
    calls = select(AuditLog.target_id).where(AuditLog.action == "product_request.called")
    assert db.scalars(calls).all() == [asked, asked]


def test_nobody_is_called_again_who_was_told_or_who_heard_that_markx_has_it(
    bazaar: Bazaar, db: DbSession
) -> None:
    # Signed in, with a number: told in MarkX. Called with no answer before: the call was it.
    buyer, _ = bazaar.buyer()
    told = _ask(buyer, "Loom", phone=LEFT)
    assert _answer(bazaar.staff, told, answer="not_yet").status_code == 200
    assert bazaar.staff.post(f"/admin/product-requests/{told}/called").status_code == 200
    called = _ask(ApiClient(), "Kettle", phone=LEFT)
    assert bazaar.staff.post(f"/admin/product-requests/{called}/called").status_code == 200
    assert _answer(bazaar.staff, told, answer="added", product=_slug(db)).status_code == 200
    assert _answer(bazaar.staff, called, answer="added", product=_slug(db)).status_code == 409
    assert _groups(bazaar.staff, "to_call") == []


def test_a_call_made_from_an_old_page_does_not_use_up_the_second_one(
    bazaar: Bazaar, db: DbSession
) -> None:
    asked = _ask(ApiClient(), "Loom", phone=LEFT)
    path = f"/admin/product-requests/{asked}/called"
    assert _answer(bazaar.staff, asked, answer="not_yet").status_code == 200
    # This page says "Not yet"; meanwhile somebody else answers.
    assert _answer(bazaar.staff, asked, answer="added", product=_slug(db)).status_code == 200
    old = bazaar.staff.post(path, json={"answer": "not_yet"})
    assert (old.status_code, error_code(old)) == (409, "request_answer_changed")
    assert len(_groups(bazaar.staff, "to_call")) == 1
    assert bazaar.staff.post(path, json={"answer": "added"}).status_code == 200
    assert _groups(bazaar.staff, "to_call") == []


def test_the_earlier_call_has_its_time_and_its_caller_or_neither(
    bazaar: Bazaar, db: DbSession
) -> None:
    _ask(ApiClient(), "Loom", phone=LEFT)
    with pytest.raises(IntegrityError, match="not_yet_called_by_and_when"):
        db.execute(text("update product_requests set not_yet_called_at = now()"))


# == the proposals of shops ======================================================================


def _propose(bazaar: Bazaar, db: DbSession, count: int) -> list[str]:
    """So many proposals, a day apart: the first waits longest."""
    made = []
    for n in range(count):
        sent = propose_product(bazaar.a, bazaar.a_id, {
            "category_id": str(bazaar.catalog["electronics"]), "name_en": f"Fan {n}",
            "name_am": f"ማራገቢያ {n}"}, photos=1)  # fmt: skip
        assert sent.status_code == 201, sent.text
        made.append(sent.json()["id"])
    start = datetime.now(UTC) - timedelta(days=30)
    for n, one in enumerate(made):
        db.get_one(Product, uuid.UUID(one)).created_at = start + timedelta(days=n)
    db.commit()
    return made


def test_the_proposal_that_waits_longest_is_first_and_every_one_is_on_some_page(
    bazaar: Bazaar, db: DbSession
) -> None:
    made = _propose(bazaar, db, 5)
    query = {"status": "pending_review", "oldest_first": True, "limit": 2}
    seen: list[str] = []
    after: str | None = None
    for _ in range(4):
        params = {**query, "after": after} if after else query
        page = [
            one["id"] for one in bazaar.staff.get("/admin/catalog/products", params=params).json()
        ]
        if not page:
            break
        seen += page
        after = page[-1]
    assert seen == made
    # Decided meanwhile: the next page still begins where that one ended.
    assert (
        bazaar.staff.post(f"/admin/catalog/products/{made[1]}/archive", json={}).status_code == 200
    )
    rest = bazaar.staff.get("/admin/catalog/products", params={**query, "after": made[1]}).json()
    assert [one["id"] for one in rest] == made[2:4]
    # Without a word the newest is first, as every other list of products has it.
    newest = bazaar.staff.get("/admin/catalog/products", params={"status": "pending_review"}).json()
    assert [one["id"] for one in newest] == [made[4], made[3], made[2], made[0]]


def test_what_a_proposal_may_repeat_is_the_shared_catalogue_without_the_shops_own_listings(
    bazaar: Bazaar, db: DbSession
) -> None:
    listing = create_listing(bazaar.a, bazaar.a_id, amharic(bazaar.catalog["electronics"])).json()
    params = {"status": "approved", "limit": 200}
    every = {one["id"] for one in bazaar.staff.get("/admin/catalog/products", params=params).json()}
    shared = bazaar.staff.get("/admin/catalog/products", params={**params, "shared_only": True})
    assert listing["product_id"] in every
    assert {one["id"] for one in shared.json()} == every - {listing["product_id"]}


# == a short address ================================================================================


def test_one_or_two_latin_letters_are_no_address(bazaar: Bazaar) -> None:
    category = bazaar.catalog["electronics"]
    for name in ("ሸሚዝ XL", "ቴሌቪዥን LG 43", "ጫማ M", "XL"):
        made = create_listing(bazaar.a, bazaar.a_id, amharic(category, title_am=name))
        assert made.status_code == 201, made.text
        assert re.fullmatch(r"p-[a-z0-9]{7}", made.json()["slug"]), name
    three = create_listing(bazaar.a, bazaar.a_id, amharic(category, title_am="ቻርጀር USB 2"))
    assert three.json()["slug"] == "usb-2"


# == the language of a name ============================================================================


def test_a_suggestion_says_its_language_where_it_is_not_the_pages(bazaar: Bazaar) -> None:
    name = "ነጭ ጀበና"
    category = bazaar.catalog["electronics"]
    make_listing(bazaar.a, bazaar.a_id, category, title_am=name, title_en=None)
    run_once(datetime.now(UTC), jobs=())
    said = {}
    for lang in ("en", "am"):
        got = ApiClient().get("/search/suggest", params={"q": "ጀበና", "lang": lang}).json()
        said[lang] = [(one["name"], one["lang"]) for one in got]
    assert said == {"en": [(name, "am")], "am": [(name, None)]}
    # As the site itself decides it (`langOf`, words-lang.test.ts): no letters, no language.
    assert [other_language(*one) for one in (("12 34", "am"), ("Tecno 20", "am"), ("ቴክኖ LG", "en"))] == [
        None, "en", "am"]  # fmt: skip


def test_an_order_placed_again_says_the_language_of_each_name(
    bazaar: Bazaar, db: DbSession
) -> None:
    buyer, address_id = bazaar.buyer()
    order = _order(bazaar, buyer, address_id, (bazaar.a128["id"], 1), (bazaar.b128["id"], 1))
    # As a shop's product that was given in Amharic only.
    db.execute(update(OrderItem).values(title_en="ነጭ ጀበና", title_am="ነጭ ጀበና"))
    db.commit()
    gone = bazaar.b.delete(f"/seller/{bazaar.b_id}/offers/{bazaar.b128['id']}")
    assert gone.status_code == 200, gone.text
    for lang, said in (("en", "am"), ("am", None)):
        again = buyer.post(f"/me/orders/{order['id']}/reorder", params={"lang": lang}).json()
        assert [one["title_lang"] for one in again["added"] + again["missing"]] == [said, said]


# == whether the alarms arrive =========================================================================

CHAT = "-1009876543210"


def test_whether_alarms_arrive_is_asked_of_telegram_and_no_chat_is_named(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    telegram = TelegramStandIn(get_config().telegram_bot_token or "")
    monkeypatch.setenv("MARKX_TELEGRAM_API_URL", telegram.start())
    try:
        assert notify.main(["check"]) == 1
        assert telegram.calls == []  # nothing is set, nobody is asked
        monkeypatch.setattr(get_config(), "alert_telegram_chat_id", CHAT)
        assert notify.main(["check"]) == 1
        telegram.chats.add(CHAT)
        assert notify.main(["check"]) == 0
        # A channel takes no "typing": Telegram says whether the bot may post there.
        telegram.chats.clear()
        for may_post, code in ((False, 1), (True, 0)):
            telegram.channels[CHAT] = may_post
            assert notify.main(["check"]) == code
        # Nobody got a message: none of these is one.
        assert {method for method, _ in telegram.calls} == {
            "getChat", "getChatMember", "sendChatAction"}  # fmt: skip
    finally:
        telegram.stop()
    assert notify.main(["check"]) == 1  # nobody answers
    said = capsys.readouterr().out
    assert said.split() == [
        f"alerts={one}" for one in ("off", "refused", "on", "refused", "on", "unknown")
    ]
    assert CHAT not in said


# == one name =============================================================================================


def test_the_amharic_texts_write_the_name_in_one_way() -> None:
    words = re.compile(r'"(?:[^"\\\n]|\\.)*"')
    wrong = [
        f"{path.name}: {one}"
        for path in Path(markx.__file__).parent.rglob("*.py")
        for one in words.findall(path.read_text(encoding="utf-8"))
        if f"{BRAND}" in one and re.search("[ሀ-፿]", one)
    ]
    assert wrong == []
