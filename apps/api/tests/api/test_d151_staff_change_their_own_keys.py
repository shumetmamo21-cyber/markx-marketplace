"""Staff change their own password and authenticator (D-151).

* From their own page: the password with the old one and a code; the authenticator with the
  password and a code from the old one, and only once a code from the new one was typed.
* By a link that works once, made by another super administrator or, for the only one there
  is, on the server.
* Every other sign-in ends, the person is told, the audit log says it and holds no secret,
  and wrong tries are limited as at the staff sign-in.

Every test here fails on the code before D-151, which has none of it.
"""

from __future__ import annotations

import io
import json
import re
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import parse_qs, unquote, urlparse

import pyotp
import pytest
from sqlalchemy import select, text, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session as DbSession

from markx.accounts.models import Session, SignInMethod, StaffKeySetup, StaffMember, User
from markx.accounts.permissions import StaffRole
from markx.audit.models import AuditLog
from markx.core.security import decrypt_text
from markx.notifications import email_texts, texts
from markx.notifications.models import Notification
from markx.ops import retention
from markx.teams import staff_authenticator, staff_keys
from tests.conftest import ApiClient, error_code
from tests.factories import STAFF_PASSWORD, make_staff

PHONE, OTHER, BOSS = "0911990151", "0911990152", "0911990153"
NEW_PASSWORD = "a-new-staff-password-2027"
MINE = "/admin/my-sign-in"
LINK = "/me/staff-authenticator"


def code(secret: str, steps: int = 0) -> str:
    return str(pyotp.TOTP(secret).at(int(time.time()) + 30 * steps))


def _later(db: DbSession) -> None:
    """Half a minute goes by: the code that was used last is an old one."""
    db.rollback()
    db.execute(update(StaffMember).values(totp_last_step=None))
    db.commit()


def _enter(phone: str, secret: str, password: str = STAFF_PASSWORD) -> ApiClient:
    client = ApiClient()
    answer = client.post(
        "/auth/staff/sign-in",
        json={"phone": phone, "password": password, "totp_code": code(secret)},
    )
    assert answer.status_code == 200, answer.text
    return client


def _staff(
    db: DbSession, phone: str = PHONE, role: StaffRole = StaffRole.SUPPORT
) -> tuple[ApiClient, str]:
    secret = make_staff(db, phone, role)
    client = _enter(phone, secret)
    _later(db)
    return client, secret


def _told(db: DbSession, phone: str) -> list[str]:
    db.rollback()
    return list(
        db.scalars(
            select(Notification.template)
            .join(User, User.id == Notification.user_id)
            .where(Notification.channel == "in_app", User.phone.like(f"%{phone[1:]}"))
            .order_by(Notification.created_at, Notification.id)
        )
    )


def _logged(db: DbSession) -> list[tuple[str, Any]]:
    db.rollback()
    rows = db.execute(
        select(AuditLog.action, AuditLog.after)
        .where(
            AuditLog.target_type == "staff_member",
            AuditLog.action.not_in(["staff.sign_in", "staff.create", "staff.sign_in_failed"]),
        )
        .order_by(AuditLog.id)
    )
    return [(row.action, row.after) for row in rows]


def _begin(
    client: ApiClient, secret: str, password: str = STAFF_PASSWORD, used: str | None = None
) -> Any:
    return client.post(
        f"{MINE}/authenticator",
        json={"password": password, "totp_code": used or code(secret)},
    )


def _password(client: ApiClient, secret: str, **more: str) -> Any:
    body = {"password": STAFF_PASSWORD, "totp_code": code(secret), "new_password": NEW_PASSWORD}
    return client.post(f"{MINE}/password", json={**body, **more})


# == a new password =============================================================================


