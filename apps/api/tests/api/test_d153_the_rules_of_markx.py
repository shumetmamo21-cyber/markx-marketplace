"""The rules of MarkX, in the founder's own words (D-153).

* Until the super administrator publishes a text there is no page, no link, no question.
* A text needs both languages, each in its place, no gap for the lawyer, and its day. A
  published version never changes; older ones stay readable.
* Whoever registers, and a shop that applies or is there already: which version, and when,
  is written down.
* The first drafts say what MarkX does: the numbers in them are the numbers of the code.

Every test here fails on the code before D-153, which has none of it.
"""

from __future__ import annotations

import re
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta
from typing import Any

import pytest
from sqlalchemy import select, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session as DbSession

from markx.accounts import telegram_sign_in
from markx.accounts.models import User
from markx.accounts.permissions import StaffRole
from markx.amharic import service as reading
from markx.audit.models import AuditLog
from markx.billing import payments
from markx.billing import service as billing
from markx.core import settings_store
from markx.core.brand import BRAND, BRAND_AM
from markx.core.db import get_engine
from markx.core.settings_store import SETTINGS
from markx.ops import retention
from markx.orders import received
from markx.orders import service as orders
from markx.rules import service
from markx.rules.models import KINDS, RuleAcceptance, RuleText
from tests import telegram_play as tg
from tests.api.test_d116_fees_and_bills import _migration
from tests.conftest import ApiClient, error_code, latest_code, let_resend_cooldown_pass
from tests.factories import application_body, make_seller, staff_client

EN = f"# Who sells\n\nThe shop sells, **not {BRAND}**.\n\n- One\n- Two"
AM = f"# ማን ይሸጣል\n\nየሚሸጠው ሱቁ ነው፣ **{BRAND_AM} አይደለም**።\n\n- አንድ\n- ሁለት"
BOSS = "0911990180"


@pytest.fixture
def boss(db: DbSession) -> ApiClient:
    return staff_client(db, BOSS)


def _save(
    client: ApiClient, kind: str, en: str = EN, am: str = AM, revision: int | None = None
) -> Any:
    if revision is None:
        revision = client.get(f"/admin/rules/{kind}").json()["revision"]
    return client.put(
        f"/admin/rules/{kind}", json={"body_en": en, "body_am": am, "revision": revision}
    )


def _publish(
    client: ApiClient, kind: str, day: date | None = None, en: str = EN, am: str = AM
) -> int:
    saved = _save(client, kind, en, am)
    assert saved.status_code == 200, saved.text
    done = client.post(
        f"/admin/rules/{kind}/publish",
        json={"revision": saved.json()["revision"],
              "holds_from": (day or service.today()).isoformat()},
    )  # fmt: skip
    assert done.status_code == 200, done.text
    return int(done.json()["versions"][0]["version"])


def _a_day_goes_by(db: DbSession, monkeypatch: pytest.MonkeyPatch, days: int) -> None:
    later = service.today() + timedelta(days=days)
    monkeypatch.setattr(service, "today", lambda: later)


def _register(rules_seen: dict[str, int] | None = None, email: str = "sara@example.com") -> Any:
    body: dict[str, Any] = {
        "name": "Sara",
        "email": email,
        "password": "a-long-password-1",
        "language": "en",
    }
    if rules_seen is not None:
        body["rules_seen"] = rules_seen
    return ApiClient().post("/auth/email/register", json=body)


# -- before anything is published ------------------------------------------------------------


