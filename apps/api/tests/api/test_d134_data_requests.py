"""People who ask about their data are answered (C-28; D-134, the audit's L4).
Every test here fails on the code before D-134."""

from __future__ import annotations

import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session as DbSession

from markx.accounts.models import DataRequest, DataRequestAnswer, StaffRole, User
from markx.audit.models import AuditLog
from markx.notifications.models import Notification
from markx.ops import checks
from tests.conftest import ApiClient, error_code
from tests.factories import staff_client


@pytest.fixture
def person() -> ApiClient:
    client = ApiClient()
    client.sign_in("0911223344")
    client.patch("/me", json={"name": "Hana Girma"})
    return client


def _ask(person: ApiClient, kind: str = "delete", note: str | None = "All of it, please") -> str:
    asked = person.post("/me/data-requests", json={"kind": kind, "note": note})
    assert asked.status_code == 201, asked.text
    return str(asked.json()["id"])


def test_staff_see_who_asks_answer_and_close_and_the_person_reads_it(
    person: ApiClient, db: DbSession
) -> None:
    first, second = _ask(person), _ask(person, "correct", None)
    db.execute(
        text("update data_requests set created_at = now() - interval '3 days' where id = :i"),
        {"i": first},
    )
    db.commit()
    support = staff_client(db, "0911000300", StaffRole.SUPPORT)
    rows = support.get("/admin/data-requests").json()
    assert [row["id"] for row in rows] == [first, second], "who has waited longest comes first"
    assert (rows[0]["kind"], rows[0]["note"], rows[0]["name"], rows[0]["phone"]) == (
        "delete", "All of it, please", "Hana Girma", "+251911223344",
    )  # fmt: skip
    assert support.get("/admin/dashboard").json()["data_requests_open"] == 2

    path = f"/admin/data-requests/{first}"
    unanswered = support.post(f"{path}/close", json={"outcome": "done"})
    assert (unanswered.status_code, error_code(unanswered)) == (409, "data_request_unanswered")
    words = {"body": "Your addresses are gone. Orders stay, by law.", "idempotency_key": "a" * 20}
    for _ in range(2):  # sent again after a lost answer: there once, told once
        assert support.post(f"{path}/answer", json=words).status_code == 200
    assert support.post(f"{path}/answer", json={"body": "Anything else?"}).status_code == 200
    mine = {row["id"]: row for row in person.get("/me/data-requests").json()}
    assert [a["body"] for a in mine[first]["answers"]] == [
        "Your addresses are gone. Orders stay, by law.", "Anything else?",
    ]  # fmt: skip
    assert (mine[first]["status"], mine[second]["answers"]) == ("open", [])
    # Who wrote it is nobody's business outside.
    assert set(mine[first]["answers"][0]) == {"body", "created_at"}
    db.rollback()
    assert (
        db.scalar(
            select(func.count())
            .select_from(Notification)
            .where(Notification.template == "account.data_request_answered")
        )
        == 2
    )
    assert support.post(f"{path}/close", json={"outcome": "done"}).status_code == 200
    assert [row["id"] for row in support.get("/admin/data-requests").json()] == [second]
    closed = support.get("/admin/data-requests", params={"status": "closed"}).json()
    assert [(row["id"], row["status"]) for row in closed] == [(first, "done")]
    late = support.post(f"{path}/answer", json={"body": "One more thing"})
    assert (late.status_code, error_code(late)) == (409, "data_request_closed")
    # Nothing was deleted by it, and the log says who, never what.
    db.rollback()
    assert db.scalar(select(User.name).where(User.phone == "+251911223344")) == "Hana Girma"
    log = db.scalars(select(AuditLog).where(AuditLog.target_type == "data_request")).all()
    assert {line.action for line in log} == {
        "data_request.viewed", "data_request.answer", "data_request.close",
    }  # fmt: skip
    assert "addresses" not in str([(line.before, line.after) for line in log])


def test_who_may_and_nobody_answers_their_own(person: ApiClient, db: DbSession) -> None:
    request_id = _ask(person)
    for number, role in (("0911000304", StaffRole.FINANCE), ("0911000305", StaffRole.CATALOGUE)):
        staff = staff_client(db, number, role)
        assert staff.get("/admin/data-requests").status_code == 403
        assert (
            staff.post(
                f"/admin/data-requests/{request_id}/answer", json={"body": "Yes"}
            ).status_code
            == 403
        )
    assert person.get("/admin/data-requests").status_code == 403
    staff = staff_client(db, "0911000300", StaffRole.SUPPORT)
    themselves = ApiClient()
    themselves.sign_in("0911000300")
    own = _ask(themselves)
    for path, body in (("answer", {"body": "Of course"}), ("close", {"outcome": "done"})):
        refused = staff.post(f"/admin/data-requests/{own}/{path}", json=body)
        assert (refused.status_code, error_code(refused)) == (403, "conflict_own_account")


def test_a_person_has_three_open_requests_at_most(person: ApiClient, db: DbSession) -> None:
    ids = [_ask(person) for _ in range(3)]
    refused = person.post("/me/data-requests", json={"kind": "export"})
    assert (refused.status_code, error_code(refused)) == (409, "data_requests_waiting")
    staff = staff_client(db, "0911000300", StaffRole.SUPPORT)
    path = f"/admin/data-requests/{ids[0]}"
    assert staff.post(f"{path}/answer", json={"body": "We cannot"}).status_code == 200
    assert staff.post(f"{path}/close", json={"outcome": "refused"}).status_code == 200
    assert person.post("/me/data-requests", json={"kind": "export"}).status_code == 201
    db.rollback()
    assert db.scalar(select(func.count()).select_from(DataRequest)) == 4


def test_at_the_same_moment_three_are_kept_and_an_answer_is_there_once(
    person: ApiClient, db: DbSession
) -> None:
    def ask(_: int) -> int:
        return int(person.post("/me/data-requests", json={"kind": "export"}).status_code)

    with ThreadPoolExecutor(max_workers=6) as pool:
        codes = sorted(pool.map(ask, range(6)))
    assert codes == [201, 201, 201, 409, 409, 409]
    staff = [staff_client(db, f"091100030{i}", StaffRole.SUPPORT) for i in (0, 1)]
    request = staff[0].get("/admin/data-requests").json()[0]["id"]
    path = f"/admin/data-requests/{request}"
    words = {"body": "We will call you.", "idempotency_key": "the-same-answer-twice"}
    start = threading.Barrier(2)

    def answer(who: ApiClient) -> int:
        start.wait()
        return int(who.post(f"{path}/answer", json=words).status_code)

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert list(pool.map(answer, staff)) == [200, 200]
    db.rollback()
    assert db.scalar(select(func.count()).select_from(DataRequestAnswer)) == 1


def test_the_watch_tells_of_one_that_nobody_answers(person: ApiClient, db: DbSession) -> None:
    _ask(person)
    assert checks.data_requests_waiting(db, datetime.now(UTC) + timedelta(days=13)) == []
    (finding,) = checks.data_requests_waiting(db, datetime.now(UTC) + timedelta(days=15))
    assert finding.key == "accounts.data_requests_overdue"
    assert "0911" not in finding.summary
