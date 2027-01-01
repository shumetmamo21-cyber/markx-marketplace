"""Test harness.

Every run drops the test database, bootstraps the three roles again and applies
every migration from empty. Nothing is mocked below the HTTP layer: tests talk
to a real PostgreSQL through the same least-privileged role the API uses.
"""

from __future__ import annotations

import os
import subprocess
import tempfile
import time
from collections.abc import Callable, Iterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from markx.core.brand import BRAND

# Configuration is read once, at import. Set it before any markx module loads.
_PG_HOST = os.environ.get("MARKX_TEST_PGHOST", "127.0.0.1")
_PG_PORT = os.environ.get("MARKX_TEST_PGPORT", "5432")
_PG_SUPERUSER = os.environ.get("MARKX_TEST_PGUSER", "postgres")
_PG_SUPERPASS = os.environ.get("MARKX_TEST_PGPASSWORD", "postgres_dev_only")
_DB_NAME = "markx_test"
# Seconds: a quarter of an hour, and how long before its end no test begins any more.
QUARTER, BEFORE_THE_EDGE = 900, 12
_STORAGE = Path(tempfile.mkdtemp(prefix="markx-test-storage-"))


def _url(role: str) -> str:
    return f"postgresql+psycopg://{role}:{role}_dev-only@{_PG_HOST}:{_PG_PORT}/{_DB_NAME}"


os.environ["MARKX_ENV"] = "test"
os.environ["MARKX_DATABASE_URL"] = _url("markx_app")
os.environ["MARKX_MIGRATION_DATABASE_URL"] = _url("markx_migrator")
os.environ["MARKX_STORAGE_DIR"] = str(_STORAGE)
os.environ["MARKX_PUBLIC_ORIGIN"] = "http://testserver"
os.environ["MARKX_TELEGRAM_BOT_TOKEN"] = "123456:TEST-ONLY-bot-token-not-a-real-secret"
os.environ["MARKX_LOG_LEVEL"] = "WARNING"
# A documentation-range address (RFC 5737) plays the reverse proxy (SEC-3).
os.environ["MARKX_TRUSTED_PROXIES"] = "127.0.0.1,::1,192.0.2.1"

from alembic import command  # noqa: E402
from alembic.config import Config as AlembicConfig  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import Engine, create_engine, text  # noqa: E402
from sqlalchemy.orm import Session  # noqa: E402

from markx import registry  # noqa: E402, F401
from markx.core.db import Base, get_engine, get_session_factory, get_side_engine  # noqa: E402
from markx.main import app  # noqa: E402
from markx.notifications.push import dev_push_outbox_path  # noqa: E402
from markx.notifications.sms import dev_sms_inbox_path, read_dev_sms_inbox  # noqa: E402
from markx.ops.alerts import dev_alerts_path  # noqa: E402
from markx.phones.sender import dev_phone_outbox_path  # noqa: E402

API_DIR = Path(__file__).resolve().parents[1]
REPO_ROOT = API_DIR.parents[1]


def _psql_env() -> dict[str, str]:
    return {
        **os.environ,
        "PGHOST": _PG_HOST,
        "PGPORT": _PG_PORT,
        "PGUSER": _PG_SUPERUSER,
        "PGPASSWORD": _PG_SUPERPASS,
    }


@pytest.fixture(scope="session", autouse=True)
def _database() -> Iterator[None]:
    """Rebuild the test database from nothing: bootstrap, then every migration."""
    env = _psql_env()
    subprocess.run(
        ["psql", "-v", "ON_ERROR_STOP=1", "-q", "-d", "postgres", "-c",
         f"drop database if exists {_DB_NAME} with (force)"],
        check=True, env=env, capture_output=True,
    )  # fmt: skip
    subprocess.run(
        [str(REPO_ROOT / "infra" / "postgres" / "bootstrap.sh"), _DB_NAME],
        check=True, env=env, capture_output=True,
    )  # fmt: skip
    alembic_config = AlembicConfig(str(API_DIR / "alembic.ini"))
    alembic_config.set_main_option("script_location", str(API_DIR / "migrations"))
    command.upgrade(alembic_config, "head")
    yield
    get_engine().dispose()
    get_side_engine().dispose()


