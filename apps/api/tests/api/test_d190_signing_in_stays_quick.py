"""Signing in stays quick for everybody, also when many do it in the same moment (D-190, 1).

A password is slow and needs much memory on purpose. Until D-190 as many were worked out at the same
time as there were requests: 1.4 GB for fifty people, on a server that gives the API 512 MB, and no
other page answered meanwhile. Now a few at a time are, the others wait without holding anything,
and what waited too long is asked to press again and was no try.

The first tests run the API as a server does, with a port of its own and real requests at once.
"""

from __future__ import annotations

import json
import threading
import time
import urllib.error
import urllib.request
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
import uvicorn
from argon2 import PasswordHasher, extract_parameters
from argon2.low_level import Type
from sqlalchemy import select, text
from sqlalchemy.orm import Session as DbSession

from markx.accounts import passwords
from markx.accounts.models import StaffMember, StaffRole, User
from markx.core import ratelimit, security
from markx.core import settings_store as settings
from markx.core.db import get_engine
from markx.core.ids import uuid7
from markx.core.turns import queue
from markx.main import app
from tests.conftest import ApiClient, error_code
from tests.factories import STAFF_PASSWORD, make_staff, staff_code
from tests.routes import depends_on, writing_routes

PASSWORD = "a long enough password"
# As every password was kept before D-190.
OLD = PasswordHasher(time_cost=3, memory_cost=65_536, parallelism=4)


def _account(db: DbSession, email: str, password_hash: str) -> User:
    user = User(
        id=uuid7(), email=email, password_hash=password_hash, name="Sara", language="en",
        password_changed_at=datetime(2026, 12, 1, tzinfo=UTC),
    )  # fmt: skip
    db.add(user)
    db.commit()
    return user


@pytest.fixture
def at_work(monkeypatch: pytest.MonkeyPatch) -> dict[str, int]:
    """How many passwords are worked out now, and how many were at the most."""
    seen, lock = {"now": 0, "most": 0, "all": 0}, threading.Lock()

    class Counted:
        def __init__(self, real: PasswordHasher) -> None:
            self.real = real

        def __getattr__(self, name: str) -> Any:
            if name not in ("hash", "verify"):
                return getattr(self.real, name)

            def work(*args: Any) -> Any:
                with lock:
                    seen["now"] += 1
                    seen["all"] += 1
                    seen["most"] = max(seen["most"], seen["now"])
                try:
                    return getattr(self.real, name)(*args)
                finally:
                    with lock:
                        seen["now"] -= 1

            return work

    monkeypatch.setattr(security, "_password_hasher", Counted(security._password_hasher))
    return seen


@pytest.fixture
def server(_clean_slate: None) -> Iterator[Callable[..., tuple[int, str]]]:
    """The API with a port of its own, and a way to call it as somebody at an address."""
    running = uvicorn.Server(
        uvicorn.Config(app, host="127.0.0.1", port=0, log_level="error", proxy_headers=False)
    )
    thread = threading.Thread(target=running.run, daemon=True)
    thread.start()
    while not running.started:
        time.sleep(0.01)
    port = running.servers[0].sockets[0].getsockname()[1]

    def call(path: str, body: Any = None, ip: str = "203.0.113.7") -> tuple[int, str]:
        request = urllib.request.Request(
            f"http://127.0.0.1:{port}/api/v1{path}",
            data=None if body is None else json.dumps(body).encode(),
            headers={"Content-Type": "application/json", "X-MarkX-Client": "web",
                     "X-Forwarded-For": ip},
        )  # fmt: skip
        try:
            with urllib.request.urlopen(request, timeout=60) as answer:  # noqa: S310
                return answer.status, answer.read().decode()
        except urllib.error.HTTPError as refused:
            return refused.code, json.loads(refused.read())["error"]["code"]

    yield call
    running.should_exit = True
    thread.join(timeout=20)


def _counted(db: DbSession) -> dict[str, int]:
    db.rollback()
    rows = db.execute(text("select bucket, sum(count) from rate_limit_counters group by bucket"))
    return {row[0]: int(row[1]) for row in rows if int(row[1])}


def _until(true: Callable[[], bool]) -> None:
    ends = time.monotonic() + 20
    while not true():
        assert time.monotonic() < ends, "it never came to that"
        time.sleep(0.01)


# == many in the same moment =====================================================================