@pytest.mark.parametrize("role", list(StaffRole))
def test_every_member_of_staff_changes_the_own_password_and_every_other_sign_in_ends(
    db: DbSession, role: StaffRole
) -> None:
    here, secret = _staff(db, role=role)
    elsewhere = _enter(PHONE, secret)
    ordinary = ApiClient()
    ordinary.sign_in(PHONE)
    somebody_else, _ = _staff(db, OTHER)
    _later(db)

    changed = _password(here, secret)
    assert changed.status_code == 200, changed.text
    assert here.get("/me").status_code == 200
    assert (elsewhere.get("/me").status_code, ordinary.get("/me").status_code) == (401, 401)
    assert somebody_else.get("/me").status_code == 200
    # Told, and written down without a secret.
    assert _told(db, PHONE)[-1] == "auth.staff_password_changed"
    assert _logged(db) == [("staff.password_changed", None)]
    # The new one signs in, the old one does not.
    _later(db)
    old = ApiClient().post(
        "/auth/staff/sign-in",
        json={"phone": PHONE, "password": STAFF_PASSWORD, "totp_code": code(secret)},
    )
    assert error_code(old) == "staff_credentials_invalid"
    _enter(PHONE, secret, NEW_PASSWORD)


def test_a_new_password_needs_the_old_one_and_a_fresh_code(db: DbSession) -> None:
    here, secret = _staff(db)
    wrong = {"password": "not-the-password-1"}, {"totp_code": "000000"}
    for one in wrong:
        refused = _password(here, secret, **one)
        assert (refused.status_code, error_code(refused)) == (401, "staff_credentials_invalid")
    # What is wrong with the new one is said first, and uses up no code and no try.
    short = _password(here, secret, new_password="elevenchars")
    assert (short.status_code, error_code(short)) == (422, "password_too_short")
    same = _password(here, secret, new_password=STAFF_PASSWORD)
    assert (same.status_code, error_code(same)) == (422, "staff_password_same")
    db.rollback()
    assert db.scalars(select(StaffMember.failed_logins)).one() == 2
    # The very same code, also when the half minute ends between two of these calls.
    used = code(secret)
    assert _password(here, secret, totp_code=used).status_code == 200
    # That code is used up, for this and for a new authenticator.
    third = "a-third-staff-password"
    again = _password(here, secret, password=NEW_PASSWORD, new_password=third, totp_code=used)
    assert error_code(again) == "staff_credentials_invalid"
    assert error_code(_begin(here, secret, NEW_PASSWORD, used)) == "staff_credentials_invalid"
    assert here.get("/me").status_code == 200  # a wrong try ends nobody's sign-in


def test_an_answer_that_was_lost_is_given_again_and_changes_nothing_twice(db: DbSession) -> None:
    here, secret = _staff(db)
    used = code(secret)
    assert _password(here, secret, totp_code=used).status_code == 200
    assert _password(here, secret, totp_code=used).status_code == 200  # the same, sent once more
    begun = _begin(here, secret, NEW_PASSWORD, used)
    assert error_code(begun) == "staff_credentials_invalid"
    _later(db)
    new = _begin(here, secret, NEW_PASSWORD).json()["totp_secret"]
    body = {"totp_code": code(new)}
    for _ in range(2):
        assert here.post(f"{MINE}/authenticator/confirm", json=body).status_code == 200
    assert [action for action, _ in _logged(db)] == [
        "staff.password_changed", "staff.authenticator_begun", "staff.authenticator_changed"]  # fmt: skip


def test_wrong_tries_are_limited_as_at_the_staff_sign_in(db: DbSession) -> None:
    here, secret = _staff(db)
    for n in range(5):  # auth.staff_failures_before_lock
        call = _password if n % 2 else _begin
        refused = (
            call(here, secret, password="wrong-password-1")
            if call is _password
            else _begin(here, secret, "wrong-password-1")
        )
        assert error_code(refused) == "staff_credentials_invalid"
    for refused in (_password(here, secret), _begin(here, secret)):
        assert (refused.status_code, error_code(refused)) == (429, "staff_locked")
    db.rollback()
    assert (
        db.scalars(select(AuditLog.action).where(AuditLog.action == "staff.sign_in_failed")).all()
        == ["staff.sign_in_failed"] * 5
    )
    db.execute(update(StaffMember).values(locked_until=datetime.now(UTC) - timedelta(seconds=1)))
    db.commit()
    assert _password(here, secret).status_code == 200