@pytest.fixture(scope="session")
def migrator_engine(_database: None) -> Iterator[Engine]:
    engine = create_engine(_url("markx_migrator"))
    with engine.begin() as connection:
        connection.execute(text("create schema at_first"))
        for table in ("regions", "towns"):
            connection.execute(text(f"create table at_first.{table} as select * from {table}"))
    yield engine
    engine.dispose()


@pytest.fixture(scope="session")
def readonly_engine(_database: None) -> Iterator[Engine]:
    engine = create_engine(_url("markx_readonly"))
    yield engine
    engine.dispose()


PUT_BACK = {
    table: f"update {table} now set {', '.join(f'{one} = was.{one}' for one in columns)}"
    f" from at_first.{table} was where was.id = now.id and"
    f" ({', '.join(f'now.{one}' for one in columns)})"
    f" is distinct from ({', '.join(f'was.{one}' for one in columns)})"
    for table, columns in {
        "regions": ("name_am", "name_en", "position"),
        "towns": ("region_id", "name_am", "name_en", "other_names", "is_active"),
    }.items()
}


@pytest.fixture(autouse=True)
def _clean_slate(migrator_engine: Engine) -> None:
    """Empty every table before each test, so tests cannot depend on each other. The regions and
    towns, which came with a migration, are those of the start again (D-180); a town's zone and
    area are made by the test that needs them (`factories.town_zones`)."""
    kept = ("regions", "towns")
    tables = ", ".join(f'"{t.name}"' for t in Base.metadata.sorted_tables if t.name not in kept)
    with migrator_engine.begin() as connection:
        connection.execute(text(f"truncate {tables} restart identity cascade"))
        for table in reversed(kept):
            connection.execute(
                text(f"delete from {table} where id not in (select id from at_first.{table})")
            )
        for table in kept:
            connection.execute(text(PUT_BACK[table]))
    for fake_outbox in (
        dev_sms_inbox_path(), dev_push_outbox_path(), dev_alerts_path(), dev_phone_outbox_path(),
    ):  # fmt: skip
        if fake_outbox.exists():
            fake_outbox.unlink()


def pytest_configure(config: pytest.Config) -> None:
    config.addinivalue_line(
        "markers",
        f"founders_new_account_days: run with the new-account days {BRAND} ships with "
        "(30, the founder's decision F-27; D-109)",
    )
    config.addinivalue_line(
        "markers",
        f"founders_free_months: run with the founding shops' free months {BRAND} ships with "
        "(3, the founder's decision F-34; D-117)",
    )
    config.addinivalue_line(
        "markers",
        "founders_open_applications: run with seller applications open to anyone signed in, "
        f"as {BRAND} ships (the founder's decision of 9 December 2026; D-118)",
    )
    config.addinivalue_line(
        "markers",
        f"founders_telegram_choice: run with {BRAND} asking before a Telegram sign-in makes a new "
        f"account, as {BRAND} ships (F-35, the founder's decision of 10 December 2026; D-120)",
    )
    config.addinivalue_line(
        "markers",
        f"new_shops_have_hours: a shop that is approved begins with hours, as {BRAND} ships (D-171)",
    )


@pytest.fixture(autouse=True)
def _new_account_days_as_the_older_tests_were_written(
    request: pytest.FixtureRequest, _clean_slate: None, migrator_engine: Engine
) -> None:
    """F-27 (D-109): MarkX ships with the founder's 30 days, during which a
    signed-in account has the new-buyer limits (AD-13). The tests written
    before D-109 sign an account in a moment before it orders, to test other
    rules, and the 30 days would refuse those orders at checkout. They keep
    running exactly as they were written, with the days at 0, so each still
    checks what it checked. Every test of the new-account limits runs with
    the shipped 30 days (the `founders_new_account_days` marker) or sets the
    days itself, as operations may."""
    if request.node.get_closest_marker("founders_new_account_days"):
        return
    with migrator_engine.begin() as connection:
        connection.execute(
            text("insert into settings (key, value) values ('risk.new_account_days', '0')")
        )


