"""Signing in stays quick for everybody, also when many do it in the same moment (D-190, 1).

A password is slow and needs much memory on purpose. Until D-190 as many were worked out at the same
time as there were requests: 1.4 GB for fifty people, on a server that gives the API 512 MB, and no
other page answered meanwhile. Now a few at a time are, the others wait without holding anything,
and what waited too long is asked to press again and was no try.

The first tests run the API as a server does, with a port of its own and real requests at once.
"""

from __future__ import annotations

import asyncio
import json
import os
import statistics
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from collections.abc import Callable, Iterator
from concurrent.futures import Future, ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
import uvicorn
from argon2 import PasswordHasher, extract_parameters
from argon2.low_level import Type
from sqlalchemy import select, text, update
from sqlalchemy.orm import Session as DbSession

from markx.accounts import passwords
from markx.accounts.models import Session, StaffMember, StaffRole, User
from markx.core import ratelimit, security
from markx.core import settings_store as settings
from markx.core.db import get_engine
from markx.core.ids import uuid7
from markx.core.turns import queue
from markx.core.turns.busy import SignInBusy
from markx.main import app
from markx.teams import staff_keys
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

    def call(
        path: str, body: Any = None, ip: str = "203.0.113.7", more: dict[str, str] | None = None
    ) -> tuple[int, str]:
        request = urllib.request.Request(
            f"http://127.0.0.1:{port}/api/v1{path}",
            data=None if body is None else json.dumps(body).encode(),
            headers={"Content-Type": "application/json", "X-MarkX-Client": "web",
                     "X-Forwarded-For": ip, **(more or {})},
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
    taken = [security.places().acquire() for _ in range(security.get_config().password_places)]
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
                security.places().release()
            taken.clear()
    finally:
        for _ in taken:
            security.places().release()


def _waiting_for_a_place() -> int:
    return len(security.places()._cond._waiters)  # type: ignore[attr-defined]


def _signed_in_long_ago(db: DbSession, email: str) -> dict[str, str]:
    """The headers of somebody's phone, whose sign-in is an hour old."""
    phone = ApiClient(ip="192.0.2.99")
    done = phone.post("/auth/email/sign-in", json={"email": email, "password": PASSWORD})
    assert done.status_code == 200, done.text
    db.execute(update(Session).values(created_at=datetime.now(UTC) - timedelta(hours=1)))
    db.commit()
    return {
        "Cookie": "; ".join(f"{one}={kept}" for one, kept in phone.http.cookies.items()),
        "X-CSRF-Token": phone.http.cookies["markx_csrf"],
    }


def test_a_rush_at_the_door_never_keeps_people_who_are_signed_in(
    db: DbSession, server: Callable[..., tuple[int, str]]
) -> None:
    kept = security.hash_password(PASSWORD)
    for n in range(41):
        _account(db, f"person{n}@example.com", kept)
    mine = _signed_in_long_ago(db, "person40@example.com")
    in_now: list[int] = []
    taken = [security.places().acquire() for _ in range(security.get_config().password_places)]

    def sign_in(n: int) -> None:
        body = {"email": f"person{n}@example.com", "password": PASSWORD}
        assert server("/auth/email/sign-in", body, f"198.51.{n}.7")[0] == 200
        in_now.append(n)

    with ThreadPoolExecutor(41) as crowd:
        rush = [crowd.submit(sign_in, n) for n in range(40)]
        _until(lambda: _waiting_for_a_place() == queue.AT_ONCE)
        time.sleep(0.3)  # the others stand in their line now
        answer = crowd.submit(server, "/me/prove", {"password": PASSWORD}, "198.51.100.200", mine)
        _until(lambda: _waiting_for_a_place() == queue.AT_ONCE + 1)
        for _ in taken:
            security.places().release()
        assert answer.result()[0] == 200
        # Only those who were in hand already were before them, and not all forty.
        assert len(in_now) <= queue.AT_ONCE + 3
        for one in rush:
            one.result()


def _in_line() -> int:
    return queue._signing_in.turns.how_many_wait()


def _room_for_a_crowd(db: DbSession, monkeypatch: pytest.MonkeyPatch) -> None:
    """More of one address than may try in an hour (P-119-5), and a machine that may be busy."""
    settings.set_setting(db, "auth.password_attempts_per_ip_per_hour", 1000)
    settings.set_setting(db, "auth.password_attempts_per_network_per_hour", 1000)
    db.commit()
    monkeypatch.setattr(security, "WAIT_SECONDS", 90)


@pytest.mark.parametrize(
    ("many", "one_place", "another"),
    [
        (80, lambda n: "198.51.100.7", "198.51.100.8"),
        # Whoever holds a /64 has as many addresses as they like: they are one.
        (20, lambda n: f"2001:db8:1:2::{n + 1:x}", "2001:db8:1:3::1"),
        (20, lambda n: "::ffff:198.51.100.7" if n % 2 else "198.51.100.7", "198.51.100.8"),
    ],
)
def test_a_crowd_at_one_address_makes_somebody_from_elsewhere_wait_for_a_few_only(
    db: DbSession, server: Callable[..., tuple[int, str]], monkeypatch: pytest.MonkeyPatch,
    many: int, one_place: Callable[[int], str], another: str,
) -> None:  # fmt: skip
    _room_for_a_crowd(db, monkeypatch)
    kept = security.hash_password(PASSWORD)
    for n in range(many + 1):
        _account(db, f"person{n}@example.com", kept)
    done: list[int] = []

    def sign_in(n: int, ip: str) -> int:
        body = {"email": f"person{n}@example.com", "password": PASSWORD}
        said = server("/auth/email/sign-in", body, ip)[0]
        done.append(n)
        return said

    taken = [security.places().acquire() for _ in range(security.get_config().password_places)]
    with ThreadPoolExecutor(many + 1) as crowd:
        rush = [crowd.submit(sign_in, n, one_place(n)) for n in range(many)]
        _until(lambda: _waiting_for_a_place() == queue.AT_ONCE)
        _until(lambda: _in_line() == many - queue.AT_ONCE)
        late = crowd.submit(sign_in, many, another)
        _until(lambda: _in_line() == many - queue.AT_ONCE + 1)
        assert done == []  # nobody was turned away
        began = time.perf_counter()
        for _ in taken:
            security.places().release()
        assert late.result() == 200
        took = time.perf_counter() - began
        before = done.index(many)
        # Those in hand, one more of the crowd, and what the threads may overtake each other.
        assert before <= queue.AT_ONCE + 3, (before, took)
        # And nobody of the crowd is refused.
        assert [one.result() for one in rush] == [200] * many
    assert took < (time.perf_counter() - began) / 2
    assert (_in_line(), queue._signing_in.turns.free) == (0, queue.AT_ONCE)


def test_fifty_people_behind_one_address_all_get_in(
    db: DbSession, server: Callable[..., tuple[int, str]]
) -> None:
    kept = security.hash_password(PASSWORD)
    for n in range(50):
        _account(db, f"person{n}@example.com", kept)
    together = threading.Barrier(50)

    def sign_in(n: int) -> int:
        together.wait()
        body = {"email": f"person{n}@example.com", "password": PASSWORD}
        return server("/auth/email/sign-in", body, "198.51.100.7")[0]

    with ThreadPoolExecutor(50) as crowd:
        assert list(crowd.map(sign_in, range(50))) == [200] * 50


def test_with_no_room_left_the_newest_of_the_crowd_is_told_and_nobody_else(
    db: DbSession, server: Callable[..., tuple[int, str]], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(queue, "MOST_WAITING", 6)
    _account(db, "sara@example.com", security.hash_password(PASSWORD))
    body = {"email": "sara@example.com", "password": PASSWORD}
    taken = [security.places().acquire() for _ in range(security.get_config().password_places)]
    with ThreadPoolExecutor(20) as many:

        def come(ip: str) -> Future[tuple[int, str]]:
            return many.submit(server, "/auth/email/sign-in", body, ip)

        crowd = []
        for n in range(queue.AT_ONCE + 5):
            crowd.append(come("198.51.100.7"))
            _until(lambda n=n: _waiting_for_a_place() + _in_line() == n + 1)
        quiet = come("198.51.101.7")
        _until(lambda: _in_line() == 6)
        other = come("198.51.102.7")
        assert crowd[-1].result() == (503, "sign_in_busy")
        assert come("198.51.100.7").result() == (503, "sign_in_busy")
        assert _in_line() == 6
        assert not any(one.done() for one in [*crowd[:-1], quiet, other])
        # Whoever was sent away was no try.
        tries = [n for bucket, n in _counted(db).items() if bucket.startswith("password:ip:")]
        assert sum(tries) <= queue.AT_ONCE
        for _ in taken:
            security.places().release()
        assert {one.result()[0] for one in [*crowd[:-1], quiet, other]} == {200}


def test_turns_go_round_and_whoever_leaves_takes_none_along(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def played() -> None:
        turns, order = queue._Turns(1), []

        async def one(name: str, who: str) -> None:
            await turns.take(who)
            order.append(name)
            await asyncio.sleep(0)
            turns.give()

        await turns.take("somebody")
        came = {}
        for name, who in (
            ("a1", "a"), ("a2", "a"), ("a3", "a"), ("a4", "a"), ("b1", "b"), ("b2", "b"), ("c1", "c"),
        ):  # fmt: skip
            came[name] = asyncio.create_task(one(name, who))
            await asyncio.sleep(0)
        came["a2"].cancel()  # gone while waiting
        await asyncio.wait([came["a2"]])
        turns.give()  # the turn of a1 …
        came["a1"].cancel()  # … who leaves in the very same moment
        rest = [task for name, task in came.items() if name not in ("a1", "a2")]
        await asyncio.gather(*rest)
        assert order == ["b1", "c1", "a3", "b2", "a4"]
        assert (turns.free, len(turns.waiting)) == (1, 0)
        # And whoever waited too long.
        monkeypatch.setattr(security, "WAIT_SECONDS", 0.02)
        await turns.take("somebody")
        with pytest.raises(SignInBusy):
            await turns.take("a")
        assert not turns.waiting
        turns.give()
        assert turns.free == 1

    asyncio.run(played())


# == who waited too long is asked to press again, and it was no try ================================


@pytest.fixture
def no_place(monkeypatch: pytest.MonkeyPatch) -> Iterator[Callable[[], None]]:
    """Every place is taken, and nobody waits for long. Call it to give them back."""
    monkeypatch.setattr(security, "WAIT_SECONDS", 0.2)
    taken = [security.places().acquire() for _ in range(security.get_config().password_places)]

    def back() -> None:
        while taken:
            taken.pop()
            security.places().release()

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
    monkeypatch.setattr(queue, "_signing_in", queue._Line(1))
    _account(db, "sara@example.com", security.hash_password(PASSWORD))
    body = {"email": "sara@example.com", "password": PASSWORD}
    taken = [security.places().acquire() for _ in range(security.get_config().password_places)]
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
            security.places().release()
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


class Runs:
    """Every run of Argon2, as memory, passes and lanes."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch) -> None:
        self.seen: list[tuple[int, int, int]] = []
        for name in ("_password_hasher", "_until_d190"):
            monkeypatch.setattr(security, name, self._watched(getattr(security, name)))

    def _watched(self, real: PasswordHasher) -> Any:
        seen = self.seen

        class Watched:
            check_needs_rehash = staticmethod(real.check_needs_rehash)

            def verify(self, kept: str, password: str) -> bool:
                made = extract_parameters(kept)
                seen.append((made.memory_cost, made.time_cost, made.parallelism))
                return real.verify(kept, password)

            def hash(self, password: str) -> str:
                seen.append((real.memory_cost, real.time_cost, real.parallelism))
                return real.hash(password)

        return Watched()

    def of(self, what: Callable[[], Any]) -> list[tuple[int, int, int]]:
        self.seen.clear()
        what()
        return sorted(self.seen)


TODAY = PasswordHasher(time_cost=1, memory_cost=47_104, parallelism=1)
WRONG = "not the right one"
BOTH = [(47_104, 1, 1), (65_536, 3, 4)]


def test_every_no_is_the_same_two_runs_and_a_yes_is_one(monkeypatch: pytest.MonkeyPatch) -> None:
    """Whichever way the right one is kept, or none (D-119), and also where a right password is
    refused because of something else."""
    today, before = TODAY.hash(PASSWORD), OLD.hash(PASSWORD)
    runs = Runs(monkeypatch)
    for kept in (today, before):
        assert runs.of(lambda kept=kept: security.verify_password(kept, WRONG)) == BOTH
        staff = StaffMember(password_hash=kept)
        for password, rest in ((WRONG, True), (WRONG, False), (PASSWORD, False)):
            said: list[bool] = []
            done = runs.of(
                lambda s=staff, p=password, r=rest, o=said: o.append(
                    staff_keys._password_counts(s, p, if_also=r)
                )
            )
            assert (done, said) == (BOTH, [False])
        assert staff_keys._password_counts(staff, PASSWORD, if_also=True)
    assert runs.of(lambda: security.verify_nobodys_password(WRONG)) == BOTH
    assert runs.of(lambda: security.verify_password("not a hash at all", WRONG)) == BOTH
    assert runs.of(lambda: security.verify_password(today, PASSWORD)) == BOTH[:1]


def _alike(ways: dict[str, Callable[[], Any]], within: float) -> None:
    """By the clock. The ways take turns, so that whatever else the machine does meets all of them;
    a round is as good as its medians, and the best of some rounds counts."""
    best = (float("inf"), {})
    for _ in range(8):
        took: dict[str, list[float]] = {name: [] for name in ways}
        for _ in range(5):
            for name, way in ways.items():
                began = time.perf_counter()
                way()
                took[name].append(time.perf_counter() - began)
        middle = {name: statistics.median(all_of_it) for name, all_of_it in took.items()}
        best = min(best, (max(middle.values()) / min(middle.values()), middle), key=lambda b: b[0])
        if best[0] < within:
            return
    raise AssertionError(f"one can be told from another by the clock: {best}")


@pytest.mark.skipif(
    len(os.sched_getaffinity(0)) < 2, reason="one processor does everything in turn"
)
def test_the_clock_says_nothing_on_several_processors() -> None:
    today, before = TODAY.hash(PASSWORD), OLD.hash(PASSWORD)
    _alike(
        {
            "kept as today": lambda: security.verify_password(today, WRONG),
            "kept as before": lambda: security.verify_password(before, WRONG),
            "nobody": lambda: security.verify_nobodys_password(WRONG),
        },
        within=1.3,  # until this was repaired it was nearly two
    )


def test_the_clock_says_nothing_at_the_staff_sign_in(db: DbSession) -> None:
    """Neither whether the password was right although the code was wrong, nor while the account is
    locked or switched off."""
    make_staff(db, "0911000200", StaffRole.SUPER_ADMIN)
    client = ApiClient()

    def tries(phone: str, password: str, **state: Any) -> Callable[[], None]:
        def one() -> None:
            db.execute(text("delete from rate_limit_counters"))
            db.execute(
                update(StaffMember).values(
                    {"failed_logins": 0, "locked_until": None, "is_active": True, **state}
                )
            )
            db.commit()
            sent = {"phone": phone, "password": password, "totp_code": "000000"}
            refused = client.post("/auth/staff/sign-in", json=sent)
            assert (refused.status_code, error_code(refused)) == (401, "staff_credentials_invalid")

        return one

    locked = {"locked_until": datetime.now(UTC) + timedelta(hours=1)}
    _alike(
        {
            "a wrong password": tries("0911000200", WRONG),
            "the right one, a wrong code": tries("0911000200", STAFF_PASSWORD),
            "a wrong one while locked": tries("0911000200", WRONG, **locked),
            "the right one while locked": tries("0911000200", STAFF_PASSWORD, **locked),
            "the right one, switched off": tries("0911000200", STAFF_PASSWORD, is_active=False),
            "a number of nobody": tries("0911000299", WRONG),
        },
        within=1.4,  # it was two and a half
    )


# == which routes wait ============================================================================

IN_TURN = {
    "POST /auth/staff/sign-in", "POST /auth/staff/step-up", "POST /auth/email/register",
    "POST /auth/email/sign-in", "POST /auth/email/recover", "POST /auth/email/reset",
    "POST /auth/google/old-way", "POST /me/google",
    "POST /auth/telegram/sign-in/connect-email", "POST /telegram-app/sign-in-email", "POST /me/email", "POST /me/email/correct",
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
        asked = set(depends_on(route))
        if queue.in_turn in asked or queue.in_own_turn in asked:
            waits.add(name)
            # Whoever is signed in waits in a line of their own.
            own = name.split(" ")[1].startswith(("/me/", "/admin/", "/seller/"))
            assert (queue.in_own_turn in asked) == (own or name == "POST /auth/staff/step-up"), name
        for field in route.body_params:
            fields = getattr(field.field_info.annotation, "model_fields", {})
            if {"password", "new_password", "current_password"} & set(fields):
                takes.add(name)
    assert waits == IN_TURN
    assert takes <= waits, takes - waits


def test_what_works_out_no_password_reads_no_settings_because_of_them() -> None:
    """The backup says itself what is wrong with its settings. When a part of MarkX read them while it
    was only loaded, the backup ended with a bare error in place of its own words."""
    ended = subprocess.run(
        [sys.executable, "-c", "import markx.core.security, markx.images.service"],
        env={**os.environ, "MARKX_ENV": "production"}, capture_output=True, text=True, check=False,
    )  # fmt: skip
    assert (ended.returncode, ended.stderr) == (0, "")