def test_nothing_is_answered_past_the_limit_the_lost_answer_neither(db: DbSession) -> None:
    here, secret = _staff(db)
    assert _password(here, secret).status_code == 200
    used = {"totp_code": code(secret)}
    for _ in range(5):
        wrong = _password(here, secret, **used, new_password="not-that-password-either")
        assert error_code(wrong) == "staff_credentials_invalid"
    # The very answer that a lost one would be given again, now that the account is locked.
    refused = _password(here, secret, **used)
    assert (refused.status_code, error_code(refused)) == (429, "staff_locked")


def test_a_new_password_ends_what_was_begun_with_the_old_one(db: DbSession) -> None:
    _, _, person, token = _lost(db)
    begun = person.post(f"{LINK}/begin", json={"token": token, "password": STAFF_PASSWORD})
    # The authenticator was not lost after all: the owner changes the password with it.
    secret = decrypt_text(
        db.scalars(
            select(StaffMember.totp_secret_encrypted)
            .join(User)
            .where(User.phone.like(f"%{PHONE[1:]}"))
        ).one()
        or b""
    )
    owner = _enter(PHONE, secret)
    _later(db)
    assert _password(owner, secret).status_code == 200
    again = ApiClient()
    again.sign_in(PHONE)
    body = {"token": token, "totp_code": code(begun.json()["totp_secret"])}
    refused = again.post(f"{LINK}/confirm", json=body)
    assert (refused.status_code, error_code(refused)) == (409, "authenticator_link_ended")
    assert owner.get("/me").status_code == 200
    _later(db)
    # And a new key on its way, on the page itself.
    begun = _begin(owner, secret, NEW_PASSWORD)
    _later(db)
    third = _password(owner, secret, password=NEW_PASSWORD, new_password="a-third-staff-password")
    assert third.status_code == 200, third.text
    late = owner.post(
        f"{MINE}/authenticator/confirm", json={"totp_code": code(begun.json()["totp_secret"])}
    )
    assert error_code(late) == "authenticator_setup_ended"


# == a new authenticator ===========================================================================


def test_the_old_authenticator_works_until_a_code_from_the_new_one_was_typed(
    db: DbSession,
) -> None:
    here, secret = _staff(db)
    elsewhere = _enter(PHONE, secret)
    _later(db)
    begun = _begin(here, secret)
    assert begun.status_code == 201, begun.text
    assert begun.headers["cache-control"] == "no-store"
    new = begun.json()["totp_secret"]
    assert new != secret
    uri = urlparse(begun.json()["provisioning_uri"])
    assert (uri.scheme, uri.netloc) == ("otpauth", "totp")
    assert parse_qs(uri.query)["secret"] == [new]
    # The day tells the new entry in the app from the old one.
    assert unquote(uri.path).endswith(f"+251{PHONE[1:]} {datetime.now(UTC):%Y-%m-%d}")
    # Until then: the old one signs in, nobody was told, nobody is signed out.
    _later(db)
    _enter(PHONE, secret)
    wrong = here.post(f"{MINE}/authenticator/confirm", json={"totp_code": code(secret)})
    assert (wrong.status_code, error_code(wrong)) == (422, "staff_code_invalid")
    assert elsewhere.get("/me").status_code == 200
    assert "auth.staff_authenticator_changed" not in _told(db, PHONE)

    done = here.post(f"{MINE}/authenticator/confirm", json={"totp_code": code(new)})
    assert done.status_code == 200, done.text
    assert (here.get("/me").status_code, elsewhere.get("/me").status_code) == (200, 401)
    assert _told(db, PHONE)[-1] == "auth.staff_authenticator_changed"
    _later(db)
    old = ApiClient().post(
        "/auth/staff/sign-in",
        json={"phone": PHONE, "password": STAFF_PASSWORD, "totp_code": code(secret)},
    )
    assert error_code(old) == "staff_credentials_invalid"
    _enter(PHONE, new)
    # The key stands nowhere in the clear, and nowhere at all once it is used.
    assert _logged(db) == [
        ("staff.authenticator_begun", None), ("staff.authenticator_changed", {"by": "own"})]  # fmt: skip
    row = db.scalars(select(StaffKeySetup)).one()
    assert (row.ended, row.totp_secret_encrypted) == ("used", None)
    everything = json.dumps(
        [dict(r._mapping) for r in db.execute(text("select * from audit_log"))]
        + [dict(r._mapping) for r in db.execute(text("select * from outbox"))]
        + [dict(r._mapping) for r in db.execute(text("select * from notifications"))],
        default=str,
    )
    assert new not in everything
    assert secret not in everything