def test_nothing_is_published_by_itself(db: DbSession, boss: ApiClient) -> None:
    visitor = ApiClient()
    assert visitor.get("/rules").json() == []
    for kind in KINDS:
        missing = visitor.get(f"/rules/{kind}")
        assert (missing.status_code, error_code(missing)) == (404, "rules_not_found")
    # Not by reading the first drafts, nor by saving one.
    assert [one["revision"] for one in boss.get("/admin/rules").json()] == [0, 0, 0, 0]
    assert _save(boss, "buyers").status_code == 200
    assert visitor.get("/rules").json() == []
    # Nobody is asked anything, and nothing is written down.
    assert _register({}).status_code == 201
    shop, seller_id = make_seller(boss, "0911990181")
    assert shop.get(f"/seller/{seller_id}/rules").json() == {"version": None, "holds_from": None}
    assert db.scalars(select(RuleAcceptance)).all() == []


# -- who may do what -------------------------------------------------------------------------


@pytest.mark.parametrize("role", [r for r in StaffRole if r is not StaffRole.SUPER_ADMIN])
def test_every_member_of_staff_reads_the_drafts_and_only_the_super_administrator_writes(
    db: DbSession, role: StaffRole
) -> None:
    staff = staff_client(db, "0911990182", role)
    assert [one["kind"] for one in staff.get("/admin/rules").json()] == list(KINDS)
    refused = _save(staff, "buyers", revision=0)
    assert (refused.status_code, error_code(refused)) == (403, "permission_denied")
    refused = staff.post("/admin/rules/buyers/publish",
                         json={"revision": 1, "holds_from": service.today().isoformat()})  # fmt: skip
    assert error_code(refused) == "permission_denied"


def test_nobody_else_reads_a_draft() -> None:
    buyer = ApiClient()
    assert buyer.get("/admin/rules/buyers").status_code == 401
    buyer.sign_in("0911990183")
    assert buyer.get("/admin/rules").status_code == 403


# -- writing ---------------------------------------------------------------------------------


def test_two_people_never_write_over_each_other(db: DbSession, boss: ApiClient) -> None:
    other = staff_client(db, "0911990184")
    assert _save(boss, "privacy", revision=0).json()["revision"] == 1
    late = _save(other, "privacy", en=EN + "\n\nMine", revision=0)
    assert (late.status_code, error_code(late)) == (409, "rules_draft_changed")
    # The same press sent again after a lost answer changes nothing.
    assert _save(boss, "privacy", revision=0).json()["revision"] == 1
    changed = _save(other, "privacy", en=EN + "\n\nMine", revision=1).json()
    assert (changed["revision"], changed["body_en"]) == (2, EN + "\n\nMine")


def test_two_first_saves_at_once_make_one_draft(db: DbSession, boss: ApiClient) -> None:
    other = staff_client(db, "0911990184")
    both = [(boss, EN), (other, EN + "\n\nOther")]
    with ThreadPoolExecutor(2) as at_once:
        answers = list(
            at_once.map(lambda one: _save(one[0], "returns", en=one[1], revision=0), both)
        )
    assert sorted(a.status_code for a in answers) == [200, 409]


# -- publishing ------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("en", "am", "says"),
    [
        (EN, "", "rules_language_missing"),
        ("", AM, "rules_language_missing"),
        (AM, EN, "rules_language_swapped"),
        (EN, EN, "rules_language_swapped"),
        (EN + "\n\n[FOR THE LAWYER: which law holds]", AM, "rules_gap_left"),
        (EN, AM + "\n\n[ ለጠበቃው፦ የትኛው ሕግ]", "rules_gap_left"),
        (EN + "\n[for the lawyer]", AM, "rules_gap_left"),
        (EN + "\n[ask a Lawyer: tax]", AM, "rules_gap_left"),
        (EN + "\nFOR THE LAWYER: tax", AM, "rules_gap_left"),
        (EN, AM + "\n[ለጠበቃ፦ ግብር]", "rules_gap_left"),
    ],
)
def test_a_text_that_is_not_ready_is_not_published(
    boss: ApiClient, en: str, am: str, says: str
) -> None:
    revision = _save(boss, "buyers", en, am).json()["revision"]
    refused = boss.post("/admin/rules/buyers/publish",
                        json={"revision": revision, "holds_from": service.today().isoformat()})  # fmt: skip
    assert (refused.status_code, error_code(refused)) == (422, says)
    assert ApiClient().get("/rules").json() == []


