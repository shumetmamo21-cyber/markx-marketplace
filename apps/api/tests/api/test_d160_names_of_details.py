"""D-160: staff correct the Amharic and the English name of a product's detail, and of its
choices, such as "Colour" and "Black"; a correction of the Amharic that the founder took is
finished as soon as its words stand there. Every test here fails on the code before D-160."""

from __future__ import annotations

from typing import Any

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session as DbSession

from markx.accounts.models import StaffRole
from markx.amharic.models import AmharicReading
from markx.audit.models import AuditLog
from tests.api.test_d157_somebody_reads_all_the_amharic import _printed, _with
from tests.conftest import ApiClient, error_code
from tests.factories import staff_client


@pytest.fixture
def founder(db: DbSession) -> ApiClient:
    return staff_client(db, "0911000160")


@pytest.fixture
def colour(founder: ApiClient) -> str:
    made = founder.post(
        "/admin/catalog/attributes",
        json={"code": "tint_160", "data_type": "option", "name_en": "Tint (DEMO)", "name_am": "ቀለሙ",
              "options": [{"code": "black", "label_en": "Black (DEMO)", "label_am": "ጥቁሩ"},
                          {"code": "white", "label_en": "White (DEMO)", "label_am": "ነጩ"}]},
    )  # fmt: skip
    assert made.status_code == 201, made.text
    return str(made.json()["id"])


def _names(founder: ApiClient, lang: str) -> dict[str, Any]:
    found = next(
        a
        for a in founder.get(f"/admin/catalog/attributes?lang={lang}").json()
        if a["code"] == "tint_160"
    )
    return {"": found["name"], **{o["code"]: o["label"] for o in found["options"]}}


def _correct(who: ApiClient, attribute: str, **names: str) -> Any:
    return who.patch(f"/admin/catalog/attributes/{attribute}/names", json=names)


def test_the_name_of_a_detail_and_of_a_choice_is_corrected_in_each_language(
    founder: ApiClient, colour: str, db: DbSession
) -> None:
    assert _correct(founder, colour, am="ቀለም ማሳያ", en="Shade (DEMO)").status_code == 200
    # Only one language, and only one choice.
    assert _correct(founder, colour, option="black", am=" ጥቁር ማሳያ ").status_code == 200
    assert _names(founder, "am") == {"": "ቀለም ማሳያ", "black": "ጥቁር ማሳያ", "white": "ነጩ"}
    assert _names(founder, "en") == {
        "": "Shade (DEMO)", "black": "Black (DEMO)", "white": "White (DEMO)",
    }  # fmt: skip
    rows = db.scalars(
        select(AuditLog).where(AuditLog.action == "attribute.names_corrected").order_by(AuditLog.id)
    ).all()
    assert [row.before for row in rows] == [{"am": "ቀለሙ", "en": "Tint (DEMO)"}, {"am": "ጥቁሩ"}]
    assert rows[1].after == {"code": "tint_160", "option": "black", "am": "ጥቁር ማሳያ"}
    assert rows[0].actor_user_id is not None


def test_sent_twice_is_written_down_once_and_nothing_at_all_changes_nothing(
    founder: ApiClient, colour: str, db: DbSession
) -> None:
    for names in ({"am": "ቀለም ማሳያ"}, {"am": "ቀለም ማሳያ"}, {}):
        assert _correct(founder, colour, **names).status_code == 200
    logged = db.scalars(select(AuditLog).where(AuditLog.action == "attribute.names_corrected"))
    assert len(logged.all()) == 1


def test_a_name_is_never_empty_and_an_unknown_choice_is_refused(
    founder: ApiClient, colour: str
) -> None:
    before = _names(founder, "am")
    assert _correct(founder, colour, am="   ").status_code == 422
    assert _correct(founder, colour, am="ሀ" * 161).status_code == 422
    unknown = _correct(founder, colour, option="green", am="አረንጓዴ")
    assert (unknown.status_code, error_code(unknown)) == (404, "option_not_found")
    nowhere = _correct(founder, "0190aaaa-0000-7000-8000-000000000000", am="አረንጓዴ")
    assert (nowhere.status_code, error_code(nowhere)) == (404, "attribute_not_found")
    assert _names(founder, "am") == before


def test_only_who_looks_after_the_catalogue_corrects(
    founder: ApiClient, colour: str, db: DbSession, client: ApiClient
) -> None:
    assert _correct(client, colour, am="አዲስ").status_code == 401
    support = staff_client(db, "0911000161", StaffRole.SUPPORT)
    assert _correct(support, colour, am="አዲስ").status_code == 403
    catalogue = staff_client(db, "0911000162", StaffRole.CATALOGUE)
    assert _correct(catalogue, colour, am="አዲስ").status_code == 200


@pytest.mark.parametrize("option", ["", "black"])
def test_a_taken_correction_that_stands_there_counts_as_taken_in(
    founder: ApiClient, colour: str, db: DbSession, capsys: pytest.CaptureFixture[str], option: str
) -> None:
    english = "Black (DEMO)" if option else "Tint (DEMO)"
    text = _with(founder, english, "/admin/amharic")
    better = "ጥቁር የሆነ" if option else "የዕቃው ቀለም"
    said = founder.put(
        f"/admin/amharic/texts/{text['hash']}", json={"verdict": "better", "better": better}
    )
    assert said.status_code == 200, said.text
    waiting = founder.get("/admin/amharic/corrections").json()["items"]
    path = f"/admin/amharic/corrections/{waiting[0]['id']}"
    assert founder.post(path, json={"decision": "taken"}).status_code == 200
    assert _printed(capsys)[0]["where"].startswith("option:" if option else "attribute:")
    chosen = {"option": option} if option else {}
    assert _correct(founder, colour, am=better, **chosen).status_code == 200
    # At once, and not only when the daily job has looked.
    row = db.scalars(select(AmharicReading)).one()
    db.refresh(row)
    assert row.live_since is not None
    assert founder.get("/admin/amharic/corrections?state=taken").json()["items"] == []
    assert _printed(capsys) == []
    assert _with(founder, english, "/admin/amharic")["am"] == better