def test_the_code_that_proved_the_new_one_is_not_taken_a_second_time(db: DbSession) -> None:
    here, secret = _staff(db)
    new = _begin(here, secret).json()["totp_secret"]
    used = code(new)
    assert here.post(f"{MINE}/authenticator/confirm", json={"totp_code": used}).status_code == 200
    again = ApiClient().post(
        "/auth/staff/sign-in",
        json={"phone": PHONE, "password": STAFF_PASSWORD, "totp_code": used},
    )
    assert error_code(again) == "staff_credentials_invalid"


def test_begun_twice_only_the_last_key_counts_and_it_does_not_wait_for_ever(
    db: DbSession,
) -> None:
    here, secret = _staff(db)
    first = _begin(here, secret).json()["totp_secret"]
    _later(db)
    second = _begin(here, secret).json()["totp_secret"]
    confirm = f"{MINE}/authenticator/confirm"
    assert error_code(here.post(confirm, json={"totp_code": code(first)})) == "staff_code_invalid"
    db.rollback()
    db.execute(
        update(StaffKeySetup)
        .where(StaffKeySetup.ended.is_(None))
        .values(expires_at=datetime.now(UTC) - timedelta(seconds=1))
    )
    db.commit()
    late = here.post(confirm, json={"totp_code": code(second)})
    assert (late.status_code, error_code(late)) == (409, "authenticator_setup_ended")
    _later(db)
    _enter(PHONE, secret)


def test_wrong_codes_from_the_new_one_are_limited_and_do_not_close_the_old_way_in(
    db: DbSession,
) -> None:
    here, secret = _staff(db)
    new = _begin(here, secret).json()["totp_secret"]
    confirm = f"{MINE}/authenticator/confirm"
    for _ in range(5):
        assert error_code(here.post(confirm, json={"totp_code": "000000"})) == "staff_code_invalid"
    refused = here.post(confirm, json={"totp_code": code(new)})
    assert (refused.status_code, error_code(refused)) == (429, "rate_limited")
    _later(db)
    _enter(PHONE, secret)


def test_only_staff_and_only_for_themselves(db: DbSession) -> None:
    _staff(db)
    ordinary = ApiClient()
    ordinary.sign_in(PHONE)  # the same person, without the staff step
    calls = [
        ("password", {"password": "x", "totp_code": "123456", "new_password": NEW_PASSWORD}),
        ("authenticator", {"password": "x", "totp_code": "123456"}),
        ("authenticator/confirm", {"totp_code": "123456"}),
    ]
    for path, body in calls:
        refused = ordinary.post(f"{MINE}/{path}", json=body)
        assert (refused.status_code, error_code(refused)) == (403, "staff_only")
        assert ApiClient().post(f"{MINE}/{path}", json=body).status_code == 401
    db.rollback()
    assert db.scalars(select(StaffMember.failed_logins)).one() == 0


# == by a link, for somebody who lost it ===========================================================


def _lost(
    db: DbSession, role: StaffRole = StaffRole.SUPPORT
) -> tuple[ApiClient, str, ApiClient, str]:
    """The super administrator, whom the link is for, that person signed in with Telegram (the
    sign-in that staff begin with), and the token."""
    boss, _ = _staff(db, BOSS, StaffRole.SUPER_ADMIN)
    make_staff(db, PHONE, role)
    staff_id = next(
        one["id"] for one in boss.get("/admin/staff").json() if one["phone_last4"] == PHONE[-4:]
    )
    made = boss.post(f"/admin/staff/{staff_id}/authenticator-link", params={"lang": "en"})
    assert made.status_code == 201, made.text
    assert made.headers["cache-control"] == "no-store"
    link = made.json()["link"]
    assert re.fullmatch(r"http://testserver/en/admin/new-authenticator#[0-9a-f]{64}", link)
    person = ApiClient(ip="203.0.113.77")
    person.sign_in(PHONE)
    return boss, staff_id, person, link.split("#")[1]