@pytest.mark.parametrize("kind", KINDS)
def test_no_first_draft_can_be_published_as_it_is(boss: ApiClient, kind: str) -> None:
    first = boss.get(f"/admin/rules/{kind}").json()
    assert first["gaps_en"] == first["gaps_am"] > 0
    refused = boss.post(f"/admin/rules/{kind}/publish",
                        json={"revision": 1, "holds_from": service.today().isoformat()})  # fmt: skip
    assert error_code(refused) == "rules_not_saved"
    _save(boss, kind, first["body_en"] + "\n\nx", first["body_am"] + "\n\nሀ")
    refused = boss.post(f"/admin/rules/{kind}/publish",
                        json={"revision": 1, "holds_from": service.today().isoformat()})  # fmt: skip
    assert error_code(refused) == "rules_gap_left"


def test_a_published_text_is_read_by_everybody_with_its_day_and_version(
    db: DbSession, boss: ApiClient
) -> None:
    today = service.today()
    assert _publish(boss, "buyers") == 1
    visitor = ApiClient()
    listed = visitor.get("/rules").json()
    assert [(one["kind"], one["version"], one["holds_from"], one["holds"]) for one in listed] == [
        ("buyers", 1, today.isoformat(), True)
    ]
    assert visitor.get("/rules/buyers?lang=en").json()["body"] == EN
    assert visitor.get("/rules/buyers").json()["body"] == AM
    record = db.scalars(select(AuditLog).where(AuditLog.action == "rules.published")).one()
    boss_id = db.scalar(select(User.id).where(User.phone == f"+251{BOSS[1:]}"))
    assert (record.actor_user_id, record.target_id) == (boss_id, "buyers")
    assert record.after == {"version": 1, "holds_from": today.isoformat()}


def test_the_same_press_twice_publishes_once(boss: ApiClient) -> None:
    revision = _save(boss, "buyers").json()["revision"]
    body = {"revision": revision, "holds_from": service.today().isoformat()}
    with ThreadPoolExecutor(2) as at_once:
        answers = list(
            at_once.map(lambda _: boss.post("/admin/rules/buyers/publish", json=body), range(2))
        )
    assert [a.status_code for a in answers] == [200, 200]
    assert [len(a.json()["versions"]) for a in answers] == [1, 1]


def test_only_what_was_saved_is_published(db: DbSession, boss: ApiClient) -> None:
    _save(boss, "buyers")
    _save(staff_client(db, "0911990184"), "buyers", en=EN + "\n\nOther")
    late = boss.post("/admin/rules/buyers/publish",
                     json={"revision": 1, "holds_from": service.today().isoformat()})  # fmt: skip
    assert error_code(late) == "rules_draft_changed"