@pytest.fixture(autouse=True)
def _shops_without_hours_as_the_older_tests_were_written(
    request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch
) -> None:
    """D-171: a shop that is approved begins with hours, and is closed on Sunday. The tests
    written before it order at any hour of any day, to test other rules. Their shops are like
    those that were selling before D-171: they have said no hours, and the rules of before hold
    for them. Every test of the hours runs with those that a new shop begins with (the
    `new_shops_have_hours` marker)."""
    if request.node.get_closest_marker("new_shops_have_hours"):
        return
    monkeypatch.setattr("markx.sellers.opening.begin", lambda *_: None)


@pytest.fixture(autouse=True)
def _free_months_as_the_older_tests_were_written(
    request: pytest.FixtureRequest, _clean_slate: None, migrator_engine: Engine
) -> None:
    """F-34 (D-117): MarkX ships with the founder's 3 free months for every
    shop approved during the founding period, which runs to 31 March 2027,
    so every shop a test approves today would be a founding shop. The tests
    written before D-117 approve shops to test MarkX's 3% fee and its bills
    (D-116) and everything else a shop does. They keep running exactly as
    they were written, with no free months, so each still checks what it
    checked. Every test of the free months runs with the shipped 3 months
    (the `founders_free_months` marker) or sets them itself, as the founder
    may."""
    if request.node.get_closest_marker("founders_free_months"):
        return
    with migrator_engine.begin() as connection:
        connection.execute(
            text("insert into settings (key, value) values ('billing.founding_free_months', '0')")
        )


@pytest.fixture(autouse=True)
def _invitations_as_the_older_tests_were_written(
    request: pytest.FixtureRequest, _clean_slate: None, migrator_engine: Engine
) -> None:
    """D-118: MarkX ships with seller applications open to anyone signed in
    (the founder's decision of 9 December 2026), where blueprint D.3 had
    "invite-only at launch". The tests written before D-118 invite every shop
    they open, and some of them test the invitations themselves (one phone
    number, used once, revoked or expired). They keep running exactly as they
    were written, with invitations required, so each still checks what it
    checked; a super administrator can still switch invitations on. Every
    test of open applications runs as MarkX ships (the
    `founders_open_applications` marker) or sets the switch itself."""
    if request.node.get_closest_marker("founders_open_applications"):
        return
    with migrator_engine.begin() as connection:
        connection.execute(
            text("insert into settings (key, value) values ('sellers.invite_only', 'true')")
        )


@pytest.fixture(autouse=True)
def _telegram_choice_as_the_older_tests_were_written(
    request: pytest.FixtureRequest, _clean_slate: None, migrator_engine: Engine
) -> None:
    """F-35 (D-120): MarkX ships asking first when someone continues with
    Telegram and no MarkX account has that Telegram account ("Create a new
    account" or "Sign in with email and connect Telegram"), and makes nothing
    until they choose. The tests written before D-120 sign new people in with
    Telegram in one go, to test other rules. They keep running exactly as
    they were written, with the question off, so each still checks what it
    checked. Every test of the question runs as MarkX ships (the
    `founders_telegram_choice` marker) or sets the switch itself."""
    if request.node.get_closest_marker("founders_telegram_choice"):
        return
    with migrator_engine.begin() as connection:
        connection.execute(
            text(
                "insert into settings (key, value) "
                "values ('auth.telegram_ask_before_new_account', 'false')"
            )
        )