def test_the_link_gives_a_new_authenticator_once(db: DbSession) -> None:
    boss, _, person, token = _lost(db)
    assert "auth.staff_authenticator_link" in _told(db, PHONE)
    until = datetime.fromisoformat(
        person.post(f"{LINK}/view", json={"token": token}).json()["expires_at"]
    )
    assert timedelta(hours=23) < until - datetime.now(UTC) <= timedelta(hours=24)
    wrong = person.post(f"{LINK}/begin", json={"token": token, "password": "wrong-password-1"})
    assert (wrong.status_code, error_code(wrong)) == (401, "staff_credentials_invalid")
    early = person.post(f"{LINK}/confirm", json={"token": token, "totp_code": "123456"})
    assert (early.status_code, error_code(early)) == (409, "staff_setup_missing")
    begun = person.post(f"{LINK}/begin", json={"token": token, "password": STAFF_PASSWORD})
    assert begun.status_code == 201, begun.text
    new = begun.json()["totp_secret"]
    body = {"token": token, "totp_code": code(new)}
    elsewhere = ApiClient()
    elsewhere.sign_in(PHONE)
    for _ in range(2):  # and once more, when the answer was lost
        assert person.post(f"{LINK}/confirm", json=body).status_code == 200
    assert (person.get("/me").status_code, elsewhere.get("/me").status_code) == (200, 401)
    # It opened no staff area: they sign in as staff do, with the new one.
    assert person.get("/admin/today").status_code == 403
    _later(db)
    _enter(PHONE, new)
    # Used up, for this person too.
    for path, more in (("view", {}), ("begin", {"password": STAFF_PASSWORD})):
        used = person.post(f"{LINK}/{path}", json={"token": token, **more})
        assert (used.status_code, error_code(used)) == (409, "authenticator_link_ended")
    assert _told(db, PHONE)[-1] == "auth.staff_authenticator_changed"
    actions = _logged(db)
    assert [action for action, _ in actions] == [
        "staff.authenticator_link_made", "staff.authenticator_begun",
        "staff.authenticator_changed"]  # fmt: skip
    assert actions[0][1]["made"] == "in the staff area"
    assert token not in json.dumps(actions)
    assert boss.get("/me").status_code == 200


def test_the_link_opens_nothing_for_anybody_else(db: DbSession) -> None:
    boss, _, person, token = _lost(db)
    stranger = ApiClient()
    stranger.sign_in("0911990199")
    colleague, _ = _staff(db, OTHER)
    calls = [
        ("view", {}), ("begin", {"password": STAFF_PASSWORD}), ("confirm", {"totp_code": "123456"}),
    ]  # fmt: skip
    for client in (stranger, colleague, boss):
        for path, more in calls:
            refused = client.post(f"{LINK}/{path}", json={"token": token, **more})
            assert (refused.status_code, error_code(refused)) == (409, "authenticator_link_ended")
    for path, more in calls:
        assert ApiClient().post(f"{LINK}/{path}", json={"token": token, **more}).status_code == 401
        unknown = person.post(f"{LINK}/{path}", json={"token": "0" * 64, **more})
        assert error_code(unknown) == "authenticator_link_ended"
    # An email address never stands in for Telegram, as at the staff sign-in (D-119).
    db.rollback()
    db.execute(update(Session).values(sign_in_method=SignInMethod.PASSWORD.value))
    db.commit()
    refused = person.post(f"{LINK}/begin", json={"token": token, "password": STAFF_PASSWORD})
    assert (refused.status_code, error_code(refused)) == (403, "staff_telegram_required")


def test_wrong_passwords_with_the_link_are_limited_as_at_the_staff_sign_in(db: DbSession) -> None:
    _, _, person, token = _lost(db)
    for _ in range(5):
        wrong = person.post(f"{LINK}/begin", json={"token": token, "password": "wrong-password-1"})
        assert error_code(wrong) == "staff_credentials_invalid"
    refused = person.post(f"{LINK}/begin", json={"token": token, "password": STAFF_PASSWORD})
    assert (refused.status_code, error_code(refused)) == (429, "staff_locked")


