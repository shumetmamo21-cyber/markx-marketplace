"""D-157: somebody whose mother tongue is Amharic reads every Amharic text of MarkX: by a link
that opens nothing else, or in the staff area; the founder decides about each correction."""

from __future__ import annotations

import dataclasses
import json
import re
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from sqlalchemy import select, update
from sqlalchemy.orm import Session as DbSession

from markx.accounts.models import StaffRole
from markx.amharic import service, taken, texts
from markx.amharic.models import AmharicReaderLink, AmharicReading
from markx.audit.models import AuditLog
from markx.core.brand import BRAND
from markx.main import app
from tests.conftest import ApiClient, error_code
from tests.factories import staff_client


@pytest.fixture
def founder(db: DbSession) -> ApiClient:
    return staff_client(db, "0911000157")


def _link(founder: ApiClient, name: str = "Reader (DEMO)", language: str = "am") -> tuple[str, str]:
    made = founder.post("/admin/amharic/links", json={"name": name, "language": language})
    assert made.status_code == 201, made.text
    address = made.json()["link"]
    match = re.fullmatch(rf"http://testserver/{language}/reading#([0-9a-f]{{64}})", address)
    assert match, address
    return made.json()["made"]["id"], match.group(1)


def _reader(founder: ApiClient, name: str = "Reader (DEMO)") -> ApiClient:
    reader = ApiClient()
    assert reader.post("/reading/open", json={"token": _link(founder, name)[1]}).status_code == 200
    return reader


def _with(reader: ApiClient, wanted: str, base: str = "/reading") -> dict[str, Any]:
    """A text of the list, by its English."""
    assert reader.get(base).status_code == 200, reader.get(base).text
    for chapter in reader.get(base).json()["chapters"]:
        for one in reader.get(f"{base}/chapters/{chapter['number']}").json()["items"]:
            if one["en"] == wanted:
                return dict(one)
    raise AssertionError(f"nobody reads: {wanted}")


CART_ITEMS = "{count} items"


def _better(am: str) -> str:
    return f"{am} ደህና"


# -- what is read --------------------------------------------------------------------------


def test_the_chapters_go_in_the_order_in_which_people_meet_the_texts(founder: ApiClient) -> None:
    read = founder.get("/admin/amharic").json()
    chapters = read["chapters"]
    assert [one["number"] for one in chapters] == list(range(1, len(chapters) + 1))
    assert [one["part"] for one in chapters] == sorted(one["part"] for one in chapters)
    assert {one["part"] for one in chapters} == {1, 2, 3, 4, 5, 6}
    assert all(11 <= one["minutes"] <= 19 for one in chapters), chapters
    assert read["texts"] == sum(one["texts"] for one in chapters) > 3000
    assert read["read"] == 0


def test_a_text_is_there_from_everywhere_with_its_english_and_its_place(
    founder: ApiClient,
) -> None:
    every: dict[str, dict[str, Any]] = {}
    for chapter in founder.get("/admin/amharic").json()["chapters"]:
        for one in founder.get(f"/admin/amharic/chapters/{chapter['number']}").json()["items"]:
            assert one["where_am"]
            assert one["where_en"]
            assert one["hash"] not in every
            every[one["hash"]] = {**one, "part": chapter["part"]}
    by_english = {one["en"]: one for one in every.values()}
    for english, part, where in (
        ("Your cart", 1, "Your cart"),
        (f"{BRAND}: new order {{code}}. Accept or decline it in your Seller centre before the "
         "deadline.", 2, "a message in Telegram or by SMS"),
        ("Confirm your email address", 1, "an email"),
        (f"{BRAND} code: {{code}}. It expires in 5 minutes. Never share it.", 2, "an SMS"),
        ("Please share your own number with the button below.", 2, f"{BRAND}'s bot in Telegram"),
        ("Orders waiting for you:", 2, f"{BRAND}'s bot in Telegram"),
        ("Audit trail", 5, f"{BRAND} staff"),
        ("Meskerem (a month)", 1, "dates and times"),
    ):  # fmt: skip
        found = by_english[english]
        assert (found["part"], where in found["where_en"]) == (part, True), found