def test_fifty_people_sign_in_at_once_and_another_page_answers_meanwhile(
    db: DbSession, server: Callable[..., tuple[int, str]], at_work: dict[str, int]
) -> None:
    kept = security.hash_password(PASSWORD)
    for n in range(50):
        _account(db, f"person{n}@example.com", kept)
    over, pages = threading.Event(), []

    def look() -> None:
        while not over.is_set():
            began = time.perf_counter()
            assert server("/healthz")[0] == 200
            pages.append(time.perf_counter() - began)

    looking = threading.Thread(target=look)
    together = threading.Barrier(50)

    def sign_in(n: int) -> int:
        together.wait()
        body = {"email": f"person{n}@example.com", "password": PASSWORD}
        return server("/auth/email/sign-in", body, f"198.51.{n}.7")[0]

    with ThreadPoolExecutor(50) as crowd:
        answers = crowd.map(sign_in, range(50))
        looking.start()
        # Nobody with the right password is refused because of the others.
        assert list(answers) == [200] * 50
    over.set()
    looking.join()
    # Everybody waited for a turn, and nobody took one more than there are.
    assert at_work["most"] <= security.get_config().password_places
    pages.sort()
    assert len(pages) > 5
    assert pages[-1] < 3, pages  # until D-190 the longest took as long as all of them together


def test_whoever_waits_keeps_no_thread_that_a_page_needs_and_no_connection(
    db: DbSession, server: Callable[..., tuple[int, str]]
) -> None:
    _account(db, "sara@example.com", security.hash_password(PASSWORD))
    before = get_engine().pool.checkedout()  # type: ignore[attr-defined]
    taken = [security._places.acquire() for _ in range(security.get_config().password_places)]
    try:
        with ThreadPoolExecutor(60) as crowd:
            for n in range(60):
                body = {"email": "sara@example.com", "password": PASSWORD}
                crowd.submit(server, "/auth/email/sign-in", body, f"198.51.{n}.7")
            _until(lambda: _waiting_for_a_place() == queue.AT_ONCE)
            time.sleep(0.3)
            # Sixty wait: no more than this many are in hand, and none has a connection.
            assert _waiting_for_a_place() == queue.AT_ONCE
            assert get_engine().pool.checkedout() == before  # type: ignore[attr-defined]
            began = time.perf_counter()
            assert server("/healthz")[0] == 200
            assert server("/auth/methods")[0] == 200
            assert time.perf_counter() - began < 2
            for _ in taken:
                security._places.release()
            taken.clear()
    finally:
        for _ in taken:
            security._places.release()


def _waiting_for_a_place() -> int:
    return len(security._places._cond._waiters)  # type: ignore[attr-defined]


# == who waited too long is asked to press again, and it was no try ================================


@pytest.fixture
def no_place(monkeypatch: pytest.MonkeyPatch) -> Iterator[Callable[[], None]]:
    """Every place is taken, and nobody waits for long. Call it to give them back."""
    monkeypatch.setattr(security, "WAIT_SECONDS", 0.2)
    taken = [security._places.acquire() for _ in range(security.get_config().password_places)]

    def back() -> None:
        while taken:
            taken.pop()
            security._places.release()

    yield back
    back()


@pytest.mark.parametrize("who", ["the right password", "a wrong one", "an unknown address"])
def test_a_wait_that_was_too_long_is_no_try_and_gives_nothing_away(
    db: DbSession, no_place: Callable[[], None], who: str
) -> None:
    kept = PasswordHasher(time_cost=1, memory_cost=47_104, parallelism=1).hash(PASSWORD)
    _account(db, "sara@example.com", kept)
    body = {
        "email": "nobody@example.com" if who == "an unknown address" else "sara@example.com",
        "password": "not the right one" if who == "a wrong one" else PASSWORD,
    }
    visitor = ApiClient()
    for _ in range(8):  # more often than a wrong password may be tried
        refused = visitor.post("/auth/email/sign-in", json=body)
        assert (refused.status_code, error_code(refused)) == (503, "sign_in_busy")
        assert refused.json()["error"]["message"] == (
            "Many people are signing in right now. Please press again."
        )
        assert refused.headers["Retry-After"]
        assert "markx_session" not in visitor.http.cookies
    assert _counted(db) == {}
    no_place()
    again = visitor.post("/auth/email/sign-in", json=body)
    assert again.status_code == (200 if who == "the right password" else 401)
    assert _counted(db)