def test_who_may_make_a_link_and_for_whom(db: DbSession) -> None:
    boss, staff_id, person, token = _lost(db)
    path = f"/admin/staff/{staff_id}/authenticator-link"
    for role in StaffRole:
        if role is StaffRole.SUPER_ADMIN:
            continue
        phone = f"09119902{list(StaffRole).index(role):02d}"
        client, _ = _staff(db, phone, role)
        assert (client.post(path).status_code, error_code(client.post(path))) == (
            403, "permission_denied")  # fmt: skip
    mine = next(
        one["id"] for one in boss.get("/admin/staff").json() if one["phone_last4"] == BOSS[-4:]
    )
    own = boss.post(f"/admin/staff/{mine}/authenticator-link")
    assert (own.status_code, error_code(own)) == (409, "own_account")
    # A newer link ends the one before.
    newer = boss.post(path).json()["link"].split("#")[1]
    old = person.post(f"{LINK}/view", json={"token": token})
    assert error_code(old) == "authenticator_link_ended"
    assert person.post(f"{LINK}/view", json={"token": newer}).status_code == 200
    # Whoever is switched off gets none, and one that was made opens nothing.
    off = boss.post(f"/admin/staff/{staff_id}/active", json={"active": False, "reason": "left us"})
    assert off.status_code == 200, off.text
    assert error_code(boss.post(path)) == "staff_switched_off"
    gone = person.post(f"{LINK}/view", json={"token": newer})
    assert error_code(gone) == "authenticator_link_ended"


def test_a_link_ends_with_its_time_and_with_the_right_of_whoever_made_it(db: DbSession) -> None:
    _, _, person, token = _lost(db)
    begun = person.post(f"{LINK}/begin", json={"token": token, "password": STAFF_PASSWORD}).json()
    boss_row = select(StaffMember).join(User).where(User.phone.like(f"%{BOSS[1:]}"))
    db.rollback()
    db.scalars(boss_row).one().role = StaffRole.SUPPORT.value
    db.commit()
    body = {"token": token, "totp_code": code(begun["totp_secret"])}
    refused = person.post(f"{LINK}/confirm", json=body)
    assert (refused.status_code, error_code(refused)) == (409, "authenticator_link_ended")
    # As soon as the right comes back it would stand again, in this test alone: changing a role
    # in the staff area ends the links for good (below).
    db.scalars(boss_row).one().role = StaffRole.SUPER_ADMIN.value
    db.execute(update(StaffKeySetup).values(expires_at=datetime.now(UTC) - timedelta(seconds=1)))
    db.commit()
    assert error_code(person.post(f"{LINK}/confirm", json=body)) == "authenticator_link_ended"


def test_a_link_does_not_come_back_with_the_account_or_the_role(db: DbSession) -> None:
    boss, staff_id, person, token = _lost(db)
    path = f"/admin/staff/{staff_id}"
    for active in (False, True):
        done = boss.post(f"{path}/active", json={"active": active, "reason": "a mistake"})
        assert done.status_code == 200, done.text
    gone = person.post(f"{LINK}/view", json={"token": token})
    assert error_code(gone) == "authenticator_link_ended"
    # Made by somebody who is a super administrator no more, and then is one again.
    helper, _ = _staff(db, OTHER, StaffRole.SUPER_ADMIN)
    token = helper.post(f"{path}/authenticator-link").json()["link"].split("#")[1]
    assert person.post(f"{LINK}/view", json={"token": token}).status_code == 200
    helper_id = next(
        one["id"] for one in boss.get("/admin/staff").json() if one["phone_last4"] == OTHER[-4:]
    )
    for role in ("support", "super_admin"):
        assert boss.post(f"/admin/staff/{helper_id}/role", json={"role": role}).status_code == 200
    gone = person.post(f"{LINK}/view", json={"token": token})
    assert error_code(gone) == "authenticator_link_ended"


