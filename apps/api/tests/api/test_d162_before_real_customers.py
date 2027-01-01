"""D-162: how far MarkX is from its first real customers, for the super administrator: twelve
marks, from what MarkX reads itself and what only the founder can say. Every test here fails on
the code before D-162."""

from __future__ import annotations

import json
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from typing import Any

import pytest
from sqlalchemy import Engine, insert, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session as DbSession

from markx.accounts.models import StaffRole
from markx.admin import launch
from markx.admin.models import ITEMS, LaunchWord
from markx.amharic import texts
from markx.audit.models import AuditLog
from markx.backup.models import BackupRun
from markx.core.config import get_config
from markx.notifications.models import Outbox
from markx.ops import notify
from markx.ops import service as ops
from markx.ops.alerts import TelegramAlertSender
from markx.ops.models import OpsAlert
from markx.worker.outbox import DIED
from tests.api.test_d153_the_rules_of_markx import _publish
from tests.api.test_d157_somebody_reads_all_the_amharic import _better, _with
from tests.bazaar import Bazaar
from tests.conftest import ApiClient, error_code
from tests.factories import staff_client

PAGE = "/admin/before-customers"


@pytest.fixture
def founder(db: DbSession) -> ApiClient:
    return staff_client(db, "0911000170")


def _marks(founder: ApiClient) -> dict[int, dict[str, Any]]:
    answer = founder.get(PAGE)
    assert answer.status_code == 200, answer.text
    body = answer.json()
    assert [one["number"] for one in body["marks"]] == list(range(1, 13))
    assert body["done"] == sum(one["state"] == "done" for one in body["marks"])
    return {one["number"]: one for one in body["marks"]}


def _fact(mark: dict[str, Any], key: str) -> dict[str, Any]:
    return next(dict(one) for one in mark["facts"] if one["key"] == key)


def _back(who: ApiClient, item: str, at: str) -> Any:
    return who.delete(f"{PAGE}/{item}", params={"at": at})


def _set(monkeypatch: pytest.MonkeyPatch, **values: Any) -> None:
    """This server's settings, as `launch` reads them."""
    real = get_config()
    names = (
        "public_origin", "email_address", "telegram_bot_token", "alert_telegram_chat_id",
        "bot_check_provider", "email_on", "search_engines", "google_on",
    )  # fmt: skip
    now = SimpleNamespace(**{name: getattr(real, name) for name in names} | values)
    monkeypatch.setattr(launch, "get_config", lambda: now)


# -- the page ----------------------------------------------------------------------------------


def test_twelve_marks_and_only_for_the_super_administrator(
    founder: ApiClient, db: DbSession, client: ApiClient
) -> None:
    marks = _marks(founder)
    # The audit's three points are closed in the code; nothing else is true of an empty MarkX.
    assert {n: one["state"] for n, one in marks.items() if one["state"] != "not_done"} == {
        1: "not_known", 4: "not_known", 8: "not_known", 9: "done", 10: "not_known",
    }  # fmt: skip
    assert {n: one["next"] for n, one in marks.items()} == {
        1: "legal", 2: "domain", 3: "rules", 4: "secrets", 5: "restore", 6: "alarms", 7: "read",
        8: "devices", 9: None, 10: "test_data", 11: "shops", 12: "orders",
    }  # fmt: skip
    assert client.get(PAGE).status_code == 401
    for number, role in enumerate(StaffRole):
        if role == StaffRole.SUPER_ADMIN:
            continue
        other = staff_client(db, f"09110001{71 + number}", role)
        assert other.get(PAGE).status_code == 403
        assert other.put(f"{PAGE}/legal", json={"note": "x"}).status_code == 403
        assert _back(other, "legal", "2026-12-25T10:00:00Z").status_code == 403


# -- what MarkX reads itself, and nobody can tick ------------------------------------------------


@pytest.mark.parametrize(
    "key",
    ["domain", "rules", "restore", "alarms", "person_check", "second_admin", "read", "audit",
     "shops", "products", "orders", "nothing"],
)  # fmt: skip
def test_nobody_can_tick_what_markx_reads_itself(founder: ApiClient, key: str) -> None:
    assert founder.put(f"{PAGE}/{key}", json={"note": "It is so"}).status_code == 422
    assert _back(founder, key, "2026-12-25T10:00:00Z").status_code == 422