# F-36 (D-121): the tests written before D-121 that rely on a Telegram
# sign-in reaching an account by its phone number alone. Found on 11 and 12
# December 2026: the first eight by running the code before D-121 with a
# marker at the line that connected the Telegram account; the ninth, which
# that rule refused one step earlier (the seven days after a staff recovery
# code), by running every test file that can share a number with the bot on
# the new code. Never add a test to this list: a new test runs as MarkX
# ships.
NUMBER_CONNECTED_BEFORE_D121 = frozenset(
    {
        "tests/api/test_d119_review_fixes.py::test_after_a_staff_code_telegram_waits_seven_days_whichever_way_it_comes",
        "tests/api/test_d119_review_fixes.py::test_the_owner_signing_in_cancels_the_request[telegram]",
        "tests/api/test_telegram_recycled_number.py::test_a_recycled_number_cannot_take_over_an_account_after_disconnect",
        "tests/api/test_telegram_recycled_number.py::test_an_account_that_never_had_telegram_is_claimed_by_the_first_sign_in",
        "tests/api/test_telegram_sign_in.py::test_an_existing_account_with_that_number_is_the_one_signed_in",
        "tests/api/test_telegram_sign_in.py::test_five_failed_staff_steps_lock_the_account_for_its_owner",
        "tests/api/test_telegram_sign_in.py::test_staff_sign_in_with_telegram_then_their_password_and_code",
        "tests/api/test_telegram_sign_in.py::test_the_staff_step_needs_the_password_and_the_code",
        "tests/api/test_telegram_sign_in.py::test_the_staff_step_refuses_a_replayed_code",
    }
)


@pytest.fixture(autouse=True)
def _number_connects_as_the_older_tests_were_written(
    request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch
) -> None:
    """F-36 (D-121): MarkX ships with the founder's rule that a phone number
    never connects Telegram to an existing account. Before D-121 the first
    Telegram account that shared an account's number was connected to it
    when the account had never had a Telegram account; nine tests written
    then rely on that, six to test other rules (the staff step, the recovery
    tool, "Disconnect Telegram") and three that tested the old rule itself
    (two that it connected, one that it waited seven days after a staff
    recovery code). They keep running exactly as they were written, on the old
    path, so each still checks what it checked. The old path is not a
    setting: nothing in MarkX can turn it on, only this fixture, and only
    for the tests listed in `NUMBER_CONNECTED_BEFORE_D121`. Every other
    test, old or new, runs with the founder's rule on."""
    if request.node.nodeid not in NUMBER_CONNECTED_BEFORE_D121:
        return
    from markx.accounts import telegram_sign_in

    # `raising=False`: on the code before D-121, where these tests were
    # written, there is nothing to switch and they run as they always did.
    monkeypatch.setattr(telegram_sign_in, "_NUMBER_CONNECTS_AS_BEFORE_D121", True, raising=False)


@pytest.fixture
def db() -> Iterator[Session]:
    """A session on the application role, for arranging data and asserting on it."""
    session = get_session_factory()()
    try:
        yield session
    finally:
        session.rollback()
        session.close()


# Test-only values for Telegram linking (D-093). Placeholders, not a real bot.
TEST_BOT_USERNAME = "markx_test_only_bot"
TEST_WEBHOOK_SECRET = "test-only-webhook-secret-0123456789abcdefghij"


@pytest.fixture
def telegram_linking(monkeypatch: pytest.MonkeyPatch) -> Any:
    """Telegram linking switched on, as a configured server would have it.
    The test environment, like every environment, has it off by default."""
    from pydantic import SecretStr

    from markx.accounts import telegram_link
    from markx.core.config import get_config
    from markx.kept import service as kept

    config = get_config().model_copy(
        update={
            "telegram_linking_enabled": True,
            "telegram_bot_username": TEST_BOT_USERNAME,
            "telegram_webhook_secret": SecretStr(TEST_WEBHOOK_SECRET),
        }
    )
    for module in (telegram_link, kept):
        monkeypatch.setattr(module, "get_config", lambda: config)
    return config


@pytest.fixture
def sms_off(monkeypatch: pytest.MonkeyPatch) -> Any:
    """SMS switched off (`MARKX_SMS_PROVIDER=off`), as a server where
    everyone signs in with Telegram has it (D-101, decision SI-1). The test
    environment, like a laptop, has the fake SMS sender on by default."""
    from markx.accounts import router, service
    from markx.core.config import get_config
    from markx.notifications import delivery, sms

    config = get_config().model_copy(update={"sms_provider": "off"})
    for module in (service, router, delivery, sms):
        monkeypatch.setattr(module, "get_config", lambda: config)
    return config