@pytest.mark.parametrize("step", ["begin", "confirm"])
def test_a_link_that_is_withdrawn_at_that_very_moment_opens_nothing(
    db: DbSession, step: str
) -> None:
    _, _, person, token = _lost(db)
    begun = person.post(f"{LINK}/begin", json={"token": token, "password": STAFF_PASSWORD}).json()
    body = {
        "begin": {"token": token, "password": STAFF_PASSWORD},
        "confirm": {"token": token, "totp_code": code(begun["totp_secret"])},
    }[step]
    db.rollback()
    maker = db.scalars(select(StaffMember).join(User).where(User.phone.like(f"%{BOSS[1:]}"))).one()
    staff_keys.withdraw(db, maker)  # not finished yet: the role is just being taken away
    with ThreadPoolExecutor(1) as pool:
        asked = pool.submit(person.post, f"{LINK}/{step}", json=body)
        time.sleep(0.5)
        assert not asked.done()  # it waits for that
        db.commit()
        answer = asked.result()
    assert (answer.status_code, error_code(answer)) == (409, "authenticator_link_ended")
    row = db.scalars(select(StaffKeySetup).execution_options(populate_existing=True)).one()
    assert (row.ended, row.totp_secret_encrypted) == ("withdrawn", None)


def test_wrong_codes_with_a_link_do_not_close_the_page(db: DbSession) -> None:
    here, secret = _staff(db)
    new = _begin(here, secret).json()["totp_secret"]
    ordinary = ApiClient()
    ordinary.sign_in(PHONE)
    for _ in range(6):
        ordinary.post(f"{LINK}/confirm", json={"token": "0" * 64, "totp_code": "000000"})
    done = here.post(f"{MINE}/authenticator/confirm", json={"totp_code": code(new)})
    assert done.status_code == 200, done.text


def test_a_key_that_nobody_finished_is_taken_off_by_the_daily_job(db: DbSession) -> None:
    here, secret = _staff(db)
    assert _begin(here, secret).status_code == 201
    now = datetime.now(UTC)
    db.rollback()
    retention.prune(db, now)
    row = db.scalars(select(StaffKeySetup)).one()
    assert (row.ended, row.totp_secret_encrypted is None) == (None, False)
    retention.prune(db, now + timedelta(minutes=16))
    db.commit()
    assert (row.ended, row.totp_secret_encrypted) == ("expired", None)


def test_the_same_code_at_the_same_moment_changes_the_authenticator_once(db: DbSession) -> None:
    _, _, person, token = _lost(db)
    new = person.post(f"{LINK}/begin", json={"token": token, "password": STAFF_PASSWORD}).json()
    body = {"token": token, "totp_code": code(new["totp_secret"])}
    with ThreadPoolExecutor(4) as pool:
        codes = list(
            pool.map(lambda _: person.post(f"{LINK}/confirm", json=body).status_code, range(4))
        )
    assert codes == [200] * 4
    assert [a for a, _ in _logged(db)].count("staff.authenticator_changed") == 1


def test_one_code_makes_one_change_also_when_two_come_at_the_same_moment(db: DbSession) -> None:
    here, secret = _staff(db)
    now = code(secret)
    with ThreadPoolExecutor(4) as pool:
        codes = sorted(
            pool.map(
                lambda n: (
                    _password(
                        here, secret, totp_code=now, new_password=f"{NEW_PASSWORD}-{n}"
                    ).status_code
                ),
                range(4),
            )
        )
    assert codes == [200, 401, 401, 401]


# == the only super administrator, on the server ===================================================


def _on_the_server(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], *typed: str
) -> tuple[int, str]:
    monkeypatch.setattr("sys.stdin", io.StringIO("".join(f"{line}\n" for line in typed)))
    ended = staff_authenticator.main(["--lang", "en"])
    return ended, capsys.readouterr().out