def test_the_names_of_the_categories_are_read_as_they_stand_in_the_database(
    founder: ApiClient,
) -> None:
    made = founder.post(
        "/admin/catalog/categories",
        json={"slug": "lamps-157", "name_en": "Lamps (DEMO)", "name_am": "መብራቶች"},
    )
    assert made.status_code == 201, made.text
    found = _with(founder, "Lamps (DEMO)", "/admin/amharic")
    assert (found["am"], found["where_en"]) == ("መብራቶች", "the names of the categories")
    path = f"/admin/amharic/texts/{found['hash']}"
    assert founder.put(path, json={"verdict": "right"}).status_code == 200
    # Staff give it another name: that text is new, and nobody has read it.
    changed = founder.patch(
        f"/admin/catalog/categories/{made.json()['id']}", json={"name_am": "ፋኖሶች"}
    )
    assert changed.status_code == 200
    found = _with(founder, "Lamps (DEMO)", "/admin/amharic")
    assert (found["am"], found["verdict"]) == ("ፋኖሶች", None)


def test_the_other_names_that_staff_give_are_read_too(founder: ApiClient) -> None:
    zone = founder.post(
        "/admin/delivery/zones",
        json={"code": "far_157", "name_en": "Far (DEMO)", "name_am": "ሩቅ", "position": 1},
    )
    assert zone.status_code == 201, zone.text
    area = founder.post(
        f"/admin/delivery/zones/{zone.json()['id']}/areas",
        json={"name_en": "Hill (DEMO)", "name_am": "ኮረብታ", "position": 1},
    )
    assert area.status_code == 201, area.text
    attribute = founder.post(
        "/admin/catalog/attributes",
        json={"code": "shade_157", "data_type": "option", "name_en": "Shade (DEMO)",
              "name_am": "ጥላ",
              "options": [{"code": "dark", "label_en": "Dark (DEMO)", "label_am": "ጥቁር"}]},
    )  # fmt: skip
    assert attribute.status_code == 201, attribute.text
    zones = "the names of the delivery zones and areas"
    details = "the names of a product's details, such as its colour"
    for english, amharic, where in (
        ("Far (DEMO)", "ሩቅ", zones), ("Hill (DEMO)", "ኮረብታ", zones),
        ("Shade (DEMO)", "ጥላ", details), ("Dark (DEMO)", "ጥቁር", details),
    ):  # fmt: skip
        found = _with(founder, english, "/admin/amharic")
        assert (found["am"], found["where_en"]) == (amharic, where)
        assert found["where_am"]


def test_the_texts_of_the_rules_are_not_part_of_it(founder: ApiClient, db: DbSession) -> None:
    from markx.rules import service as rules

    everything = "\n".join(one.am for one in texts.every_text(db))
    for kind in ("buyers", "shops", "privacy", "returns"):
        lines = [line for line in rules.draft(db, kind).body_am.split("\n") if len(line) > 60]
        assert lines
        assert not any(line in everything for line in lines)


# -- a reader's word -----------------------------------------------------------------------


def test_right_and_a_better_text_are_kept_and_counted(founder: ApiClient) -> None:
    reader = _reader(founder)
    first, second = reader.get("/reading/chapters/1").json()["items"][:2]
    said = reader.put(f"/reading/texts/{first['hash']}", json={"verdict": "right"})
    assert said.status_code == 200
    assert said.json() == {"verdict": "right", "better": None}
    better = _better(second["am"])
    kept = reader.put(
        f"/reading/texts/{second['hash']}", json={"verdict": "better", "better": f"  {better}\n"}
    )
    assert kept.json() == {"verdict": "better", "better": better}
    # On another day, on the same phone: the same place.
    overview = reader.get("/reading").json()
    assert overview["read"] == 2
    assert overview["chapters"][0]["read"] == 2
    again = reader.get("/reading/chapters/1").json()["items"]
    assert [one["verdict"] for one in again[:3]] == ["right", "better", None]
    assert again[1]["better"] == better
    # And in the staff area.
    assert founder.get("/admin/amharic").json()["read"] == 2