# Email (D-122). Placeholders, not a real mailbox: the mail server is the
# stand-in `tests/standins/smtp.py`, on this machine.
TEST_MAILBOX = "markx-test@mail.example"
TEST_MAILBOX_PASSWORD = "abcdefghijklmnop"


@pytest.fixture(scope="session")
def mail_certificate(tmp_path_factory: pytest.TempPathFactory) -> tuple[Path, Path]:
    """The stand-in's certificate, for "localhost", and its key."""
    from tests.standins import smtp

    return smtp.make_certificate(tmp_path_factory.mktemp("mail-server"))


@pytest.fixture
def mail_server(mail_certificate: tuple[Path, Path]) -> Iterator[Any]:
    """A mail server that keeps what it is given. A test may change what it
    answers (`answers`) or expects (`password`) while it runs."""
    from tests.standins.smtp import SmtpStandIn

    standin = SmtpStandIn(TEST_MAILBOX, TEST_MAILBOX_PASSWORD, *mail_certificate)
    standin.start()
    yield standin
    standin.stop()


@pytest.fixture
def email_on(
    mail_server: Any, mail_certificate: tuple[Path, Path], monkeypatch: pytest.MonkeyPatch
) -> Any:
    """Email switched on, as a server whose four settings are set has it
    (D-122), with `mail_server` as its mail server. The test environment,
    like every environment, has email off by default.

    MarkX counts by the hours of the clock, and many of these tests ask until
    they are refused: none starts in the last seconds of an hour."""
    from pydantic import SecretStr

    from markx.accounts import email_links, passwords, telegram_removal
    from markx.core.config import get_config
    from markx.kept import news as kept_news
    from markx.notifications import delivery, email, order_email, reach, security
    from markx.offers import reminders
    from markx.ops import checks, email_test, retention, staff_news
    from markx.ops import router as ops_router

    left = 3600 - time.time() % 3600
    if left < 20:
        time.sleep(left + 0.1)
    config = get_config().model_copy(
        update={
            "email_address": TEST_MAILBOX,
            "email_smtp_server": "localhost",
            "email_smtp_port": mail_server.port,
            "email_smtp_password": SecretStr(TEST_MAILBOX_PASSWORD),
            "email_timeout_seconds": 5.0,
        }
    )
    modules = (
        email, email_links, passwords, security, checks, email_test, retention, telegram_removal,
        reminders, staff_news, delivery, order_email, reach, ops_router, kept_news,
    )  # fmt: skip
    for module in modules:
        monkeypatch.setattr(module, "get_config", lambda: config)
    monkeypatch.setenv("SSL_CERT_FILE", str(mail_certificate[0]))
    return mail_server