def test_a_later_day_is_waited_for_and_the_older_version_stays_readable(
    db: DbSession, boss: ApiClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    today = service.today()
    _publish(boss, "privacy")
    second = EN.replace("One", "New")
    assert _publish(boss, "privacy", today + timedelta(days=10), en=second) == 2
    visitor = ApiClient()
    now = visitor.get("/rules/privacy?lang=en").json()
    assert (now["version"], now["holds"], now["body"]) == (1, True, EN)
    assert [(v["version"], v["holds"]) for v in now["versions"]] == [(2, False), (1, True)]
    assert visitor.get("/rules/privacy?lang=en&version=2").json()["body"] == second
    _a_day_goes_by(db, monkeypatch, 10)
    assert visitor.get("/rules/privacy?lang=en").json()["version"] == 2
    assert visitor.get("/rules").json()[0]["version"] == 2
    old = visitor.get("/rules/privacy?lang=en&version=1").json()
    assert (old["body"], old["holds"]) == (EN, False)
    assert error_code(visitor.get("/rules/privacy?version=3")) == "rules_not_found"


def test_the_first_version_can_wait_too_and_nobody_is_asked_before_its_day(
    db: DbSession, boss: ApiClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    _publish(boss, "shops", service.today() + timedelta(days=3))
    visitor = ApiClient()
    assert [(v["version"], v["holds"]) for v in visitor.get("/rules").json()] == [(1, False)]
    assert visitor.get("/rules/shops").json()["holds"] is False
    shop, seller_id = make_seller(boss, "0911990181")
    assert shop.get(f"/seller/{seller_id}/rules").json()["version"] is None
    _a_day_goes_by(db, monkeypatch, 3)
    assert shop.get(f"/seller/{seller_id}/rules").json()["version"] == 1


@pytest.mark.parametrize(("days", "says"), [(-1, "rules_day_is_over"), (367, "rules_day_too_far")])
def test_no_day_that_is_over_or_years_ahead(boss: ApiClient, days: int, says: str) -> None:
    revision = _save(boss, "buyers").json()["revision"]
    refused = boss.post("/admin/rules/buyers/publish",
                        json={"revision": revision,
                              "holds_from": (service.today() + timedelta(days=days)).isoformat()})  # fmt: skip
    assert error_code(refused) == says


def test_a_correction_takes_the_place_of_a_version_before_its_day(
    db: DbSession, boss: ApiClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Nobody is led to a version that will never hold, whether the correction holds from the
    same day, from an earlier one, or while another one still does."""
    today, visitor = service.today(), ApiClient()

    def said(path: str = "") -> tuple[int, str]:
        body = visitor.get(f"/rules/buyers?lang=en{path}").json()
        return body["version"], body["state"]

    def states() -> list[tuple[int, str]]:
        versions = visitor.get("/rules/buyers").json()["versions"]
        return [(v["version"], v["state"]) for v in versions]

    _publish(boss, "buyers", today + timedelta(days=7), en=EN + "\n\nWrong")
    _publish(boss, "buyers", today + timedelta(days=7), en=EN + "\n\nRight")
    assert said() == (2, "coming")
    assert said("&version=1") == (1, "replaced")
    assert [one["version"] for one in visitor.get("/rules").json()] == [2]
    # A slip in the month: the correction may hold sooner.
    _publish(boss, "buyers", today + timedelta(days=3), en=EN + "\n\nSooner")
    assert said() == (3, "coming")
    _a_day_goes_by(db, monkeypatch, 3)
    assert said() == (3, "holds")
    _a_day_goes_by(db, monkeypatch, 30)  # the day of the ones before it comes and goes
    assert states() == [(3, "holds"), (2, "replaced"), (1, "replaced")]
    _publish(boss, "buyers", service.today() + timedelta(days=5), en=EN + "\n\n4")
    _publish(boss, "buyers", service.today() + timedelta(days=9), en=EN + "\n\n5")
    assert states()[:3] == [(5, "coming"), (4, "coming"), (3, "holds")]
    _a_day_goes_by(db, monkeypatch, 5)
    assert said("&version=3") == (3, "held")


def test_a_version_corrected_on_its_own_first_day_did_hold(boss: ApiClient) -> None:
    """A typo seen an hour later: somebody may have accepted the first one by then."""
    _publish(boss, "buyers")
    _publish(boss, "buyers", en=EN + "\n\nWithout the typo")
    versions = ApiClient().get("/rules/buyers").json()["versions"]
    assert [(v["version"], v["state"]) for v in versions] == [(2, "holds"), (1, "held")]


def test_the_day_is_the_day_in_addis_ababa(monkeypatch: pytest.MonkeyPatch) -> None:
    class Late(datetime):
        @classmethod
        def now(cls, tz: Any = None) -> datetime:
            return datetime(2026, 12, 31, 21, 30, tzinfo=tz)  # half past midnight there

    monkeypatch.setattr(service, "datetime", Late)
    assert service.today() == date(2027, 1, 1)


@pytest.mark.parametrize(
    "statement", ["update rule_texts set body_en = 'x'", "delete from rule_texts"]
)
def test_the_database_itself_keeps_a_published_version(
    db: DbSession, boss: ApiClient, statement: str
) -> None:
    _publish(boss, "buyers")
    with get_engine().connect() as connection, pytest.raises(DBAPIError, match="permission denied"):
        connection.execute(text(statement))
    assert db.scalars(select(RuleText.body_en)).all() == [EN]


# -- somebody who registers ------------------------------------------------------------------


def test_who_registers_has_the_versions_written_down(db: DbSession, boss: ApiClient) -> None:
    _publish(boss, "buyers")
    _publish(boss, "buyers", en=EN + "\n\nMore")
    _publish(boss, "privacy")
    _publish(boss, "returns")
    assert _register({"buyers": 2, "privacy": 1}).status_code == 201
    user_id = db.scalar(select(User.id).where(User.email == "sara@example.com"))
    rows = db.scalars(select(RuleAcceptance).order_by(RuleAcceptance.kind)).all()
    assert [(r.user_id, r.seller_id, r.kind, r.version, r.how) for r in rows] == [
        (user_id, None, "buyers", 2, "registered"), (user_id, None, "privacy", 1, "registered"),
    ]  # fmt: skip
    assert all(r.created_at for r in rows)


@pytest.mark.parametrize("seen", [{}, {"buyers": 1}, {"buyers": 1, "privacy": 1}])
def test_nobody_accepts_what_the_page_did_not_show(
    db: DbSession, boss: ApiClient, seen: dict[str, int]
) -> None:
    _publish(boss, "buyers")
    _publish(boss, "buyers", en=EN + "\n\nMore")
    _publish(boss, "privacy")
    refused = _register(seen)
    assert (refused.status_code, error_code(refused)) == (409, "markx_rules_changed")
    assert db.scalar(select(User.id).where(User.email == "sara@example.com")) is None
    # Whoever does not say what they showed has nothing written down: nobody saw it.
    assert _register(email="other@example.com").status_code == 201
    assert db.scalars(select(RuleAcceptance)).all() == []
    # And no account is left behind by the refusal: with the right versions it works.
    assert _register({"buyers": 2, "privacy": 1}).status_code == 201


@pytest.mark.usefixtures("telegram_linking")
@pytest.mark.founders_telegram_choice
def test_a_new_account_with_telegram_too(db: DbSession, boss: ApiClient) -> None:
    _publish(boss, "buyers")
    _publish(boss, "privacy")
    browser = ApiClient(ip="192.0.2.60")
    tg.open_link(tg.start(browser), 7_000_000_153)
    asked = tg.share_phone(7_000_000_153, "+251911990188")
    # The bot says it beside its own "Create a new account", in both languages.
    for words in ("/am/rules/buyers", "/am/rules/privacy", "/en/rules/buyers", "/en/rules/privacy",
                  "you accept the terms for buyers", "የገዢዎችን ደንብ ይቀበላሉ"):  # fmt: skip
        assert words in asked["text"]
    assert tg.type_code(browser, asked).json()["state"] == "choosing"
    refused = browser.post("/auth/telegram/sign-in/create", json={"rules_seen": {"buyers": 1}})
    assert error_code(refused) == "markx_rules_changed"
    assert db.scalars(select(RuleAcceptance)).all() == []
    seen = {"buyers": 1, "privacy": 1}
    made = browser.post("/auth/telegram/sign-in/create", json={"rules_seen": seen})
    assert made.json()["state"] == "signed_in", made.text
    assert {(r.kind, r.version, r.how) for r in db.scalars(select(RuleAcceptance))} == {
        ("buyers", 1, "registered"), ("privacy", 1, "registered"),
    }  # fmt: skip


def test_a_new_account_by_sms_too(db: DbSession, boss: ApiClient) -> None:
    _publish(boss, "buyers")

    def sign_in(phone: str, seen: dict[str, int] | None) -> Any:
        client = ApiClient()
        let_resend_cooldown_pass(phone)
        asked = client.post("/auth/otp/request", json={"phone": phone, "language": "en"})
        assert asked.status_code == 200
        body = {"phone": phone, "code": latest_code(phone), "rules_seen": seen}
        return client.post("/auth/otp/verify", json=body)

    assert error_code(sign_in("0911990187", {})) == "markx_rules_changed"
    assert sign_in("0911990187", {"buyers": 1}).json()["is_new_account"] is True
    assert [(r.kind, r.how) for r in db.scalars(select(RuleAcceptance))] == [
        ("buyers", "registered")
    ]
    # Somebody who is there already makes no account: nothing is asked or written.
    assert sign_in("0911990187", {}).json()["is_new_account"] is False
    assert len(db.scalars(select(RuleAcceptance)).all()) == 1


@pytest.mark.usefixtures("telegram_linking")
def test_the_bot_says_it_above_the_code_when_the_code_makes_the_account(
    db: DbSession, boss: ApiClient
) -> None:
    """With the question of D-120 switched off."""
    _publish(boss, "buyers")
    browser = ApiClient(ip="192.0.2.61")
    tg.open_link(tg.start(browser), 7_000_000_154)
    said = tg.share_phone(7_000_000_154, "+251911990189")
    assert "/am/rules/buyers" in said["text"]
    assert tg.type_code(browser, said).json()["state"] == "signed_in"
    assert [(r.kind, r.version) for r in db.scalars(select(RuleAcceptance))] == [("buyers", 1)]


def test_the_bot_says_nothing_of_rules_while_none_hold(db: DbSession, boss: ApiClient) -> None:
    assert telegram_sign_in._rules_of_a_new_account(db) == ""
    _publish(boss, "returns")
    _publish(boss, "buyers", service.today() + timedelta(days=1))
    assert telegram_sign_in._rules_of_a_new_account(db) == ""


# -- shops -----------------------------------------------------------------------------------


def test_a_shop_that_applies_accepts_the_terms_for_shops(db: DbSession, boss: ApiClient) -> None:
    _publish(boss, "shops")
    settings_store.set_setting(db, "sellers.invite_only", False)
    db.commit()
    owner = ApiClient()
    owner.sign_in("0911990185")
    refused = owner.post("/seller/applications", json=application_body())
    assert (refused.status_code, error_code(refused)) == (422, "rules_not_accepted")
    refused = owner.post("/seller/applications", json=application_body(rules_version=7))
    assert (refused.status_code, error_code(refused)) == (409, "markx_rules_changed")
    assert db.scalar(text("select count(*) from sellers")) == 0
    done = owner.post("/seller/applications", json=application_body(rules_version=1))
    assert done.status_code == 201, done.text
    row = db.scalars(select(RuleAcceptance)).one()
    assert (str(row.seller_id), row.kind, row.version, row.how) == (
        done.json()["id"],
        "shops",
        1,
        "applied",
    )
    assert owner.get(f"/seller/{done.json()['id']}/rules").json()["version"] is None


def test_a_shop_that_is_there_already_is_asked_and_goes_on_selling(
    db: DbSession, boss: ApiClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    shop, seller_id = make_seller(boss, "0911990181")
    _publish(boss, "shops")
    asked = shop.get(f"/seller/{seller_id}/rules").json()
    assert asked == {"version": 1, "holds_from": service.today().isoformat()}
    assert shop.get(f"/seller/{seller_id}").json()["status"] == "active"
    wrong = shop.post(f"/seller/{seller_id}/rules/accept", json={"version": 2})
    assert error_code(wrong) == "markx_rules_changed"
    with ThreadPoolExecutor(2) as at_once:
        twice = list(at_once.map(
            lambda _: shop.post(f"/seller/{seller_id}/rules/accept", json={"version": 1}), range(2)))  # fmt: skip
    assert [a.status_code for a in twice] == [200, 200]
    assert [(r.version, r.how) for r in db.scalars(select(RuleAcceptance))] == [
        (1, "seller_centre")
    ]
    assert shop.get(f"/seller/{seller_id}/rules").json()["version"] is None
    # Staff read which version, and when.
    seen = boss.get(f"/admin/sellers/{seller_id}").json()
    assert seen["rules_version"] == 1
    assert seen["rules_accepted_at"]
    # A new version asks again, once its day has come.
    _publish(boss, "shops", service.today() + timedelta(days=2), en=EN + "\n\nMore")
    assert shop.get(f"/seller/{seller_id}/rules").json()["version"] is None
    _a_day_goes_by(db, monkeypatch, 2)
    assert shop.get(f"/seller/{seller_id}/rules").json()["version"] == 2


def test_only_the_owner_is_asked_and_accepts(boss: ApiClient) -> None:
    _shop, seller_id = make_seller(boss, "0911990181")
    _publish(boss, "shops")
    stranger = ApiClient()
    stranger.sign_in("0911990186")
    assert stranger.get(f"/seller/{seller_id}/rules").status_code == 404
    assert (
        stranger.post(f"/seller/{seller_id}/rules/accept", json={"version": 1}).status_code == 404
    )


def test_nothing_of_it_is_ever_pruned(db: DbSession, boss: ApiClient) -> None:
    _publish(boss, "buyers")
    _register({"buyers": 1})
    retention.prune(db, datetime(2099, 1, 1, tzinfo=service.UTC))
    db.commit()
    assert len(db.scalars(select(RuleText)).all()) == 1
    assert len(db.scalars(select(RuleAcceptance)).all()) == 1


# -- the first drafts ------------------------------------------------------------------------


@pytest.mark.parametrize("kind", KINDS)
def test_a_first_draft_says_the_same_in_both_languages(kind: str) -> None:
    en, am = service.first_draft(kind, "en"), service.first_draft(kind, "am")
    shape = lambda body: [line[:2] if line[:2] in ("# ", "- ") else "[" if line[:1] == "[" else "p"  # noqa: E731
                          for line in body.splitlines() if line]  # fmt: skip
    assert shape(en) == shape(am)
    assert service.gaps(en) == service.gaps(am) > 0

    # Each number that stands in one stands in the other (the clock and the date are told
    # in each language's own way).
    def numbers(body: str) -> list[str]:
        plain = re.sub(r"31 March 2027|መጋቢት 22 ቀን 2019 ዓ\.ም\. \(31\.3\.2027 እ\.ኤ\.አ\.\)", "", body)
        plain = re.sub(
            r"between 8 in the morning and 8 in the evening|ከጠዋቱ 2 ሰዓት እስከ ምሽቱ 2 ሰዓት", "", plain
        )
        return sorted(re.findall(r"\d[\d,.]*\d|\d", plain))

    assert numbers(en) == numbers(am)
    assert "ሠራተኛ" not in am
    assert f"{BRAND}" not in am.replace("MARKX", "")


def _d(key: str) -> int:
    value = SETTINGS[key].default
    assert isinstance(value, int)
    return value


def _birr(santim: int) -> str:
    return f"{santim // 100:,}"


def test_the_numbers_of_the_first_drafts_are_the_numbers_of_the_code(db: DbSession) -> None:
    """They were written from the code. When a rule changes, this says which sentence of
    the first draft no longer tells the truth."""
    assert _migration().add_founders_rule(db.connection()) is True
    fee = billing.rule_in_force(db, datetime.now(service.UTC))
    assert fee is not None
    assert fee.cap_santim is not None
    said = {
        "buyers": [
            f"at most {_birr(_d('orders.max_order_value_santim'))} birr",
            f"in its first {_d('risk.new_account_days')} days it is at most "
            f"{_birr(_d('risk.new_account_max_order_value_santim'))} birr, with one open order",
            # D-183: until it has shown itself.
            "for an account without a confirmed phone number, until it is older than "
            f"{_d('risk.new_account_days')} days and one order was handed over to it",
            f"for {_d('orders.cancellation_cooldown_hours')} hours",
            f"has {_d('orders.response_window_minutes')} minutes to answer",
            f"within {_d('orders.fulfilment_hold_days')} days ends by itself",
            f"You have {received.ANSWER_WITHIN.days} days to answer",
            f"silent for {_d('orders.digital_silence_hours')} hours",
            f"once, within {_d('reviews.window_days')} days",
        ],
        "returns": [
            f"within {_d('orders.problem_window_hours')} hours after you received it",
            f"within {_d('orders.problem_decision_hours')} hours",
            f"You have {received.ANSWER_WITHIN.days} days to answer",
        ],
        "shops": [
            f"confirmed a price for {_d('offers.stale_after_days')} days",
            f"You have {_d('orders.response_window_minutes')} minutes",
            f"within {_d('orders.fulfilment_hold_days')} days ends by itself",
            f"Answer within {_d('orders.digital_silence_hours')} hours",
            f"fee is {fee.rate_bps / 100:g}% of the price of the goods, and at most "
            f"{_birr(fee.cap_santim)} birr",
            f"in its first {_d('billing.founding_free_months')} months",
            f"A delivery may cost at most {_birr(_d('delivery.max_fee_santim'))} birr",
            f"You have {_d('billing.due_days')} days to pay",
            f"{_d('billing.pause_after_days')} days later new orders",
            f"you have at least {payments.REST_WITHIN.days} days for the rest",
            # D-189: once for each bill.
            "once for each bill, after the first part that came: a later part counts as money and "
            f"gives no new days. {BRAND} can give you more time for one bill",
            # D-192: where the money goes that was too much (`payments._carry_over`).
            "comes off your oldest bill that is not paid yet; when there is none, off your next",
            f"within {_d('orders.problem_window_hours')} hours",
            f"or {_d('orders.problem_window_hours')} hours after the delivery",
        ],
        "privacy": [
            f"Sign-in codes: {retention.CODES_KEPT.total_seconds() / 3600:g} hours",
            f"nobody confirmed: {retention.NEW_EMAIL_KEPT.days} days",
            f"records of emails: {retention.EMAIL_MESSAGES_KEPT.days} days",
            f"where you are signed in: {retention.SESSIONS_KEPT.days} days",
            f"Telegram messages: {retention.SENT_KEPT.days} days",
            f"asked for a product: {_d('retention.request_numbers_days')} days",
            f"searched for: {_d('retention.search_queries_days')} days",
            # D-192: what a browser keeps, as far as the API says how long.
            f"the link, for at most {reading.LINK_WORKS.days} days",
            f"again, for {orders.GUEST_LINK_AGAIN.total_seconds() / 60:g} minutes",
        ],
    }
    assert retention.TELEGRAM_SIGN_INS_KEPT == retention.EMAIL_MESSAGES_KEPT
    assert retention.READ_MESSAGES_KEPT.days == 365  # "one year"
    assert (_d("orders.business_open_hour"), _d("orders.business_close_hour")) == (8, 20)
    assert _d("orders.max_open_direct_orders") == _d("orders.cancellations_before_cooldown") == 3
    assert _d("risk.new_account_max_open_orders") == 1
    assert _d("sellers.starter_seats") == 2  # "one more person"
    assert SETTINGS["billing.founding_period_ends"].default == "2027-03-31"
    for kind, sentences in said.items():
        body = service.first_draft(kind, "en")
        for sentence in sentences:
            assert sentence in body, f"{kind}: {sentence}"