def test_what_is_sent_twice_counts_once_and_a_newer_word_replaces(
    founder: ApiClient, db: DbSession
) -> None:
    reader = _reader(founder)
    one = _with(reader, CART_ITEMS)
    path = f"/reading/texts/{one['hash']}"
    body = {"verdict": "better", "better": _better(one["am"])}
    assert reader.put(path, json=body).status_code == 200
    assert reader.put(path, json=body).status_code == 200
    assert len(db.scalars(select(AmharicReading)).all()) == 1
    assert founder.get("/admin/amharic/corrections").json()["waiting"] == 1
    assert reader.put(path, json={"verdict": "right"}).status_code == 200
    assert founder.get("/admin/amharic/corrections").json()["waiting"] == 0
    assert reader.get("/reading").json()["read"] == 1
    # Nothing is deleted.
    db.expire_all()
    assert len(db.scalars(select(AmharicReading)).all()) == 2


@pytest.mark.parametrize(
    ("better", "code"),
    [
        ("ዕቃዎች", "reading_brackets"),
        ("{ቁጥር} ዕቃዎች", "reading_brackets"),
        ("{count} {name} ዕቃዎች", "reading_brackets"),
        ("{count ዕቃዎች {count}", "reading_brackets"),
        ("{count} items", "reading_not_amharic"),
        ("   ", "reading_not_amharic"),
        (None, "reading_not_amharic"),
        ("same", "reading_same"),
    ],
)
def test_a_text_that_cannot_take_the_place_is_refused_at_once(
    founder: ApiClient, db: DbSession, better: str | None, code: str
) -> None:
    reader = _reader(founder)
    one = _with(reader, CART_ITEMS)
    assert "{count}" in one["am"]
    refused = reader.put(
        f"/reading/texts/{one['hash']}",
        json={"verdict": "better", "better": one["am"] if better == "same" else better},
    )
    assert (refused.status_code, error_code(refused)) == (422, code)
    assert db.scalars(select(AmharicReading)).all() == []


def test_brackets_may_stand_elsewhere_in_the_better_text(founder: ApiClient) -> None:
    reader = _reader(founder)
    one = _with(reader, CART_ITEMS)
    kept = reader.put(
        f"/reading/texts/{one['hash']}", json={"verdict": "better", "better": "ዕቃዎች፦ {count}"}
    )
    assert kept.status_code == 200


def test_a_sign_that_nobody_sees_does_not_stay_in_a_better_text(founder: ApiClient) -> None:
    reader = _reader(founder)
    one = _with(reader, CART_ITEMS)
    kept = reader.put(
        f"/reading/texts/{one['hash']}",
        json={"verdict": "better", "better": "{count}\tዕቃ\u200fዎች\x07"},
    )
    assert kept.json()["better"] == "{count} ዕቃ ዎች"


