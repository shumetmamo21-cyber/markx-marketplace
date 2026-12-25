"""D-158: somebody of the staff who forgot the staff password, or lost both keys, comes back:
by the link of D-151, which says what was lost. The only super administrator gets one from the
command on the server, also through a pipe, and straight to their own Telegram.

Every test here fails on the code before D-158, but for the last about the authenticator."""

from __future__ import annotations

import io
import json
import os
import re
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from sqlalchemy import select, text, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session as DbSession

from markx.accounts.models import StaffKeySetup, StaffMember, User
from markx.accounts.permissions import StaffRole
from markx.core.config import get_config
from markx.core.security import verify_password
from markx.notifications import texts
from markx.notifications.models import Notification, Outbox
from markx.notifications.push import PushErrorCode, PushSendError, read_dev_push_outbox
from markx.teams import staff_authenticator, staff_keys
from tests.api.test_d151_staff_change_their_own_keys import (
    BOSS,
    LINK,
    NEW_PASSWORD,
    OTHER,
    PHONE,
    _enter,
    _later,
    _logged,
    _staff,
    _told,
    code,
)
from tests.conftest import API_DIR, ApiClient, error_code
from tests.factories import STAFF_PASSWORD, make_staff

ENDED = (409, "authenticator_link_ended")
WRONG = (401, "staff_credentials_invalid")


def _said(answer: Any) -> tuple[int, str]:
    return answer.status_code, error_code(answer)


def _lost(db: DbSession, lost: str) -> tuple[ApiClient, str, str, ApiClient, str]:
    """The super administrator, whom it is for, their authenticator's secret, that person signed
    in with Telegram, and the link's token."""
    boss, _ = _staff(db, BOSS, StaffRole.SUPER_ADMIN)
    secret = make_staff(db, PHONE, StaffRole.SUPPORT)
    staff_id = next(
        one["id"] for one in boss.get("/admin/staff").json() if one["phone_last4"] == PHONE[-4:]
    )
    made = boss.post(
        f"/admin/staff/{staff_id}/authenticator-link",
        json={"lost": lost, "spoken": lost == "both"},
    )
    assert made.status_code == 201, made.text
    person = ApiClient(ip="203.0.113.78")
    person.sign_in(PHONE)
    token = made.json()["link"].split("#")[1]
    seen = person.post(f"{LINK}/view", json={"token": token}).json()
    assert seen["lost"] == lost
    return boss, staff_id, secret, person, token


def _password(person: ApiClient, token: str, totp: str, new: str = NEW_PASSWORD) -> Any:
    return person.post(
        f"{LINK}/password", json={"token": token, "totp_code": totp, "new_password": new}
    )


def _row(db: DbSession, phone: str = PHONE) -> StaffMember:
    db.rollback()
    return db.scalars(
        select(StaffMember)
        .join(User)
        .where(User.phone.like(f"%{phone[1:]}"))
        .execution_options(populate_existing=True)
    ).one()


# == the password ==================================================================================


def test_who_forgot_the_password_gives_a_code_and_a_new_one(db: DbSession) -> None:
    _, _, secret, person, token = _lost(db, "password")
    elsewhere = ApiClient()
    elsewhere.sign_in(PHONE)
    short = _password(person, token, code(secret), "short")
    assert _said(short) == (422, "password_too_short")
    assert _said(_password(person, token, "000000")) == WRONG
    now = code(secret)
    for _ in range(2):  # and once more, when the answer was lost
        done = _password(person, token, now)
        assert done.status_code == 200, done.text
    assert (person.get("/me").status_code, elsewhere.get("/me").status_code) == (200, 401)
    # It opened no staff area: they sign in as staff do, with the old authenticator.
    assert person.get("/admin/today").status_code == 403
    _later(db)
    _enter(PHONE, secret, NEW_PASSWORD)
    old = ApiClient().post(
        "/auth/staff/sign-in",
        json={"phone": PHONE, "password": STAFF_PASSWORD, "totp_code": code(secret)},
    )
    assert _said(old) == WRONG
    # Used up.
    _later(db)
    assert _said(_password(person, token, code(secret), "another-password-9")) == ENDED
    assert _said(person.post(f"{LINK}/view", json={"token": token})) == ENDED
    told = _told(db, PHONE)
    assert told[-1] == "auth.staff_password_changed"
    assert "auth.staff_authenticator_link" in told
    actions = _logged(db)
    assert [action for action, _ in actions] == [
        "staff.authenticator_link_made", "staff.password_changed"]  # fmt: skip
    assert (actions[0][1]["lost"], actions[1][1]) == ("password", {"by": "link"})
    said = json.dumps(actions)
    assert not any(secret_ in said for secret_ in (token, secret, NEW_PASSWORD))


