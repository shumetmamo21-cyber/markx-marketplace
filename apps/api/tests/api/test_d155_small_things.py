"""Small things before the first thirty shops (D-155).

* A shop that was closed while its application waited waits no more; the other lists of what
  waits are looked at in the same way.
* Everybody with an account is told once of new terms for buyers and a new privacy notice.

Every test here fails on the code before D-155.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, time, timedelta
from typing import Any

import pytest
from sqlalchemy import select, update
from sqlalchemy.orm import Session as DbSession

from markx.accounts.models import StaffRole, User, UserStatus
from markx.core.ids import first_uuid7_of, uuid7
from markx.notifications.models import Notification, Outbox
from markx.ops import staff_news, waiting
from markx.ops.models import StaffEvent, StaffNoticeKind
from markx.rules import service, telling
from markx.rules.models import RuleTelling, RuleText
from markx.sellers.models import Seller
from markx.worker.jobs import JOBS
from tests.api.test_d153_the_rules_of_markx import _publish, _register
from tests.conftest import ApiClient, error_code, latest_code
from tests.factories import (
    accept_staff_link,
    make_staff_link,
    staff_client,
    start_application,
    submit_application,
)

BOSS = "0911990200"


@pytest.fixture
def boss(db: DbSession) -> ApiClient:
    return staff_client(db, BOSS)


def _id(db: DbSession, phone: str) -> uuid.UUID:
    db.rollback()
    return db.scalars(select(User.id).where(User.phone == "+251" + phone[1:])).one()


def _waits(client: ApiClient) -> dict[str, int]:
    response = client.get("/admin/today")
    assert response.status_code == 200, response.text
    return {one["key"]: one["count"] for one in response.json()["waiting"]}


def _names(client: ApiClient, **query: Any) -> list[str]:
    response = client.get("/admin/sellers", params=query)
    assert response.status_code == 200, response.text
    return [one["trade_name"] for one in response.json()]


# -- what nobody can decide any more ---------------------------------------------------------


def test_a_shop_closed_while_its_application_waited_waits_no_more(
    db: DbSession, boss: ApiClient
) -> None:
    going, going_id = start_application(boss, "0911990201", tin="0000000201", trade_name="Going")
    submit_application(going, going_id)
    staying, staying_id = start_application(
        boss, "0911990202", tin="0000000202", trade_name="Staying"
    )
    submit_application(staying, staying_id)
    asked, asked_id = start_application(boss, "0911990203", tin="0000000203", trade_name="Asked")
    submit_application(asked, asked_id)
    more = boss.post(f"/admin/sellers/{asked_id}/request-documents", json={"reason": "Unclear"})
    assert more.status_code == 200
    assert _waits(boss) == {"applications": 2}
    assert _names(boss, review_state="pending") == ["Going", "Staying"]
    assert _names(boss, review_state="needs_documents") == ["Asked"]
    # What came in is a message of its own (D-146): it names what still waits.
    heard = [db.scalars(select(StaffEvent.id).where(StaffEvent.seller_id == uuid.UUID(one))).one()
             for one in (going_id, staying_id)]  # fmt: skip
    notice = staff_news._write(  # as the job writes it
        db, db.get_one(User, _id(db, BOSS)), StaffNoticeKind.AT_ONCE, datetime.now(UTC), heard,
    )  # fmt: skip
    db.commit()

    for client, seller_id in ((going, going_id), (asked, asked_id)):
        assert client.post(f"/seller/{seller_id}/close").status_code == 200
        # Why it must not be counted: neither answer is possible.
        for path, body in (
            ("approve", {"verification_level": 1, "shop_visited": False,
                         "payout_account_name_matches": True}),
            ("reject", {"reason": "It is closed"}),
        ):  # fmt: skip
            refused = boss.post(f"/admin/sellers/{seller_id}/{path}", json=body)
            assert error_code(refused) == "not_awaiting_review"

    assert _waits(boss) == {"applications": 1}
    # The morning message asks the same place.
    told = waiting.what_waits(
        db, datetime.now(UTC), user_id=_id(db, BOSS), role=StaffRole.SUPER_ADMIN
    )
    assert [(one.key, one.count) for one in told] == [("applications", 1)]
    news = staff_news._news(db, notice.id, _id(db, BOSS), StaffRole.SUPER_ADMIN)
    assert [one["name"] for one in news] == ["Staying"]
    # Neither list of those that wait has it; the closed shops do, the newest first.
    assert _names(boss, review_state="pending") == ["Staying"]
    assert _names(boss, review_state="needs_documents") == []
    assert _names(boss, status="closed") == ["Going", "Asked"]
    assert _names(boss, status="closed", newest_first=True) == ["Asked", "Going"]
    assert _names(boss, status="closed", newest_first=True, limit=1, after=asked_id) == ["Going"]
    assert _names(boss, status="closed", review_state="pending") == ["Going"]
    detail = boss.get(f"/admin/sellers/{going_id}").json()
    assert (detail["status"], detail["review_state"]) == ("closed", "pending")

    # The same person applies again: staff read there what went before.
    again = going.post("/seller/applications", json=_again())
    if again.status_code != 201:  # invitations are on in the tests: the first one is used
        assert error_code(again) == "invitation_required"
        assert boss.post(
            "/admin/sellers/invitations", json={"phone": "0911990201"}
        ).status_code == 201  # fmt: skip
        again = going.post("/seller/applications", json=_again())
    assert again.status_code == 201, again.text
    submit_application(going, again.json()["id"])
    earlier = boss.get(f"/admin/sellers/{again.json()['id']}").json()["earlier_shops"]
    assert [(one["trade_name"], one["status"]) for one in earlier] == [("Going", "closed")]


def _again() -> dict[str, Any]:
    from tests.factories import application_body

    return application_body(tin="0000000201", trade_name="Going again")


def test_an_accepted_invitation_that_nobody_can_confirm_is_not_counted(
    db: DbSession, boss: ApiClient
) -> None:
    other = staff_client(db, "0911990204")
    blocked, twice = ApiClient(), ApiClient()
    blocked.sign_in("0911990205")
    twice.sign_in("0911990206")
    ids = {}
    for name, person in (("blocked", blocked), ("twice", twice)):
        ids[name], token = make_staff_link(boss, StaffRole.SUPPORT)
        assert accept_staff_link(person, token)[0].status_code == 200
    assert _waits(boss) == {"new_staff": 2}

    # Another super administrator had invited the same person, and is faster.
    faster, token = make_staff_link(other, StaffRole.FINANCE)
    assert accept_staff_link(twice, token)[0].status_code == 200
    assert other.post(f"/admin/staff/invitations/{faster}/confirm").status_code == 200
    refused = boss.post(f"/admin/staff/invitations/{ids['twice']}/confirm")
    assert error_code(refused) == "already_staff"
    assert _waits(boss) == {"new_staff": 1}

    db.execute(
        update(User).where(User.id == _id(db, "0911990205")).values(status=UserStatus.BLOCKED)
    )
    db.commit()
    refused = boss.post(f"/admin/staff/invitations/{ids['blocked']}/confirm")
    assert error_code(refused) == "invitation_over"
    assert _waits(boss) == {}


# -- everybody is told once --------------------------------------------------------------------


def _told(db: DbSession, user_id: uuid.UUID | None = None) -> list[tuple[str, int, str]]:
    db.rollback()
    query = select(Notification).where(Notification.template.like("rules.%"))
    if user_id is not None:
        query = query.where(Notification.user_id == user_id)
    return [
        (one.template, one.params["version"], one.params["holds_from"])
        for one in db.scalars(query.order_by(Notification.id))
    ]


def _run(db: DbSession, minutes: float = 10) -> int:
    done = telling.tell_everybody(db, datetime.now(UTC) + timedelta(minutes=minutes))
    db.commit()
    return done


def test_everybody_with_an_account_is_told_once_from_which_day_it_holds(
    db: DbSession, boss: ApiClient
) -> None:
    assert "rules.tell_everybody" in {job.name for job in JOBS}
    reader = ApiClient()
    reader.sign_in("0911990210")
    gone = ApiClient()
    gone.sign_in("0911990211")
    db.execute(
        update(User).where(User.id == _id(db, "0911990211")).values(status=UserStatus.BLOCKED)
    )
    db.commit()
    assert _run(db) == 0  # nothing is published
    # The terms for shops and the text about returns are nobody's account's.
    _publish(boss, "shops")
    _publish(boss, "returns")
    assert _run(db) == 0

    sent_before = len(db.scalars(select(Outbox.id)).all())
    _publish(boss, "buyers")
    today = service.today().isoformat()
    assert _run(db) == 2  # the reader and the founder
    assert _told(db, _id(db, "0911990210")) == [("rules.buyers", 1, today)]
    assert _told(db, _id(db, "0911990211")) == []
    assert _run(db) == 0
    assert _run(db, 60 * 24) == 0
    # Where the reader finds it: the messages of the account; nothing leaves MarkX.
    [message] = reader.get("/me/notifications").json()
    assert (message["template"], message["params"]) == (
        "rules.buyers", {"version": 1, "holds_from": today},
    )  # fmt: skip
    assert reader.get("/me").json()["unread_notifications"] == 1
    assert len(db.scalars(select(Outbox.id)).all()) == sent_before

    _publish(boss, "privacy")
    assert _run(db) == 2
    assert [one[0] for one in _told(db, _id(db, "0911990210"))] == [
        "rules.buyers", "rules.privacy"]  # fmt: skip


def test_whoever_registers_with_a_version_is_not_told_of_it_again(
    db: DbSession, boss: ApiClient
) -> None:
    _publish(boss, "buyers")
    assert _register({"buyers": 1}).status_code == 201
    assert _run(db) == 1  # the founder
    assert _run(db) == 0


def test_whoever_registered_in_the_moment_of_publishing_is_told_unless_they_were_shown_it(
    db: DbSession, boss: ApiClient
) -> None:
    ApiClient().sign_in("0911990214")
    _publish(boss, "buyers")
    assert _register({"buyers": 1}).status_code == 201
    # Both accounts came a moment after the publishing began.
    published = db.scalars(select(RuleText.created_at)).one()
    db.execute(
        update(User).where(User.phone.is_distinct_from("+251" + BOSS[1:]))
        .values(created_at=published + timedelta(seconds=1))
    )  # fmt: skip
    db.commit()
    assert _run(db) == 2
    assert len(_told(db, _id(db, "0911990214"))) == 1


def test_the_same_code_works_again_once_the_new_version_was_shown(
    db: DbSession, boss: ApiClient
) -> None:
    """The form keeps the code that was typed, so it must not be used up by the refusal."""
    _publish(boss, "buyers")
    phone, client = "0911990213", ApiClient()
    asked = client.post("/auth/otp/request", json={"phone": phone, "language": "en"})
    assert asked.status_code == 200
    body = {"phone": phone, "code": latest_code(phone), "rules_seen": {}}
    refused = client.post("/auth/otp/verify", json=body)
    assert error_code(refused) == "markx_rules_changed"
    again = client.post("/auth/otp/verify", json=body | {"rules_seen": {"buyers": 1}})
    assert again.status_code == 200, again.text


def test_a_version_that_waits_for_its_day_is_told_to_whoever_comes_before_it(
    db: DbSession, boss: ApiClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    day = service.today() + timedelta(days=3)
    _publish(boss, "buyers", day)
    assert _run(db) == 1
    # They make their account while the old state still holds, and read of nothing.
    assert _register({}).status_code == 201
    assert _run(db) == 1
    assert _told(db) == [("rules.buyers", 1, day.isoformat())] * 2
    # Its day has begun and everybody was told: it is done.
    monkeypatch.setattr(service, "today", lambda: day)
    begins = datetime.combine(day, time(0, 30), service.ADDIS_ABABA)
    assert telling.tell_everybody(db, begins) == 0
    db.commit()
    [row] = db.scalars(select(RuleTelling))
    assert (row.told, row.finished_at) == (2, begins)


def test_a_version_that_never_holds_is_told_to_nobody(db: DbSession, boss: ApiClient) -> None:
    later = service.today() + timedelta(days=5)
    _publish(boss, "privacy", later)
    _publish(boss, "privacy", later - timedelta(days=1), en="# What we keep\n\nLess.")
    assert _run(db) == 1
    assert _told(db) == [("rules.privacy", 2, (later - timedelta(days=1)).isoformat())]


def test_many_accounts_are_told_in_parts_and_nobody_twice(
    db: DbSession, boss: ApiClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(telling, "AT_ONCE", 2)
    for number in range(4):
        ApiClient().sign_in(f"091199022{number}")
    _publish(boss, "buyers")
    assert [_run(db) for _ in range(4)] == [2, 2, 1, 0]
    people = db.scalars(select(Notification.user_id).where(Notification.template == "rules.buyers"))
    assert sorted(people) == sorted(db.scalars(select(User.id)))


def test_an_account_that_is_just_being_made_waits_for_the_next_run(
    db: DbSession, boss: ApiClient
) -> None:
    """Its id is given before its row can be seen: a run that went past it would leave it out."""
    _publish(boss, "buyers")
    assert _run(db, 0) == 0
    assert _run(db) == 1
    now = datetime.now(UTC)
    assert first_uuid7_of(now - timedelta(milliseconds=2)) < uuid7()
    assert first_uuid7_of(now + timedelta(seconds=5)) > uuid7()


def test_a_closed_shop_is_still_a_closed_shop(db: DbSession, boss: ApiClient) -> None:
    """Nothing of the application itself is changed by any of this."""
    client, seller_id = start_application(boss, "0911990212", tin="0000000212")
    submit_application(client, seller_id)
    assert client.post(f"/seller/{seller_id}/close").status_code == 200
    db.rollback()
    row = db.get_one(Seller, uuid.UUID(seller_id))
    assert (row.status, row.review_state, row.review_note) == ("closed", "pending", None)
    assert _names(boss, review_state="pending") == []