def test_the_command_asks_twice_and_shows_the_link_for_the_only_super_administrator(
    db: DbSession, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    make_staff(db, PHONE, StaffRole.SUPER_ADMIN)
    make_staff(db, OTHER, StaffRole.OPERATIONS)  # no super administrator: nobody can help
    lost = "authenticator"
    for typed in (
        (), ("no",), (lost,), (lost, "no"), (lost, "yes"), (lost, "yes", "0000"),
        (lost, "y", PHONE[-4:]), (lost, "yes", PHONE[-4:]), (lost, "yes", PHONE[-4:], "here"),
        ("yes", PHONE[-4:], "screen"),
    ):  # fmt: skip
        ended, said = _on_the_server(monkeypatch, capsys, *typed)
        assert (ended, "#" in said) == (1, False), typed
        assert f"Staff Person, the number that ends in {PHONE[-4:]}" in said
    assert _logged(db) == []

    ended, said = _on_the_server(monkeypatch, capsys, lost, "yes", PHONE[-4:], "screen")
    assert ended == 0
    link = said.strip().splitlines()[-1]
    assert re.fullmatch(r"http://testserver/en/admin/new-authenticator#[0-9a-f]{64}", link)
    ((action, after),) = _logged(db)
    assert (action, after["made"]) == ("staff.authenticator_link_made", "on the server")
    assert link.split("#")[1] not in json.dumps(after)
    assert _told(db, PHONE) == ["auth.staff_authenticator_link"]
    # It works like any other.
    person = ApiClient()
    person.sign_in(PHONE)
    token = link.split("#")[1]
    begun = person.post(f"{LINK}/begin", json={"token": token, "password": STAFF_PASSWORD}).json()
    body = {"token": token, "totp_code": code(begun["totp_secret"])}
    assert person.post(f"{LINK}/confirm", json=body).status_code == 200
    _later(db)
    _enter(PHONE, begun["totp_secret"])


def test_the_second_question_is_never_answered_by_nothing(
    db: DbSession, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    make_staff(db, PHONE, StaffRole.SUPER_ADMIN)
    # An account that is known by its email address and has no number.
    db.execute(
        update(User).values(
            phone=None,
            email="almaz@example.com",
            password_hash="x",
            password_changed_at=datetime.now(UTC),
        )
    )
    db.commit()
    for typed in (("authenticator", "yes", ""), ("authenticator", "yes", "almaz", "screen")):
        ended, said = _on_the_server(monkeypatch, capsys, *typed)
        assert (ended, "#" in said) == (1, False)
        assert "the email address almaz@example.com" in said
    ended, said = _on_the_server(
        monkeypatch, capsys, "authenticator", "yes", "almaz@example.com", "screen"
    )
    assert (ended, "#" in said) == (0, True)


def test_the_command_makes_none_when_another_super_administrator_can(
    db: DbSession, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    for phone in (PHONE, OTHER):
        make_staff(db, phone, StaffRole.SUPER_ADMIN)
    ended, said = _on_the_server(monkeypatch, capsys, "authenticator", "yes", PHONE[-4:], "screen")
    assert (ended, "Staff Person" in said) == (1, False)
    assert "another one makes the link in the staff area" in said


# == the database, and the words ===================================================================


def test_the_database_keeps_one_open_and_no_secret_of_an_ended_one(db: DbSession) -> None:
    here, secret = _staff(db)
    assert _begin(here, secret).status_code == 201
    db.rollback()
    for wrong, rule in (
        ("update staff_key_setups set ended = 'used', ended_at = now()", "no_secret_once_ended"),
        ("update staff_key_setups set kind = 'link'", "token_of_a_link"),
        ("insert into staff_key_setups (id, staff_id, kind, expires_at)"
         " select gen_random_uuid(), staff_id, 'own', now() from staff_key_setups",
         "uq_staff_key_setups_open"),
    ):  # fmt: skip
        with pytest.raises(IntegrityError, match=rule):
            db.execute(text(wrong))
        db.rollback()


def test_what_the_person_is_told_names_nobody_and_says_what_to_do() -> None:
    for template in ("password_changed", "authenticator_changed", "authenticator_link"):
        words = texts.TELEGRAM_TEXTS[f"auth.staff_{template}"]
        assert "at once" in words["en"] or "do not use a link" in words["en"]
        assert "እርስዎ ካል" in words["am"]
        assert "{" not in words["en"] + words["am"]
        sent = email_texts.notice_email(
            to="a@example.com", language="am", template=f"auth.staff_{template}",
            contact="support@markx.example", origin="https://markx.example",
        )  # fmt: skip
        assert "new-authenticator" not in sent.text + sent.html


def test_the_times_that_are_the_founders_to_change() -> None:
    assert timedelta(minutes=15) == staff_keys.SETUP_WORKS
    assert timedelta(hours=24) == staff_keys.LINK_WORKS