def test_the_same_for_a_new_account_and_for_staff(
    db: DbSession, no_place: Callable[[], None], monkeypatch: pytest.MonkeyPatch
) -> None:
    made = {"name": "Sara", "email": "sara@example.com", "password": PASSWORD}
    new = ApiClient().post("/auth/email/register", json=made)
    assert (new.status_code, error_code(new)) == (503, "sign_in_busy")
    assert db.scalar(select(User.id).where(User.email == "sara@example.com")) is None
    no_place()
    secret = make_staff(db, "0911000200", StaffRole.SUPER_ADMIN)
    monkeypatch.setattr(security, "_places", threading.BoundedSemaphore(1))
    with security._place():
        sent = {"phone": "0911000200", "password": STAFF_PASSWORD, "totp_code": staff_code(secret)}
        refused = ApiClient().post("/auth/staff/sign-in", json=sent)
    assert (refused.status_code, error_code(refused)) == (503, "sign_in_busy")
    assert _counted(db) == {}
    staff = db.scalars(select(StaffMember)).one()
    assert (staff.failed_logins, staff.totp_last_step) == (0, None)
    # The very same code: it was not used up.
    assert ApiClient().post("/auth/staff/sign-in", json=sent).status_code == 200


def test_who_waits_in_the_queue_is_told_so_before_anything_is_looked_at(
    db: DbSession, server: Callable[..., tuple[int, str]], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(queue, "AT_ONCE", 1)
    monkeypatch.setattr(queue, "_turn", None)
    _account(db, "sara@example.com", security.hash_password(PASSWORD))
    body = {"email": "sara@example.com", "password": PASSWORD}
    taken = [security._places.acquire() for _ in range(security.get_config().password_places)]
    with ThreadPoolExecutor(1) as other:
        first = other.submit(server, "/auth/email/sign-in", body, "198.51.100.1")
        _until(lambda: _waiting_for_a_place() == 1)
        # The one before keeps its own time to wait; this one waits for a short while only.
        monkeypatch.setattr(security, "WAIT_SECONDS", 0.2)
        # Not even somebody who may not try any more, nor what is no address, is looked at.
        assert server("/auth/email/sign-in", {"email": "x", "password": "y"}, "198.51.100.2") == (
            503, "sign_in_busy",
        )  # fmt: skip
        assert not [bucket for bucket in _counted(db) if "198.51.100.2" in bucket]
        for _ in taken:
            security._places.release()
        assert first.result()[0] == 200


def test_the_simple_limits_come_before_the_wait(
    db: DbSession, no_place: Callable[[], None], monkeypatch: pytest.MonkeyPatch
) -> None:
    settings.set_setting(db, "auth.password_attempts_per_ip_per_hour", 1)
    db.commit()
    for bucket in ("password:ip:203.0.113.10",):
        ratelimit.hit(bucket, 5, timedelta(hours=1))
    monkeypatch.setattr(security, "WAIT_SECONDS", 30)
    began = time.perf_counter()
    refused = ApiClient().post(
        "/auth/email/sign-in", json={"email": "sara@example.com", "password": PASSWORD}
    )
    assert (refused.status_code, error_code(refused)) == (429, "password_attempts_paused")
    assert time.perf_counter() - began < 5


# == how passwords are kept =======================================================================


def test_passwords_are_kept_at_least_as_owasp_recommends() -> None:
    """OWASP's Password Storage Cheat Sheet, 30 December 2026: "m=47104 (46 MiB), t=1, p=1"."""
    kept = extract_parameters(security.hash_password(PASSWORD))
    assert kept.type is Type.ID
    assert (kept.memory_cost, kept.time_cost, kept.parallelism) == (47_104, 1, 1)
    assert (kept.hash_len, kept.salt_len) == (32, 16)


def test_a_password_from_before_goes_on_working_and_is_made_anew_at_the_next_sign_in(
    db: DbSession,
) -> None:
    before = OLD.hash(PASSWORD)
    user = _account(db, "sara@example.com", before)
    client = ApiClient()
    wrong = client.post(
        "/auth/email/sign-in", json={"email": "sara@example.com", "password": "not the right one"}
    )
    assert wrong.status_code == 401
    db.refresh(user)
    assert user.password_hash == before
    body = {"email": "sara@example.com", "password": PASSWORD}
    assert client.post("/auth/email/sign-in", json=body).status_code == 200
    db.refresh(user)
    assert user.password_hash is not None
    assert user.password_hash != before
    assert not security.needs_renewal(user.password_hash)
    # The same password: nobody is told of a new one, and everybody stays signed in.
    assert user.password_changed_at == datetime(2026, 12, 1, tzinfo=UTC)
    again = ApiClient()
    assert again.post("/auth/email/sign-in", json=body).status_code == 200
    assert client.get("/me").status_code == 200
    renewed = user.password_hash
    db.refresh(user)
    assert user.password_hash == renewed


def test_two_phones_at_once_with_a_password_from_before(
    db: DbSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The one that comes second finds the password made anew by the first, and it is still right."""
    _account(db, "sara@example.com", OLD.hash(PASSWORD))
    both, real = threading.Barrier(2, timeout=20), passwords.hash_password

    def hashed(password: str, **how: Any) -> str:
        done = real(password, **how)
        both.wait()  # now both have looked at the old one
        return done

    monkeypatch.setattr(passwords, "hash_password", hashed)
    body = {"email": "sara@example.com", "password": PASSWORD}
    with ThreadPoolExecutor(2) as pair:
        answers = list(
            pair.map(lambda n: ApiClient().post("/auth/email/sign-in", json=body), range(2))
        )
    assert [answer.status_code for answer in answers] == [200, 200]
    assert not [bucket for bucket in _counted(db) if "fail" in bucket]


def test_a_staff_password_from_before_is_made_anew_too(db: DbSession) -> None:
    secret = make_staff(db, "0911000200", StaffRole.SUPER_ADMIN)
    staff = db.scalars(select(StaffMember)).one()
    staff.password_hash = OLD.hash(STAFF_PASSWORD)
    db.commit()
    sent = {"phone": "0911000200", "password": STAFF_PASSWORD, "totp_code": staff_code(secret)}
    assert ApiClient().post("/auth/staff/sign-in", json=sent).status_code == 200
    db.refresh(staff)
    assert not security.needs_renewal(staff.password_hash)
    assert security.verify_password(staff.password_hash, STAFF_PASSWORD)


def test_a_wrong_password_takes_as_long_whichever_way_the_right_one_is_kept(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """An account whose owner has not signed in since D-190 is not told from another one, nor from
    none, by the time of the answer (D-119, `test_review_5…`); and a right password is quick."""
    passes: list[float] = []
    for name in ("_password_hasher", "_the_rest"):
        real = getattr(security, name)

        class Weighed:
            def __init__(self, real: PasswordHasher) -> None:
                self.real, self.check_needs_rehash = real, real.check_needs_rehash

            def verify(self, kept: str, password: str) -> bool:
                made = extract_parameters(kept)
                passes.append(made.memory_cost * made.time_cost)
                return self.real.verify(kept, password)

            def hash(self, password: str) -> str:
                passes.append(self.real.memory_cost * self.real.time_cost)
                return self.real.hash(password)

        monkeypatch.setattr(security, name, Weighed(real))

    def work(kept: str, password: str, right: bool) -> float:
        passes.clear()
        assert security.verify_password(kept, password) is right
        return sum(passes)

    today = PasswordHasher(time_cost=1, memory_cost=47_104, parallelism=1).hash(PASSWORD)
    before, wrong = OLD.hash(PASSWORD), "not the right one"
    longest = work(before, wrong, False)
    assert work(today, wrong, False) == pytest.approx(longest, rel=0.01)
    passes.clear()
    security.verify_nobodys_password(wrong)
    assert sum(passes) == pytest.approx(longest, rel=0.01)
    assert work(today, PASSWORD, True) < longest / 3
    assert security.verify_password("not a hash at all", PASSWORD) is False


# == which routes wait ============================================================================

IN_TURN = {
    "POST /auth/staff/sign-in", "POST /auth/staff/step-up", "POST /auth/email/register",
    "POST /auth/email/sign-in", "POST /auth/email/recover", "POST /auth/email/reset",
    "POST /auth/telegram/sign-in/connect-email", "POST /me/email", "POST /me/email/correct",
    "POST /me/password", "POST /me/prove", "POST /me/telegram", "POST /me/telegram/link",
    "POST /me/telegram/removal", "POST /me/telegram/removal/withdraw",
    "POST /me/team-invitation/accept", "POST /me/staff-authenticator/begin",
    "POST /me/staff-authenticator/confirm", "POST /me/staff-authenticator/password",
    "POST /admin/prove", "POST /admin/my-sign-in/password", "POST /admin/my-sign-in/authenticator",
    "POST /admin/orders/seller-orders/{seller_order_id}/confirm-by-phone",
    "PUT /seller/{seller_id}/payout-account", "PUT /seller/{seller_id}/buyer-payment-account",
}  # fmt: skip


def test_every_route_that_takes_a_password_waits_in_the_queue() -> None:
    """What takes a password, or makes one, in its body; and the two that need none for some."""
    waits, takes = set(), set()
    for name, route in writing_routes():
        if queue.in_turn in depends_on(route):
            waits.add(name)
        for field in route.body_params:
            fields = getattr(field.field_info.annotation, "model_fields", {})
            if {"password", "new_password", "current_password"} & set(fields):
                takes.add(name)
    assert waits == IN_TURN
    assert takes <= waits, takes - waits
