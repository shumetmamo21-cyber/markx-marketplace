"""A right password takes no room from anybody else at its address (D-192, 1).

A phone company puts thousands of people behind one address. Until D-192 the sixty tries that an
address has in an hour (P-119-5), and the three hundred of its network (P-119-6), were used up by
people who typed their password rightly. Now only wrong ones count, also when many press in the same
moment, and new accounts and recovery codes have a count of their own.
"""

from __future__ import annotations

import threading
from collections import Counter
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from typing import Any

import pytest
from sqlalchemy.orm import Session as DbSession

from markx.accounts import passwords
from markx.core import security
from markx.core import settings_store as settings
from tests.api.test_d190_signing_in_stays_quick import (
    PASSWORD,
    _account,
    _counted,
    server,  # noqa: F401
)
from tests.conftest import ApiClient, error_code

HERE = "198.51.100.7"
WRONG = "not the right one"
Server = Callable[..., tuple[int, str]]


def _limits(db: DbSession, address: int, network: int = 300) -> None:
    settings.set_setting(db, "auth.password_attempts_per_ip_per_hour", address)
    settings.set_setting(db, "auth.password_attempts_per_network_per_hour", network)
    db.commit()


def _sign_in(ip: str, email: str, password: str = PASSWORD) -> Any:
    return ApiClient(ip=ip).post("/auth/email/sign-in", json={"email": email, "password": password})


def _of_the_place(db: DbSession, whose: str = "password") -> dict[str, int]:
    return {
        name: n
        for name, n in _counted(db).items()
        if name.startswith((f"{whose}:ip:", f"{whose}:net:"))
    }