def test_only_a_text_that_was_changed_counts_as_unread_again(
    founder: ApiClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    reader = _reader(founder)
    first, second, third = reader.get("/reading/chapters/1").json()["items"][:3]
    for one in (first, second):
        assert (
            reader.put(f"/reading/texts/{one['hash']}", json={"verdict": "right"}).status_code
            == 200
        )
    program = texts._of_the_program()
    changed = texts.AmharicText(
        hash=texts.text_hash("አዲስ ጽሑፍ", first["en"]), part=1, am="አዲስ ጽሑፍ", en=first["en"],
        where_am="እዚህ", where_en="here",
    )  # fmt: skip
    # A later version: one text is another, and a new one stands before all of them.
    newer = (
        texts.AmharicText(texts.text_hash("ሰላም", "Hello"), 1, "ሰላም", "Hello", "እዚህ", "here"),
        *(changed if one.hash == first["hash"] else one for one in program),
    )
    monkeypatch.setattr(texts, "_of_the_program", lambda: newer)
    now = reader.get("/reading/chapters/1").json()["items"][:4]
    assert [one["verdict"] for one in now] == [None, None, "right", None]
    assert now[2]["hash"] == second["hash"]
    # A page of the older version says so, and keeps nothing.
    late = reader.put(f"/reading/texts/{first['hash']}", json={"verdict": "right"})
    assert (late.status_code, error_code(late)) == (409, "reading_text_changed")
    assert third["verdict"] is None


# -- the link ------------------------------------------------------------------------------


def _routes() -> Iterator[tuple[str, str]]:
    for path, methods in app.openapi()["paths"].items():
        for method in methods:
            yield method, path


def test_a_link_opens_these_pages_and_nothing_else(founder: ApiClient) -> None:
    """Asked of every route there is: with the link as without it, but for `/reading`."""
    reader, nobody = _reader(founder), ApiClient()
    # Bound to this one address, and so for all of it (D-197): what no other route does with it stands below.
    assert {cookie.path for cookie in reader.http.cookies.jar} == {"/"}
    token = next(iter(reader.http.cookies.jar)).value
    # Even when the cookie is sent where a browser never sends it.
    for name in ("markx_reading", "markx_session"):
        nobody_with = ApiClient()
        nobody_with.http.cookies.set(name, token or "")
        for path in ("/me", "/admin/amharic", "/admin/amharic/corrections", "/admin/amharic/links",
                     "/admin/today", "/admin/staff", "/me/orders"):  # fmt: skip
            assert nobody_with.get(path).status_code == nobody.get(path).status_code == 401, path
    bearer = nobody.get("/admin/amharic", headers={"authorization": f"Bearer {token}"})
    assert bearer.status_code == 401
    mine = {path for _, path in _routes() if path.startswith("/api/v1/reading")}
    assert mine == {
        "/api/v1/reading", "/api/v1/reading/open", "/api/v1/reading/chapters/{number}",
        "/api/v1/reading/texts/{text_hash}",
    }  # fmt: skip


def test_without_a_link_nothing_is_read(client: ApiClient, founder: ApiClient) -> None:
    some = founder.get("/admin/amharic/chapters/1").json()["items"][0]["hash"]
    for answer in (
        client.get("/reading"), client.get("/reading/chapters/1"),
        client.put(f"/reading/texts/{some}", json={"verdict": "right"}),
        client.post("/reading/open", json={"token": "0" * 64}),
        # A staff session is no link either: staff read in the staff area.
        founder.get("/reading"),
    ):  # fmt: skip
        assert (answer.status_code, error_code(answer)) == (401, "reading_link_ended")


def test_a_link_works_until_it_is_ended(founder: ApiClient, db: DbSession) -> None:
    link_id, token = _link(founder)
    reader = ApiClient()
    listed = founder.get("/admin/amharic/links").json()[0]
    assert (listed["works"], listed["last_opened_at"]) == (True, None)
    assert "link" not in listed
    assert reader.post("/reading/open", json={"token": token}).status_code == 200
    # On a second phone as well.
    assert ApiClient().post("/reading/open", json={"token": token}).status_code == 200
    assert founder.get("/admin/amharic/links").json()[0]["last_opened_at"] is not None
    one = reader.get("/reading/chapters/1").json()["items"][0]
    reader.put(f"/reading/texts/{one['hash']}", json={"verdict": "right"})
    assert founder.delete(f"/admin/amharic/links/{link_id}").status_code == 200
    assert founder.delete(f"/admin/amharic/links/{link_id}").status_code == 200
    for answer in (
        reader.get("/reading"),
        reader.put(f"/reading/texts/{one['hash']}", json={"verdict": "right"}),
        reader.post("/reading/open", json={"token": token}),
    ):
        assert (answer.status_code, error_code(answer)) == (401, "reading_link_ended")
    # What was read stays read.
    assert founder.get("/admin/amharic").json()["read"] == 1
    assert founder.get("/admin/amharic/links").json()[0]["works"] is False
    actions = db.scalars(select(AuditLog.action).where(AuditLog.action.like("amharic.%"))).all()
    assert sorted(actions) == ["amharic.link_ended", "amharic.link_made"]
    assert token not in json.dumps([row.after for row in db.scalars(select(AuditLog))])


def test_a_link_ends_by_itself_after_60_days(founder: ApiClient, db: DbSession) -> None:
    reader = _reader(founder)
    row = db.scalars(select(AmharicReaderLink)).one()
    assert row.expires_at - row.created_at == timedelta(days=60)
    assert reader.get("/reading").json()["expires_at"][:10] == row.expires_at.date().isoformat()
    long_ago = datetime.now(UTC) - timedelta(days=61)
    db.execute(
        update(AmharicReaderLink).values(
            created_at=long_ago, expires_at=long_ago + timedelta(days=60)
        )
    )
    db.commit()
    assert error_code(reader.get("/reading")) == "reading_link_ended"


@pytest.mark.parametrize("role", [r for r in StaffRole if r is not StaffRole.SUPER_ADMIN])
def test_other_staff_read_and_decide_nothing(
    founder: ApiClient, db: DbSession, role: StaffRole
) -> None:
    other = staff_client(db, "0911000158", role)
    one = other.get("/admin/amharic/chapters/1").json()["items"][0]
    said = {"verdict": "better", "better": _better(one["am"])}
    assert other.put(f"/admin/amharic/texts/{one['hash']}", json=said).status_code == 200
    waiting = founder.get("/admin/amharic/corrections").json()["items"][0]
    assert waiting["who"] == "Staff Person"
    for refused in (
        other.get("/admin/amharic/links"),
        other.post("/admin/amharic/links", json={"name": "X"}),
        other.get("/admin/amharic/corrections"),
        other.post(f"/admin/amharic/corrections/{waiting['id']}", json={"decision": "taken"}),
    ):
        assert (refused.status_code, error_code(refused)) == (403, "permission_denied")


# -- the founder decides -------------------------------------------------------------------


def _printed(capsys: pytest.CaptureFixture[str]) -> list[dict[str, str]]:
    capsys.readouterr()
    assert taken.main() == 0
    return list(json.loads(capsys.readouterr().out)["taken"])


def test_take_it_or_leave_it_and_the_list_for_the_architect(
    founder: ApiClient, db: DbSession, capsys: pytest.CaptureFixture[str]
) -> None:
    reader = _reader(founder, "Abebech (DEMO)")
    one, two = _with(reader, CART_ITEMS), _with(reader, "Your cart")
    for text_ in (one, two):
        reader.put(
            f"/reading/texts/{text_['hash']}",
            json={"verdict": "better", "better": _better(text_["am"])},
        )
    waiting = founder.get("/admin/amharic/corrections").json()
    assert waiting["waiting"] == 2
    cards = {card["en"]: card for card in waiting["items"]}
    card = cards[CART_ITEMS]
    assert (card["am"], card["better"], card["who"]) == (
        one["am"], _better(one["am"]), "Abebech (DEMO)",
    )  # fmt: skip
    assert _printed(capsys) == []
    path = "/admin/amharic/corrections"
    assert founder.post(f"{path}/{card['id']}", json={"decision": "taken"}).status_code == 200
    left = cards["Your cart"]["id"]
    assert founder.post(f"{path}/{left}", json={"decision": "left"}).status_code == 200
    # The texts themselves are as before.
    assert _with(reader, CART_ITEMS)["am"] == one["am"]
    printed = _printed(capsys)
    assert printed == [
        {"am": one["am"], "en": CART_ITEMS, "better": _better(one["am"]),
         "where": one["where_en"]}
    ]  # fmt: skip
    assert "Abebech" not in json.dumps(printed, ensure_ascii=False)
    assert founder.get(path).json()["waiting"] == 0
    assert [c["id"] for c in founder.get(f"{path}?state=taken").json()["items"]] == [card["id"]]
    assert [c["id"] for c in founder.get(f"{path}?state=left").json()["items"]] == [left]
    # The founder may think again.
    assert founder.post(f"{path}/{card['id']}", json={"decision": "left"}).status_code == 200
    assert _printed(capsys) == []
    row = db.scalars(select(AuditLog).where(AuditLog.action == "amharic.correction_taken")).one()
    assert row.before == {"decision": None, "am": one["am"]}
    assert row.after == {"am": _better(one["am"])}


def test_two_readers_corrections_wait_side_by_side_and_one_is_taken(
    founder: ApiClient, capsys: pytest.CaptureFixture[str]
) -> None:
    first, second = _reader(founder, "One (DEMO)"), _reader(founder, "Two (DEMO)")
    one = _with(first, CART_ITEMS)
    path = f"/reading/texts/{one['hash']}"
    first.put(path, json={"verdict": "better", "better": "{count} አንድ"})
    second.put(path, json={"verdict": "better", "better": "{count} ሁለት"})
    items = founder.get("/admin/amharic/corrections").json()["items"]
    assert [item["better"] for item in items] == ["{count} አንድ", "{count} ሁለት"]
    for item in items:
        decided = founder.post(
            f"/admin/amharic/corrections/{item['id']}", json={"decision": "taken"}
        )
        assert decided.status_code == 200
    assert [entry["better"] for entry in _printed(capsys)] == ["{count} ሁለት"]
    # Another reader's "Right" takes nothing away that the founder took.
    first.put(path, json={"verdict": "right"})
    assert [entry["better"] for entry in _printed(capsys)] == ["{count} ሁለት"]


def test_a_correction_that_was_replaced_is_not_decided(founder: ApiClient) -> None:
    reader = _reader(founder)
    one = _with(reader, CART_ITEMS)
    path = f"/reading/texts/{one['hash']}"
    reader.put(path, json={"verdict": "better", "better": "{count} አንድ"})
    old = founder.get("/admin/amharic/corrections").json()["items"][0]["id"]
    reader.put(path, json={"verdict": "better", "better": "{count} ሁለት"})
    late = founder.post(f"/admin/amharic/corrections/{old}", json={"decision": "taken"})
    assert (late.status_code, error_code(late)) == (409, "reading_correction_gone")
    assert len(founder.get("/admin/amharic/corrections").json()["items"]) == 1


def test_a_taken_correction_of_a_text_that_changed_is_not_printed(
    founder: ApiClient, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    reader = _reader(founder)
    one = _with(reader, CART_ITEMS)
    reader.put(f"/reading/texts/{one['hash']}", json={"verdict": "better", "better": "{count} አንድ"})
    item = founder.get("/admin/amharic/corrections").json()["items"][0]["id"]
    founder.post(f"/admin/amharic/corrections/{item}", json={"decision": "taken"})
    assert len(_printed(capsys)) == 1
    program = texts._of_the_program()
    monkeypatch.setattr(
        texts, "_of_the_program", lambda: tuple(t for t in program if t.en != CART_ITEMS)
    )
    assert _printed(capsys) == []


def test_a_correction_that_was_on_markx_never_comes_back(
    founder: ApiClient, db: DbSession, monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:  # fmt: skip
    """A text is corrected, and the correction itself is corrected back later."""
    reader = _reader(founder)
    program = texts._of_the_program()
    old = next(one for one in program if one.en == CART_ITEMS)
    new = dataclasses.replace(old, am="{count} ሌላ", hash=texts.text_hash("{count} ሌላ", old.en))

    def deploy(now: texts.AmharicText) -> None:
        version = tuple(now if one.en == CART_ITEMS else one for one in program)
        monkeypatch.setattr(texts, "_of_the_program", lambda: version)

    def correct(better: str) -> None:
        one = _with(reader, CART_ITEMS)
        assert one["verdict"] is None
        said = {"verdict": "better", "better": better}
        assert reader.put(f"/reading/texts/{one['hash']}", json=said).status_code == 200
        [item] = founder.get("/admin/amharic/corrections").json()["items"]
        path = f"/admin/amharic/corrections/{item['id']}"
        assert founder.post(path, json={"decision": "taken"}).status_code == 200
        assert [entry["better"] for entry in _printed(capsys)] == [better]

    correct(new.am)
    deploy(new)
    # The daily job sees that MarkX has it.
    assert service.note_live(db, datetime.now(UTC)) == 1
    db.commit()
    assert _printed(capsys) == []
    correct(old.am)
    deploy(old)
    assert _printed(capsys) == []
    # What was said of the older words before is over: they are unread, and can be corrected.
    assert _with(reader, CART_ITEMS)["verdict"] is None
    for state in ("waiting", "taken", "left"):
        shown = founder.get(f"/admin/amharic/corrections?state={state}").json()
        assert shown["items"] == [], state
    correct(new.am)