def test_which_of_the_four_rules_are_published(founder: ApiClient) -> None:
    rule = _fact(_marks(founder)[3], "rules")
    assert (rule["have"], rule["of"], rule["yes"]) == (0, 4, False)
    kinds = list(rule["missing"])
    assert len(kinds) == 4
    for left, kind in enumerate(kinds, 1):
        _publish(founder, kind)
        rule = _fact(_marks(founder)[3], "rules")
        assert rule["missing"] == kinds[left:]
    mark = _marks(founder)[3]
    assert _fact(mark, "rules")["yes"] is True
    # A lawyer has read them: that only the founder knows.
    assert (mark["state"], mark["next"]) == ("not_known", "lawyer")
    said = founder.put(f"{PAGE}/lawyer", json={"note": "Read on Monday"})
    assert said.status_code == 200
    assert _marks(founder)[3]["state"] == "done"


def _drill(engine: Engine, *, status: str, days: int, elsewhere: bool = True) -> None:
    """As the backup service writes it: the site itself may not."""
    when = datetime.now(UTC) - timedelta(days=days)
    with engine.begin() as connection:
        connection.execute(
            insert(BackupRun).values(
                id=uuid.uuid4(), kind="drill", status=status, backup_id="20261224T230000Z-3fa2c1d0",
                environment="production", destination="gcs", offsite=True, started_at=when,
                finished_at=when, details={"offsite_report": elsewhere},
                error_code=None if status == "succeeded" else "made_up",
            )
        )  # fmt: skip


def test_the_day_of_the_last_test_restore_that_passed_elsewhere(
    founder: ApiClient, migrator_engine: Engine
) -> None:
    _drill(migrator_engine, status="failed", days=1)
    _drill(migrator_engine, status="succeeded", days=2, elsewhere=False)  # on the server itself
    assert _fact(_marks(founder)[5], "restore") == {
        "key": "restore", "yes": False, "have": None, "of": None, "day": None, "missing": [],
    }  # fmt: skip
    _drill(migrator_engine, status="succeeded", days=9)
    _drill(migrator_engine, status="succeeded", days=4)
    mark = _marks(founder)[5]
    day = (datetime.now(UTC) + timedelta(hours=3) - timedelta(days=4)).date().isoformat()
    assert _fact(mark, "restore")["day"] == day
    assert (mark["state"], mark["next"]) == ("not_known", "key")


