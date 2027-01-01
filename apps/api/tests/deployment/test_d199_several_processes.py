"""D-199: what must hold for everybody holds when several processes of the API answer.

The API is started as on a bigger machine: `uvicorn --workers=3`, three processes that share one port.
Every request has a connection of its own, so the kernel gives it to whichever process is free. That the
worker is right with several of itself is held in tests/worker/test_worker.py (D-035)."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
import urllib.error
import urllib.request
from collections import Counter
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import text
from sqlalchemy.orm import Session

from markx.accounts.models import User
from markx.core import db as db_module
from markx.core import http
from markx.core import settings_store as settings
from markx.core.ids import uuid7
from markx.core.security import hash_password
from tests.bazaar import Bazaar, assert_stock_is_consistent, stock
from tests.conftest import ApiClient
from tests.factories import add_to_cart, new_idempotency_key

API = Path(__file__).resolve().parents[2]
PROCESSES = 3
PASSWORD = "a long enough password"
NOW = datetime(2026, 12, 1, tzinfo=UTC)


class Site:
    def __init__(self, port: int, pids: list[int], log: Path) -> None:
        self.port, self.pids, self.log = port, pids, log

    def ask(self, method: str, path: str, body: Any = None, who: ApiClient | None = None,
            ip: str = "203.0.113.7") -> tuple[int, Any]:  # fmt: skip
        headers = {"Content-Type": "application/json", "X-MarkX-Client": "web",
                   "X-Forwarded-For": ip, "Connection": "close"}  # fmt: skip
        if who is not None:
            headers["Cookie"] = "; ".join(f"{k}={v}" for k, v in who.http.cookies.items())
            headers["X-CSRF-Token"] = who.http.cookies.get("markx_csrf") or ""
        request = urllib.request.Request(
            f"http://127.0.0.1:{self.port}/api/v1{path}", method=method, headers=headers,
            data=None if body is None else json.dumps(body).encode(),
        )  # fmt: skip
        try:
            with urllib.request.urlopen(request, timeout=90) as answer:  # noqa: S310
                return answer.status, json.loads(answer.read() or b"null")
        except urllib.error.HTTPError as refused:
            said = json.loads(refused.read())["error"]
            # Whatever went wrong inside is said by its own log.
            if refused.code >= 500:
                pytest.fail(f"{said}\n{self.log.read_text()[-6000:]}")
            return refused.code, said

    def worked(self) -> list[int]:
        """So much of a processor's time each process has used."""
        return [sum(map(int, Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()[11:13]))
                for pid in self.pids]  # fmt: skip


@pytest.fixture(scope="module")
def site(_database: None, tmp_path_factory: pytest.TempPathFactory) -> Iterator[Site]:
    log = tmp_path_factory.mktemp("several") / "log"
    from tests.deployment.test_d112_launch_fixes import _free_port

    # The database of the tests takes 100 connections, and has the tests themselves as well. On a real
    # machine it takes as many as all processes together may want (sizes.sh, MARKX_DB_CONNECTIONS).
    # So these processes take few (four, and ten beside), and what the tests before this one still hold in
    # this process is given back first.
    db_module.get_engine().dispose()
    db_module.get_side_engine().dispose()
    port = _free_port()
    with log.open("w") as out:
        api = subprocess.Popen(
            [sys.executable, "-m", "uvicorn", "markx.main:app", "--host=127.0.0.1", f"--port={port}",
             f"--workers={PROCESSES}", "--timeout-worker-healthcheck=60", "--no-proxy-headers"],
            cwd=API, env={**os.environ, "MARKX_DB_POOL_SIZE": "2", "MARKX_DB_MAX_OVERFLOW": "2"}, stdout=out, stderr=out,
        )  # fmt: skip
    try:
        until = time.monotonic() + 90
        while log.read_text().count("Application startup complete") < PROCESSES:
            assert api.poll() is None, log.read_text()
            assert time.monotonic() < until, log.read_text()
            time.sleep(0.2)
        started = [
            line for line in log.read_text().splitlines() if "Started server process" in line
        ]
        yield Site(port, [int(line.split("[")[1].split("]")[0]) for line in started], log)
    finally:
        api.terminate()
        api.wait(timeout=30)


def at_once(many: int, what: Callable[[int], tuple[int, Any]]) -> list[tuple[int, Any]]:
    with ThreadPoolExecutor(max_workers=many) as crowd:
        return list(crowd.map(what, range(many)))


def codes(answers: list[tuple[int, Any]]) -> Counter[str]:
    return Counter(str(status) if status < 400 else said["code"] for status, said in answers)


def test_all_of_them_answer(site: Site) -> None:
    before = site.worked()
    assert len(before) == PROCESSES
    for _ in range(4):
        assert codes(at_once(60, lambda _: site.ask("GET", "/catalog/categories"))) == {"200": 60}
    assert all(now > was for now, was in zip(site.worked(), before, strict=True))