class ApiClient:
    """Behaves like the web app: sends the MarkX client header on every request
    and echoes the CSRF cookie back as a header on requests that change data."""

    def __init__(
        self,
        *,
        send_client_header: bool = True,
        send_csrf: bool = True,
        ip: str = "203.0.113.10",
    ) -> None:
        # A documentation-range address (RFC 5737), so address-based rules run.
        self.http = TestClient(app, raise_server_exceptions=False, client=(ip, 50000))
        self.send_client_header = send_client_header
        self.send_csrf = send_csrf

    def request(self, method: str, path: str, **kwargs: Any) -> Any:
        headers = dict(kwargs.pop("headers", None) or {})
        if self.send_client_header:
            headers.setdefault("X-MarkX-Client", "web")
        # As a page reads it: over HTTPS by its bound name, and by no other (D-197).
        secure = str(self.http.base_url).startswith("https:")
        csrf = self.http.cookies.get("__Host-csrf" if secure else "markx_csrf")
        if self.send_csrf and csrf and method.upper() not in {"GET", "HEAD", "OPTIONS"}:
            headers.setdefault("X-CSRF-Token", csrf)
        if not path.startswith("/"):
            path = "/" + path
        return self.http.request(method, f"/api/v1{path}", headers=headers, **kwargs)

    def get(self, path: str, **kwargs: Any) -> Any:
        return self.request("GET", path, **kwargs)

    def post(self, path: str, **kwargs: Any) -> Any:
        return self.request("POST", path, **kwargs)

    def patch(self, path: str, **kwargs: Any) -> Any:
        return self.request("PATCH", path, **kwargs)

    def put(self, path: str, **kwargs: Any) -> Any:
        return self.request("PUT", path, **kwargs)

    def delete(self, path: str, **kwargs: Any) -> Any:
        return self.request("DELETE", path, **kwargs)

    # -- helpers -----------------------------------------------------------

    def sign_in(self, phone: str, language: str = "en") -> dict[str, Any]:
        """The real sign-in: ask for a code, read it from the fake SMS inbox, verify it.
        A test that signs one number in twice is a person coming back later,
        so the resend cooldown (D-089) is let pass first; its own tests in
        test_sms_cooldown.py call the route directly."""
        let_resend_cooldown_pass(phone)
        response = self.post("/auth/otp/request", json={"phone": phone, "language": language})
        assert response.status_code == 200, response.text
        code = latest_code(phone)
        response = self.post("/auth/otp/verify", json={"phone": phone, "code": code})
        assert response.status_code == 200, response.text
        return dict(response.json())


def let_resend_cooldown_pass(phone: str) -> None:
    """Move a number's earlier SMS delivery records back by a day, as if the
    person came back later. Nothing else about them changes."""
    from markx.core.phone import normalize_phone
    from markx.notifications.sms import phone_reference

    with get_session_factory()() as session:
        session.execute(
            text(
                "update sms_messages set created_at = created_at - interval '1 day' "
                "where phone_ref = :ref"
            ),
            {"ref": phone_reference(normalize_phone(phone))},
        )
        session.commit()


def latest_code(phone: str) -> str:
    from markx.core.phone import normalize_phone

    messages = read_dev_sms_inbox(normalize_phone(phone))
    assert messages, f"no SMS was sent to {phone}"
    digits = [part.strip(".።፦:") for part in messages[-1]["text"].replace("፦", " ").split()]
    codes = [d for d in digits if len(d) == 6 and d.isdigit()]
    assert codes, messages[-1]["text"]
    return codes[0]


@pytest.fixture
def client() -> ApiClient:
    return ApiClient()


@pytest.fixture
def make_client() -> Any:
    """A factory, for tests that need several independent visitors."""
    return ApiClient


def wait_for_the_edge(now: Callable[[], float], sleep: Callable[[float], None]) -> None:
    while (left := QUARTER - now() % QUARTER) < BEFORE_THE_EDGE:
        sleep(min(left + 0.01, 1))


@pytest.fixture(autouse=True)
def _not_over_the_edge_of_a_quarter() -> None:
    """Tries are counted in quarters and hours by the clock (`ratelimit`). A test that makes five wrong
    ones at 04:44:59 and the next at 04:45:00 would meet a count that has just begun anew: it begins
    after the edge. It costs some seconds four times an hour, and no test looks at less."""
    wait_for_the_edge(time.time, time.sleep)


@pytest.fixture
def frozen_minute(monkeypatch: pytest.MonkeyPatch) -> None:
    """Hold the rate-limit clock still, so a test never straddles the edge of
    a one-minute window."""
    from markx.core import ratelimit

    moment = datetime(2026, 11, 17, 10, 30, 15, tzinfo=UTC)

    class Frozen(datetime):
        @classmethod
        def now(cls, tz: Any = None) -> Frozen:  # type: ignore[override]
            return cls.fromtimestamp(moment.timestamp(), tz)

    monkeypatch.setattr(ratelimit, "datetime", Frozen)


def error_code(response: Any) -> str:
    return str(response.json()["error"]["code"])