def test_whether_alarms_reach_telegram(
    founder: ApiClient, db: DbSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert _fact(_marks(founder)[6], "alarms")["yes"] is False  # not set up
    _set(monkeypatch, telegram_bot_token="123:made-up", alert_telegram_chat_id="-100123")
    # Set up, and none has ever gone there: MarkX does not guess.
    mark = _marks(founder)[6]
    assert _fact(mark, "alarms")["yes"] is None

    alert = OpsAlert(key="demo", source="watch", severity="warning", summary="Made up")
    db.add(alert)
    db.flush()
    row = Outbox(topic=ops.TOPIC_ALERT, payload={"alert_id": str(alert.id), "state": "opened"})
    db.add(row)
    db.flush()
    # Written to the log only, before the group existed: that is no proof.
    ops.handle_alert(db, row)
    row.status, row.finished_at = "done", datetime.now(UTC)
    db.commit()
    assert _fact(_marks(founder)[6], "alarms")["yes"] is None

    sent: list[str] = []
    sender = TelegramAlertSender("123:made-up", "-100123")
    monkeypatch.setattr(sender, "send", lambda **words: sent.append(words["key"]))
    monkeypatch.setattr(ops, "get_alert_sender", lambda: sender)
    ops.handle_alert(db, row)
    db.commit()
    assert sent == ["demo"]
    alarms = _fact(_marks(founder)[6], "alarms")
    assert (alarms["yes"], alarms["day"] is not None) == (True, True)

    # The next one is on its way: that says nothing yet.
    late = Outbox(topic=ops.TOPIC_ALERT, payload={"alert_id": str(alert.id)}, attempts=1,
                  last_error=DIED)  # fmt: skip
    db.add(late)
    db.commit()
    assert _fact(_marks(founder)[6], "alarms")["yes"] is True
    # It does not get through, and in the end MarkX gives up.
    for late.status, late.last_error in (("pending", "SendFailed: made up"), ("failed", None)):
        db.commit()
        assert _fact(_marks(founder)[6], "alarms")["yes"] is False


def test_the_test_alarm_of_the_server_is_a_proof(
    founder: ApiClient, db: DbSession, monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:  # fmt: skip
    """The step the page gives, "send a test alarm", makes the fact true; also after an alarm
    that never got through."""
    _set(monkeypatch, telegram_bot_token="123:made-up", alert_telegram_chat_id="-100123")
    db.add(Outbox(topic=ops.TOPIC_ALERT, payload={}, status="failed", attempts=8))
    db.commit()
    assert _fact(_marks(founder)[6], "alarms")["yes"] is False
    # To the log only: nobody was told, and nothing is noted.
    assert notify.main(["test"]) == notify.EXIT_NOT_DELIVERED
    assert _fact(_marks(founder)[6], "alarms")["yes"] is False

    sender = TelegramAlertSender("123:made-up", "-100123")
    monkeypatch.setattr(sender, "send", lambda **words: None)
    monkeypatch.setattr(notify, "get_alert_sender", lambda: sender)
    assert notify.main(["test"]) == 0
    assert _fact(_marks(founder)[6], "alarms")["yes"] is True
    # It stands among the alerts as one that is over, and opens none.
    board = founder.get("/admin/ops/alerts").json()
    assert "ops.test_alert" in json.dumps(board)
    assert ops.open_alerts(db) == []

    # Without a database the test says the same, and that it could not be noted.
    def gone() -> None:
        raise RuntimeError("made up")

    monkeypatch.setattr(notify, "session_scope", gone)
    capsys.readouterr()
    assert notify.main(["test"]) == 0
    assert "not noted in the database: RuntimeError" in capsys.readouterr().out


def test_the_person_check_and_a_second_super_administrator(
    founder: ApiClient, db: DbSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    mark = _marks(founder)[6]
    assert (_fact(mark, "person_check")["yes"], _fact(mark, "second_admin")["yes"]) == (
        False,
        False,
    )
    _set(monkeypatch, bot_check_provider="turnstile")
    staff_client(db, "0911000180", StaffRole.OPERATIONS)
    mark = _marks(founder)[6]
    assert (_fact(mark, "person_check")["yes"], _fact(mark, "second_admin")["yes"]) == (True, False)
    staff_client(db, "0911000181")
    assert _fact(_marks(founder)[6], "second_admin") == {
        "key": "second_admin", "yes": True, "have": 2, "of": None, "day": None, "missing": [],
    }  # fmt: skip


@pytest.mark.parametrize(
    ("origin", "email", "own", "own_email"),
    [
        ("https://35-234-81-91.sslip.io", "someone@gmail.com", False, False),
        ("https://35.234.81.91", None, False, False),
        ("http://localhost:3000", None, False, False),
        ("https://markx.example", "someone@gmail.com", True, False),
        ("https://markx.example", "hello@markx.example", True, True),
        ("https://www.markx.example", "hello@markx.example", True, True),
        ("https://markx.example", "hello@notmarkx.example", True, False),
        ("https://markx.example", None, True, False),
    ],
)
def test_a_name_of_its_own_and_email_from_it(
    founder: ApiClient, monkeypatch: pytest.MonkeyPatch, origin: str, email: str | None, own: bool,
    own_email: bool,
) -> None:  # fmt: skip
    _set(monkeypatch, public_origin=origin, email_address=email, email_on=bool(email))
    mark = _marks(founder)[2]
    assert (_fact(mark, "domain")["yes"], _fact(mark, "own_email")["yes"]) == (own, own_email)
    # MarkX has no sign-in with Google yet: the mark says so, whatever else is there.
    assert _fact(mark, "google_sign_in")["yes"] is False
    assert mark["state"] == "not_done"
    # An address alone sends nothing: the mail server's settings are missing.
    _set(monkeypatch, public_origin=origin, email_address=email, email_on=False)
    assert _fact(_marks(founder)[2], "own_email")["yes"] is False


def test_how_much_of_the_amharic_is_read(
    founder: ApiClient, db: DbSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    first = _fact(_marks(founder)[7], "read")
    assert (first["have"], first["yes"]) == (0, False)
    assert first["of"] == len(texts.every_text(db))
    # A MarkX with two texts, for this test.
    two = [_with(founder, words, "/admin/amharic") for words in ("{count} items", "Your cart")]
    every = {one.hash: one for one in texts.every_text(db)}
    monkeypatch.setattr(texts, "every_text", lambda _: [every[one["hash"]] for one in two])
    say = "/admin/amharic/texts/{}"
    founder.put(say.format(two[0]["hash"]), json={"verdict": "right"})
    assert _fact(_marks(founder)[7], "read")["have"] == 1
    better = {"verdict": "better", "better": _better(two[1]["am"])}
    founder.put(say.format(two[1]["hash"]), json=better)
    mark = _marks(founder)[7]
    assert _fact(mark, "read")["yes"] is True
    assert (mark["state"], mark["next"]) == ("not_done", "corrections")
    waiting = founder.get("/admin/amharic/corrections").json()["items"][0]["id"]
    path = f"/admin/amharic/corrections/{waiting}"
    founder.post(path, json={"decision": "taken"})
    assert _marks(founder)[7]["next"] == "corrections_in"  # taken, and not on MarkX yet
    founder.post(path, json={"decision": "left"})
    assert _marks(founder)[7]["state"] == "done"


def test_the_shops_the_products_and_the_orders_are_those_of_today(db: DbSession) -> None:
    bazaar = Bazaar(db)
    marks = _marks(bazaar.staff)
    goal = bazaar.staff.get("/admin/today").json()["goal"]
    for mark, key in ((11, "shops"), (11, "products"), (12, "orders")):
        fact = _fact(marks[mark], key)
        assert {"have": fact["have"], "of": fact["of"]} == goal[key]
    assert _fact(marks[11], "shops")["have"] == 2


# -- what the founder says ------------------------------------------------------------------------


def test_said_with_a_note_the_name_and_the_day_and_taken_back(
    founder: ApiClient, db: DbSession
) -> None:
    from markx.accounts.models import User

    me = db.scalars(select(User).where(User.phone == "+251911000170")).one()
    me.name = "Almaz (DEMO)"
    db.commit()
    said = founder.put(f"{PAGE}/legal", json={"note": "  Asked the lawyer\non Monday "})
    assert said.status_code == 200, said.text
    mark = _marks(founder)[1]
    assert mark["state"] == "done"
    (word,) = mark["said"]
    assert (word["key"], word["note"], word["by"]) == (
        "legal", "Asked the lawyer on Monday", "Almaz (DEMO)",
    )  # fmt: skip
    assert datetime.fromisoformat(word["at"]) > datetime.now(UTC) - timedelta(minutes=1)
    # Sent once more: the same. Another note does not write over the first.
    same = {"note": "Asked the lawyer on Monday"}
    assert founder.put(f"{PAGE}/legal", json=same).status_code == 200
    other = founder.put(f"{PAGE}/legal", json={"note": "On Tuesday"})
    assert (other.status_code, error_code(other)) == (409, "launch_said_already")
    # Whoever reads an older page takes nothing back that they have not seen.
    stale = _back(founder, "legal", "2026-12-25T10:00:00Z")
    assert (stale.status_code, error_code(stale)) == (409, "launch_changed")
    assert founder.delete(f"{PAGE}/legal").status_code == 422
    for _ in range(2):
        assert _back(founder, "legal", word["at"]).status_code == 200
    assert _marks(founder)[1]["said"] == [{"key": "legal", "note": None, "by": None, "at": None}]
    # Both stand in the record of actions, once each, and what was said stays in the table.
    rows = db.scalars(
        select(AuditLog).where(AuditLog.action.like("launch.%")).order_by(AuditLog.id)
    ).all()
    assert [(r.action, r.target_id, r.before, r.after) for r in rows] == [
        ("launch.said", "legal", None, {"note": "Asked the lawyer on Monday"}),
        ("launch.taken_back", "legal", {"note": "Asked the lawyer on Monday"}, None),
    ]
    assert {r.actor_user_id for r in rows} == {me.id}
    assert founder.put(f"{PAGE}/legal", json={"note": "On Tuesday"}).status_code == 200
    assert len(db.scalars(select(LaunchWord)).all()) == 2


def test_every_word_belongs_to_a_mark_and_makes_it_known(founder: ApiClient) -> None:
    assert set(ITEMS) == set(launch.WORDS)
    for item, mark in launch.WORDS.items():
        assert founder.put(f"{PAGE}/{item}", json={"note": "Done"}).status_code == 200
        said = {one["key"]: one["note"] for one in _marks(founder)[mark]["said"]}
        assert said[item] == "Done"
    # What MarkX reads itself still says no.
    assert {n for n, one in _marks(founder).items() if one["state"] == "done"} == {1, 4, 8, 9, 10}


@pytest.mark.parametrize(
    "note",
    ["", "   ", "x" * 301, "The key is 7000000001:AAbbCCddEEffGGhhIIjjKK", "token ABCDEF0123456789abcdef",
     "group -1001234567890", "Call the buyer 0911223344", "0911 22 33 44", "+251 911 223 344",
     "(0911) 223-344", "+44 20 7946 0958", "251.711.22.33.44", "00251 911 22 33 44", "group -100 1234 5678 90", "\u200b"],
)  # fmt: skip
def test_a_note_is_short_and_no_secret_or_number(founder: ApiClient, note: str) -> None:
    assert founder.put(f"{PAGE}/secrets", json={"note": note}).status_code == 422
    assert _marks(founder)[4]["state"] == "not_known"


@pytest.mark.parametrize(
    "note",
    ["On 25.12.2026 at 14:30", "2026-12-25, letter 12/2019", "17 ታኅሣሥ 2019", "07.01.2027 10:30",
     "09.12.2026 14 pages", "30.09.2026 25.12.2026", "01.09.2026-25.12.2026", "It cost ETB 12 500.00",
     "30 shops and 500 products, 2 lawyers", "Two copies: one at home, one at the bank"],
)  # fmt: skip
def test_a_day_a_price_and_a_count_are_no_secret(founder: ApiClient, note: str) -> None:
    assert founder.put(f"{PAGE}/secrets", json={"note": note}).status_code == 200


def test_two_at_once_say_it_once(founder: ApiClient, db: DbSession) -> None:
    second = staff_client(db, "0911000182")

    def say(number: int) -> int:
        who = founder if number % 2 else second
        return int(who.put(f"{PAGE}/key", json={"note": f"By {number % 2}"}).status_code)

    with ThreadPoolExecutor(max_workers=6) as side_by_side:
        codes = list(side_by_side.map(say, range(6)))
    assert set(codes) <= {200, 409}
    assert 200 in codes
    db.rollback()
    row = db.scalars(select(LaunchWord)).one()
    with pytest.raises(IntegrityError):
        db.execute(
            insert(LaunchWord).values(
                id=uuid.uuid4(), item="key", note="x", said_by_user_id=row.said_by_user_id,
                said_at=datetime.now(UTC),
            )
        )  # fmt: skip
    db.rollback()


def test_nothing_secret_no_number_and_nobody_stands_there(
    db: DbSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A MarkX with orders, a bot, an alert group and a mailbox: the page names none of them."""
    from tests.api.test_fulfilment import _dispatched_alpha

    bazaar = Bazaar(db)
    buyer, order, _, code = _dispatched_alpha(bazaar)
    secret = {
        "telegram_bot_token": "7000000001:TEST-ONLY-not-a-token",
        "alert_telegram_chat_id": "-1009876543210", "email_address": "mailbox@example.com",
        "public_origin": "https://markx-page.example",
    }  # fmt: skip
    _set(monkeypatch, **secret)
    page = bazaar.staff.get(PAGE)
    said = json.dumps(page.json(), ensure_ascii=False)
    address = buyer.get(f"/me/orders/{order['id']}").json()["address"]
    for never in (
        *secret.values(), "markx-page", "mailbox", order["code"], code, "Alpha",
        *(str(address[key]) for key in ("recipient_name", "phone", "landmark")),
    ):  # fmt: skip
        assert never not in said, never
    assert page.headers["cache-control"] == "no-store"