def test_a_crowd_far_larger_than_the_connections_is_answered(site: Site) -> None:
    """D-205: a request keeps its connection until its answer is written out, which takes a thread. Those
    who waited for a connection held the threads meanwhile, and everything stood still for half a minute."""
    begun = time.monotonic()
    for _ in range(3):
        assert codes(at_once(240, lambda _: site.ask("GET", "/catalog/categories"))) == {"200": 240}
    assert time.monotonic() - begun < 29  # as long as one of them waited before it was given up


@pytest.mark.parametrize(
    ("size", "more", "at_once"), [(None, None, 19), ("2", "2", 3), ("1", "0", 1), ("40", "", 49)]
)
def test_one_connection_is_kept_for_what_is_read_beside_a_request(
    monkeypatch: pytest.MonkeyPatch, size: str | None, more: str | None, at_once: int
) -> None:
    for name, said in (("MARKX_DB_POOL_SIZE", size), ("MARKX_DB_MAX_OVERFLOW", more)):
        monkeypatch.delenv(name, raising=False) if said is None else monkeypatch.setenv(name, said)
    assert http._at_once() == at_once


def test_the_last_pieces_are_sold_once_and_one_press_is_one_order(site: Site, db: Session) -> None:
    bazaar = Bazaar(db, stock=3)
    buyers = [bazaar.buyer() for _ in range(8)]
    for client, _ in buyers:
        add_to_cart(client, bazaar.b128["id"])
    keys = [new_idempotency_key() for _ in buyers]

    def press(n: int) -> tuple[int, Any]:
        # Everybody presses three times, as with a bad line: each press may reach another process.
        client, address = buyers[n % len(buyers)]
        return site.ask("POST", "/checkout", {
            "address_id": address, "payment_method": "cash",
            "deliveries": [{"store_slug": "beta", "method": "shop_collection"}],
            "expected_total_santim": 1_790_000, "idempotency_key": keys[n % len(buyers)],
        }, client)  # fmt: skip

    said = at_once(len(buyers) * 3, press)
    orders = {answer["id"] for status, answer in said if status < 300}
    assert len(orders) == 3
    assert {code for code in codes(said) if not code.startswith("2")} == {"out_of_stock"}
    assert stock(db, bazaar.b128["id"]) == (3, 3)
    assert_stock_is_consistent(db)


def test_tries_are_counted_together(site: Site, db: Session) -> None:
    """Three processes do not let a stranger guess three times as often."""
    db.add(User(id=uuid7(), email="sara@example.com", password_changed_at=NOW, password_hash=hash_password(PASSWORD), language="en"))  # fmt: skip
    db.commit()
    settings.set_setting(db, "auth.password_attempts_per_ip_per_hour", 5)
    db.commit()

    def guess(n: int) -> tuple[int, Any]:
        return site.ask("POST", "/auth/email/sign-in", {"email": f"nobody{n}@example.com", "password": "wrong password"})  # fmt: skip

    said = codes(at_once(24, guess))
    assert said["email_password_invalid"] == 5, said
    assert sum(said.values()) == 24


def test_who_signs_out_is_signed_out_everywhere_and_a_setting_holds_everywhere(
    site: Site, db: Session
) -> None:
    bazaar = Bazaar(db)
    client, _ = bazaar.buyer()
    assert codes(at_once(12, lambda _: site.ask("GET", "/me", who=client))) == {"200": 12}
    status, _said = site.ask("POST", "/auth/sign-out", {}, client)
    assert status in (200, 204)
    assert "200" not in codes(at_once(12, lambda _: site.ask("GET", "/me/addresses", who=client)))

    def shown() -> set[Any]:
        return {json.dumps(said, sort_keys=True)
                for _, said in at_once(12, lambda _: site.ask("GET", "/search?q=phone"))}  # fmt: skip

    assert len(shown()) == 1


def test_many_who_sign_in_at_once_are_all_let_in(site: Site, db: Session) -> None:
    """Each process works out one password at a time and has a line of its own (D-190)."""
    kept = hash_password(PASSWORD)
    for n in range(30):
        db.add(
            User(
                id=uuid7(),
                email=f"person{n}@example.com",
                password_changed_at=NOW,
                password_hash=kept,
                language="en",
            )
        )
    db.commit()
    before = site.worked()
    said = at_once(30, lambda n: site.ask("POST", "/auth/email/sign-in", {"email": f"person{n}@example.com", "password": PASSWORD}))  # fmt: skip
    assert codes(said) == {"200": 30}
    assert sum(now > was for now, was in zip(site.worked(), before, strict=True)) >= 2
    db.rollback()
    assert db.scalar(text("select count(*) from sessions where kind <> 'guest'")) == 30