def test_a_hundred_people_behind_one_address_all_get_in_at_once(
    db: DbSession,
    server: Server,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(security, "WAIT_SECONDS", 90)  # a machine that may be busy
    kept = security.hash_password(PASSWORD)
    for n in range(100):
        _account(db, f"person{n}@example.com", kept)
    together = threading.Barrier(100)

    def sign_in(n: int) -> int:
        together.wait()
        return server(
            "/auth/email/sign-in", {"email": f"person{n}@example.com", "password": PASSWORD}, HERE
        )[0]

    with ThreadPoolExecutor(100) as crowd:
        assert Counter(crowd.map(sign_in, range(100))) == {200: 100}
    # More than the sixty of an hour, and all of that room is still there for whoever mistypes.
    assert _of_the_place(db) == {}
    assert _sign_in(HERE, "person1@example.com", WRONG).status_code == 401


def test_right_ones_use_up_nothing_and_wrong_ones_do(db: DbSession) -> None:
    _limits(db, address=3)
    kept = security.hash_password(PASSWORD)
    for n in range(5):
        _account(db, f"person{n}@example.com", kept)
    for _ in range(2):
        for n in range(5):
            assert _sign_in(HERE, f"person{n}@example.com").status_code == 200
    assert _of_the_place(db) == {}
    for n in range(3):
        wrong = _sign_in(HERE, f"person{n}@example.com", WRONG)
        assert (wrong.status_code, error_code(wrong)) == (401, "email_password_invalid")
    assert set(_of_the_place(db).values()) == {3}
    paused = _sign_in(HERE, "person4@example.com")
    assert (paused.status_code, error_code(paused)) == (429, "password_attempts_paused")
    assert 0 < paused.json()["error"]["details"]["retry_after_seconds"] <= 3601
    # The network has room, and so has everybody at another address of it.
    assert _sign_in("198.51.100.8", "person4@example.com").status_code == 200


def test_what_is_no_address_and_a_name_that_nobody_has_count_as_wrong(db: DbSession) -> None:
    _limits(db, address=2)
    _account(db, "sara@example.com", security.hash_password(PASSWORD))
    assert _sign_in(HERE, "no address", WRONG).status_code == 422
    assert _sign_in(HERE, "nobody@example.com", WRONG).status_code == 401
    assert error_code(_sign_in(HERE, "sara@example.com")) == "password_attempts_paused"


def test_a_try_that_is_not_looked_at_is_neither_right_nor_wrong(db: DbSession) -> None:
    """Five wrong ones pause one email address from here. Whoever presses on meanwhile takes no
    room from the others who share the address."""
    kept = security.hash_password(PASSWORD)
    for name in ("sara", "abebe"):
        _account(db, f"{name}@example.com", kept)
    for _ in range(5):
        assert _sign_in(HERE, "sara@example.com", WRONG).status_code == 401
    for password in (PASSWORD, WRONG, PASSWORD):
        held = _sign_in(HERE, "sara@example.com", password)
        assert error_code(held) == "password_sign_in_paused"
    assert set(_of_the_place(db).values()) == {5}
    assert _sign_in(HERE, "abebe@example.com").status_code == 200


def test_of_many_wrong_ones_in_the_same_moment_only_as_many_are_answered_as_there_is_room(
    db: DbSession,
    server: Server,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(security, "WAIT_SECONDS", 90)
    _limits(db, address=8)
    kept = security.hash_password(PASSWORD)
    for n in range(30):
        _account(db, f"person{n}@example.com", kept)
    together = threading.Barrier(30)

    def sign_in(n: int) -> str:
        together.wait()
        body = {"email": f"person{n}@example.com", "password": WRONG}
        return server("/auth/email/sign-in", body, HERE)[1]

    with ThreadPoolExecutor(30) as crowd:
        said = Counter(crowd.map(sign_in, range(30)))
    assert said == {"email_password_invalid": 8, "password_attempts_paused": 22}


@pytest.mark.parametrize("right", [True, False])
def test_the_last_room_may_go_while_a_password_is_looked_at(
    db: DbSession, monkeypatch: pytest.MonkeyPatch, right: bool
) -> None:
    """Whoever came too late learns nothing: a right one gets the answer of a wrong one, after the
    same work."""
    _limits(db, address=1)
    _account(db, "sara@example.com", security.hash_password(PASSWORD))
    real, runs = passwords.verify_password, []

    def meanwhile(kept: str, password: str) -> bool:
        passwords._count_attempt(db, HERE)  # somebody else's wrong one
        return real(kept, password)

    monkeypatch.setattr(passwords, "verify_password", meanwhile)
    monkeypatch.setattr(
        passwords, "refused_all_the_same", lambda kept, password: runs.append(password)
    )
    late = _sign_in(HERE, "sara@example.com", PASSWORD if right else WRONG)
    assert (late.status_code, error_code(late)) == (429, "password_attempts_paused")
    assert "markx_session" not in late.cookies
    assert runs == ([PASSWORD] if right else [])


def test_new_accounts_and_codes_have_a_count_of_their_own(db: DbSession) -> None:
    _limits(db, address=3)
    _account(db, "sara@example.com", security.hash_password(PASSWORD))
    codes = {"email": "sara@example.com", "code": "1" * 16, "new_password": "another long one"}
    for n in range(2):
        made = {"name": "Abebe", "email": f"new{n}@example.com", "password": PASSWORD}
        assert ApiClient(ip=HERE).post("/auth/email/register", json=made).status_code == 201
    assert ApiClient(ip=HERE).post("/auth/email/recover", json=codes).status_code == 400
    assert set(_of_the_place(db, "account").values()) == {3}
    # Together they have three an hour, as signing in has: right or wrong, as before.
    more = {"name": "Abebe", "email": "new9@example.com", "password": PASSWORD}
    for path, body in (("register", more), ("recover", codes)):
        paused = ApiClient(ip=HERE).post(f"/auth/email/{path}", json=body)
        assert (paused.status_code, error_code(paused)) == (429, "password_attempts_paused")
    # And whoever signs in here has all of theirs.
    assert _of_the_place(db) == {}
    for _ in range(3):
        assert _sign_in(HERE, "new0@example.com").status_code == 200
    assert _sign_in(HERE, "new0@example.com", WRONG).status_code == 401


def test_a_browser_that_is_known_is_held_to_its_own_and_not_to_the_others(db: DbSession) -> None:
    """As since D-119: it is never stopped by the address, and its wrong ones count there."""
    _limits(db, address=3)
    kept = security.hash_password(PASSWORD)
    for name in ("sara", "abebe"):
        _account(db, f"{name}@example.com", kept)
    phone = ApiClient(ip=HERE)

    def again(password: str) -> Any:
        return phone.post(
            "/auth/email/sign-in", json={"email": "sara@example.com", "password": password}
        )

    assert again(PASSWORD).status_code == 200
    for _ in range(3):
        _sign_in(HERE, "abebe@example.com", WRONG)
    assert error_code(_sign_in(HERE, "abebe@example.com")) == "password_attempts_paused"
    assert again(WRONG).status_code == 401
    assert again(PASSWORD).status_code == 200
    assert set(_of_the_place(db).values()) == {4}
    held = again(PASSWORD)  # its own fourth of this hour, right or wrong
    assert (held.status_code, error_code(held)) == (429, "password_attempts_paused")