def test_a_code_that_was_used_does_not_stand_for_a_password(db: DbSession) -> None:
    _, _, secret, person, token = _lost(db, "password")
    now = code(secret)
    _enter(PHONE, secret)  # the very code that somebody has just seen typed
    assert _said(_password(person, token, now)) == WRONG
    assert verify_password(_row(db).password_hash, STAFF_PASSWORD)


def test_wrong_codes_for_a_new_password_are_limited_as_at_the_staff_sign_in(db: DbSession) -> None:
    _, _, secret, person, token = _lost(db, "password")
    for _ in range(5):
        assert _said(_password(person, token, "000000")) == WRONG
    assert _said(_password(person, token, code(secret))) == (429, "staff_locked")
    assert verify_password(_row(db).password_hash, STAFF_PASSWORD)


def test_a_call_that_is_refused_makes_no_password(
    db: DbSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Making one is work on purpose: it is done for a right code, and for nothing else."""
    _, _, secret, person, token = _lost(db, "password")
    buyer = ApiClient()
    buyer.sign_in("0911990199")
    made: list[str] = []
    real = staff_keys.hash_password
    monkeypatch.setattr(staff_keys, "hash_password", lambda new: made.append(new) or real(new))
    body = {"totp_code": "000000", "new_password": NEW_PASSWORD}
    for path in ("password", "confirm"):
        assert _said(buyer.post(f"{LINK}/{path}", json={"token": "0" * 64, **body})) == ENDED
        assert _said(buyer.post(f"{LINK}/{path}", json={"token": token, **body})) == ENDED
    assert _said(_password(person, token, "000000")) == WRONG
    assert made == []
    assert _password(person, token, code(secret)).status_code == 200
    assert made == [NEW_PASSWORD]


# == both ==========================================================================================


def test_who_lost_both_sets_up_both_at_once(db: DbSession) -> None:
    _, _, secret, person, token = _lost(db, "both")
    elsewhere = ApiClient()
    elsewhere.sign_in(PHONE)
    begun = person.post(f"{LINK}/begin", json={"token": token})
    assert begun.status_code == 201, begun.text
    new = begun.json()["totp_secret"]
    path, now = f"{LINK}/confirm", {"token": token, "totp_code": code(new)}
    # Nothing counts before both are there: the old keys work until then.
    assert _said(person.post(path, json=now)) == (422, "password_too_short")
    short = person.post(path, json={**now, "new_password": "short"})
    assert _said(short) == (422, "password_too_short")
    wrong = person.post(path, json={**now, "totp_code": "000000", "new_password": NEW_PASSWORD})
    assert _said(wrong) == (422, "staff_code_invalid")
    assert verify_password(_row(db).password_hash, STAFF_PASSWORD)
    _enter(PHONE, secret)
    _later(db)
    person.sign_in(PHONE)
    for _ in range(2):  # and once more, when the answer was lost
        done = person.post(path, json={**now, "new_password": NEW_PASSWORD})
        assert done.status_code == 200, done.text
    other = person.post(path, json={**now, "new_password": "another-password-9"})
    assert _said(other) == ENDED
    assert elsewhere.get("/me").status_code == 401
    _later(db)
    _enter(PHONE, new, NEW_PASSWORD)
    _later(db)
    for password, key in ((STAFF_PASSWORD, new), (NEW_PASSWORD, secret)):
        old = ApiClient().post(
            "/auth/staff/sign-in",
            json={"phone": PHONE, "password": password, "totp_code": code(key)},
        )
        assert _said(old) == WRONG
    assert sorted(_told(db, PHONE)[-2:]) == [
        "auth.staff_authenticator_changed", "auth.staff_password_changed"]  # fmt: skip
    actions = [action for action, _ in _logged(db)]
    assert actions == [
        "staff.authenticator_link_made", "staff.authenticator_begun",
        "staff.authenticator_changed", "staff.password_changed",
    ]  # fmt: skip
    after = _logged(db)[0][1]
    assert (after["lost"], after["spoken"]) == ("both", True)


def test_for_both_the_super_administrator_first_says_that_they_have_spoken(db: DbSession) -> None:
    boss, staff_id, _, person, token = _lost(db, "password")
    path = f"/admin/staff/{staff_id}/authenticator-link"
    for body in ({"lost": "both"}, {"lost": "both", "spoken": False}):
        assert _said(boss.post(path, json=body)) == (422, "staff_speak_first")
    # Nothing was made, and the link before still stands.
    assert person.post(f"{LINK}/view", json={"token": token}).status_code == 200
    assert boss.post(path, json={"lost": "everything"}).status_code == 422
    assert boss.post(path, json={"lost": "both", "spoken": True}).status_code == 201


# == a link does what it was made for, and nothing else ============================================


@pytest.mark.parametrize("lost", staff_keys.LOST)
def test_a_link_opens_only_what_was_lost(db: DbSession, lost: str) -> None:
    _, _, secret, person, token = _lost(db, lost)
    if lost != "password":
        assert _said(_password(person, token, code(secret))) == ENDED
    if lost == "password":
        for body in ({}, {"password": STAFF_PASSWORD}):
            begun = person.post(f"{LINK}/begin", json={"token": token, **body})
            assert _said(begun) == ENDED
        asked = {"token": token, "totp_code": code(secret), "new_password": NEW_PASSWORD}
        assert person.post(f"{LINK}/confirm", json=asked).status_code == 409
    if lost == "authenticator":
        # Without the password there is no way round it.
        assert _said(person.post(f"{LINK}/begin", json={"token": token})) == WRONG
    assert verify_password(_row(db).password_hash, STAFF_PASSWORD)


@pytest.mark.parametrize("lost", ["password", "both"])
def test_it_opens_nothing_for_anybody_else_nor_after_its_end(db: DbSession, lost: str) -> None:
    boss, staff_id, secret, person, token = _lost(db, lost)
    stranger = ApiClient()
    stranger.sign_in("0911990199")
    colleague, _ = _staff(db, OTHER)
    calls: list[tuple[str, dict[str, str]]] = [
        ("view", {}), ("begin", {}),
        ("password", {"totp_code": code(secret), "new_password": NEW_PASSWORD}),
        ("confirm", {"totp_code": code(secret), "new_password": NEW_PASSWORD}),
    ]  # fmt: skip
    for client in (stranger, colleague, boss):
        for path, more in calls:
            assert _said(client.post(f"{LINK}/{path}", json={"token": token, **more})) == ENDED
    for path, more in calls:
        assert ApiClient().post(f"{LINK}/{path}", json={"token": token, **more}).status_code == 401
    # Switched off and on again: it does not come back.
    for active in (False, True):
        boss.post(f"/admin/staff/{staff_id}/active", json={"active": active, "reason": "mistake"})
    for path, more in calls:
        assert _said(person.post(f"{LINK}/{path}", json={"token": token, **more})) == ENDED
    assert verify_password(_row(db).password_hash, STAFF_PASSWORD)


def test_a_link_for_a_password_ends_with_its_time(db: DbSession) -> None:
    _, _, secret, person, token = _lost(db, "password")
    db.rollback()
    db.execute(update(StaffKeySetup).values(expires_at=datetime.now(UTC) - timedelta(seconds=1)))
    db.commit()
    assert _said(_password(person, token, code(secret))) == ENDED


def test_one_code_makes_one_new_password_also_when_several_come_at_once(db: DbSession) -> None:
    _, _, secret, person, token = _lost(db, "password")
    now = code(secret)
    with ThreadPoolExecutor(4) as pool:
        answers = sorted(
            pool.map(
                lambda n: _password(person, token, now, f"{NEW_PASSWORD}-{n}").status_code, range(4)
            )
        )
    assert answers == [200, 409, 409, 409]
    assert [action for action, _ in _logged(db)].count("staff.password_changed") == 1


def test_the_database_knows_what_a_link_may_hold(db: DbSession) -> None:
    _lost(db, "password")
    db.rollback()
    for wrong, rule in (
        ("update staff_key_setups set lost = 'phone'", "lost_allowed"),
        ("update staff_key_setups set totp_secret_encrypted = 'x'", "no_new_key_for_a_password"),
        ("update staff_key_setups set kind = 'own', token_hash = null", "lost_only_by_a_link"),
    ):
        with pytest.raises(IntegrityError, match=rule):
            db.execute(text(wrong))
        db.rollback()


# == the only super administrator, on the server ===================================================


def _on_the_server(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], *typed: str
) -> tuple[int, str]:
    monkeypatch.setattr("sys.stdin", io.StringIO("".join(f"{line}\n" for line in typed)))
    ended = staff_authenticator.main(["--lang", "en"])
    return ended, capsys.readouterr().out


def _with_telegram(db: DbSession, telegram_id: int = 7_158_000_001) -> None:
    db.execute(
        update(User)
        .where(User.phone.like(f"%{PHONE[1:]}"))
        .values(telegram_id=telegram_id, bound_telegram_id=telegram_id,
                telegram_linked_at=datetime.now(UTC), language="en")
    )  # fmt: skip
    db.commit()


def _token_in(link: str) -> str:
    match = re.fullmatch(r"http://testserver/en/admin/new-authenticator#([0-9a-f]{64})", link)
    assert match, link
    return match.group(1)


@pytest.mark.parametrize("lost", ["password", "both"])
def test_the_command_asks_what_was_lost(
    db: DbSession, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], lost: str
) -> None:
    secret = make_staff(db, PHONE, StaffRole.SUPER_ADMIN)
    spoken = ("spoken",) if lost == "both" else ()
    if lost == "both":  # that they have spoken with the person is asked first
        for answer in ("", "yes", "no"):
            ended, said = _on_the_server(
                monkeypatch, capsys, "both", answer, "yes", PHONE[-4:], "screen"
            )
            assert (ended, "#" in said, "Speak with them first" in said) == (1, False, True)
        assert _logged(db) == []
    ended, said = _on_the_server(
        monkeypatch, capsys, lost, *spoken, "yes", PHONE[-4:], "screen"
    )  # fmt: skip
    assert ended == 0, said
    token = _token_in(said.strip().splitlines()[-1])
    after = _logged(db)[0][1]
    assert (after["lost"], after["given"], after["made"]) == (lost, "screen", "on the server")
    person = ApiClient()
    person.sign_in(PHONE)
    if lost == "password":
        assert _password(person, token, code(secret)).status_code == 200
        new = secret
    else:
        new = person.post(f"{LINK}/begin", json={"token": token}).json()["totp_secret"]
        body = {"token": token, "totp_code": code(new), "new_password": NEW_PASSWORD}
        assert person.post(f"{LINK}/confirm", json=body).status_code == 200
    _later(db)
    _enter(PHONE, new, NEW_PASSWORD)


def test_the_link_goes_straight_to_the_persons_own_telegram_and_stands_nowhere_else(
    db: DbSession, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    secret = make_staff(db, PHONE, StaffRole.SUPER_ADMIN)
    # Nobody can be written to before Telegram is connected: it is not offered.
    ended, said = _on_the_server(monkeypatch, capsys, "password", "yes", PHONE[-4:], "telegram")
    assert (ended, "cannot write to this person" in said) == (1, True)
    assert _logged(db) == []

    _with_telegram(db)
    ended, said = _on_the_server(monkeypatch, capsys, "password", "yes", PHONE[-4:], "telegram")
    assert ended == 0, said
    [message] = [one for one in read_dev_push_outbox() if one["telegram_id"] == 7_158_000_001]
    [[press]] = message["reply_markup"]["inline_keyboard"]
    token = _token_in(press["url"])
    assert "#" not in said
    assert token not in said
    # The words name nobody and hold no address; how long it works is what the code says.
    words = texts.render_telegram(message["template"], message["params"], "en")
    assert "http" not in words
    assert f"{staff_keys.LINK_WORKS // timedelta(hours=1)} hours" in words
    # Nor does it stand in the database or the record of actions.
    db.rollback()
    kept = [
        json.dumps(row.payload) for row in db.scalars(select(Outbox))
    ] + [json.dumps(row.params) for row in db.scalars(select(Notification))]  # fmt: skip
    assert not any(token in one for one in kept)
    assert _logged(db)[0][1]["given"] == "telegram"
    person = ApiClient()
    person.sign_in(PHONE)
    assert _password(person, token, code(secret)).status_code == 200


def test_a_link_that_telegram_did_not_take_opens_nothing(
    db: DbSession, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    make_staff(db, PHONE, StaffRole.SUPER_ADMIN)
    _with_telegram(db)
    seen: list[str] = []

    class Broken:
        def send(self, *, reply_markup: dict[str, Any], **_: Any) -> None:
            seen.append(reply_markup["inline_keyboard"][0][0]["url"])
            raise PushSendError(PushErrorCode.TIMEOUT)

    monkeypatch.setattr(staff_authenticator, "get_push_sender", Broken)
    ended, said = _on_the_server(monkeypatch, capsys, "password", "yes", PHONE[-4:], "telegram")
    assert (ended, "opens nothing any more" in said, "#" in said) == (1, True, False)
    person = ApiClient()
    person.sign_in(PHONE)
    token = _token_in(seen[0])
    assert _said(person.post(f"{LINK}/view", json={"token": token})) == ENDED
    assert [action for action, _ in _logged(db)] == [
        "staff.authenticator_link_made", "staff.authenticator_link_not_sent"]  # fmt: skip


def test_the_link_is_withdrawn_before_anything_is_said_of_it(
    db: DbSession, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Whoever read the pipe has gone when Telegram's refusal comes."""
    make_staff(db, PHONE, StaffRole.SUPER_ADMIN)
    _with_telegram(db)

    class Broken:
        def send(self, **_: Any) -> None:
            monkeypatch.setattr(staff_authenticator, "_say", self.gone)
            raise PushSendError(PushErrorCode.TIMEOUT)

        def gone(self, _: str) -> None:
            raise BrokenPipeError

    monkeypatch.setattr(staff_authenticator, "get_push_sender", Broken)
    with pytest.raises(BrokenPipeError):
        _on_the_server(monkeypatch, capsys, "password", "yes", PHONE[-4:], "telegram")
    assert db.scalars(select(StaffKeySetup.ended)).all() == ["withdrawn"]


def test_the_command_works_through_a_pipe_question_by_question(db: DbSession) -> None:
    """As whoever has no terminal uses it: each question is a line that can be read before its
    answer is written."""
    make_staff(db, PHONE, StaffRole.SUPER_ADMIN)
    config = get_config()
    with subprocess.Popen(
        [sys.executable, "-m", "markx.teams.staff_authenticator", "--lang", "en"],
        cwd=API_DIR, text=True, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
        env={**os.environ, "MARKX_DATABASE_URL": config.database_url},
    ) as command:  # fmt: skip
        assert command.stdin is not None
        assert command.stdout is not None
        assert PHONE[-4:] in command.stdout.readline()
        for question, answer in (
            ("What was lost?", "both"), ("Have you spoken", "spoken"),
            ("new authenticator and a new staff password", "yes"),
            ("the last four digits", PHONE[-4:]), ("screen", "screen"),
        ):  # fmt: skip
            assert question in command.stdout.readline()
            command.stdin.write(f"{answer}\n")
            command.stdin.flush()
        assert "works once" in command.stdout.readline()
        _token_in(command.stdout.readline().strip())
        assert command.wait(timeout=20) == 0


def test_answers_that_stop_in_the_middle_are_a_no(
    db: DbSession, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    make_staff(db, PHONE, StaffRole.SUPER_ADMIN)
    answers = ("both", "spoken", "yes", PHONE[-4:], "screen")
    for upto in range(len(answers)):
        ended, said = _on_the_server(monkeypatch, capsys, *answers[:upto])
        assert (ended, "#" in said, "No link was made" in said) == (1, False, True)
    assert db.scalars(select(StaffKeySetup)).all() == []
