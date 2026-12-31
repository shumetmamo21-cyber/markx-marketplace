"""MarkX as it runs in production, on this machine: its own database built from nothing, the
program behind its calls, the worker, and the pretend Telegram and mail server around them.

SMS is off, as in production (D-101): people come in with Telegram or by email.
"""

from __future__ import annotations

import os
import subprocess
import tempfile
from dataclasses import replace
from datetime import datetime, timedelta
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from play.clock import Clock
    from play.outside import Mail, Telegram

API = Path(__file__).resolve().parents[1]
DATABASE = "markx_play"
BOT = "markx_play_bot"
WEBHOOK_SECRET = "play-only-webhook-secret-0123456789abcdefghij"  # noqa: S105 (made up)
MAILBOX = "markx-play@mail.example"
MAILBOX_PASSWORD = "abcdefghijklmnop"  # noqa: S105 (made up)
ORIGIN = "http://testserver"


def _server(name: str, default: str) -> str:
    return os.environ.get(f"MARKX_TEST_{name}", default)


def _url(role: str) -> str:
    host, port = _server("PGHOST", "127.0.0.1"), _server("PGPORT", "5432")
    return f"postgresql+psycopg://{role}:{role}_dev-only@{host}:{port}/{DATABASE}"


def _superuser() -> dict[str, str]:
    return {
        **os.environ,
        "PGHOST": _server("PGHOST", "127.0.0.1"), "PGPORT": _server("PGPORT", "5432"),
        "PGUSER": _server("PGUSER", "postgres"),
        "PGPASSWORD": _server("PGPASSWORD", "postgres_dev_only"),
    }  # fmt: skip


def _psql(database: str, *sql: str) -> None:
    for one in sql:
        done = subprocess.run(  # noqa: S603
            ["psql", "-v", "ON_ERROR_STOP=1", "-q", "-d", database, "-c", one],  # noqa: S607
            env=_superuser(), capture_output=True, text=True, check=False,
        )  # fmt: skip
        assert done.returncode == 0, done.stderr


class World:
    """There is one in a process: MarkX reads its configuration once."""

    clock: Clock
    telegram: Telegram
    mail: Mail

    def __init__(self) -> None:
        from tests.standins.smtp import SmtpStandIn, make_certificate

        self.folder = Path(tempfile.mkdtemp(prefix="markx-play-"))
        # Before the clock is moved: TLS keeps the real time.
        certificate, key = make_certificate(self.folder / "mail")
        self.smtp = SmtpStandIn(MAILBOX, MAILBOX_PASSWORD, certificate, key)
        port = self.smtp.start()
        os.environ.update(
            MARKX_ENV="test",
            MARKX_DATABASE_URL=_url("markx_app"),
            MARKX_MIGRATION_DATABASE_URL=_url("markx_migrator"),
            MARKX_STORAGE_DIR=str(self.folder / "storage"),
            MARKX_PUBLIC_ORIGIN=ORIGIN,
            MARKX_LOG_LEVEL="ERROR",
            MARKX_SMS_PROVIDER="off",
            MARKX_TELEGRAM_BOT_TOKEN="123456:PLAY-ONLY-not-a-real-token",  # noqa: S106 (made up)
            MARKX_TELEGRAM_PUSH_PROVIDER="bot_api",
            MARKX_TELEGRAM_LINKING_ENABLED="true",
            MARKX_TELEGRAM_BOT_USERNAME=BOT,
            MARKX_TELEGRAM_WEBHOOK_SECRET=WEBHOOK_SECRET,
            MARKX_EMAIL_ADDRESS=MAILBOX,
            MARKX_EMAIL_SMTP_SERVER="localhost",
            MARKX_EMAIL_SMTP_PORT=str(port),
            MARKX_EMAIL_SMTP_PASSWORD=MAILBOX_PASSWORD,
            MARKX_EMAIL_TIMEOUT_SECONDS="5",
            SSL_CERT_FILE=str(certificate),
        )
        self._build_the_database()
        self._open()

    def _build_the_database(self) -> None:
        from play.clock import IN_THE_DATABASE

        _psql("postgres", f"drop database if exists {DATABASE} with (force)")
        subprocess.run(  # noqa: S603
            [str(API.parents[1] / "infra" / "postgres" / "bootstrap.sh"), DATABASE],
            check=True, env=_superuser(), capture_output=True,
        )  # fmt: skip
        _psql(
            DATABASE,
            IN_THE_DATABASE,
            # The play's own `now()` comes before PostgreSQL's.
            f"alter database {DATABASE} set search_path to public, pg_catalog",
            # It is thrown away: no write waits for the disk.
            f"alter database {DATABASE} set synchronous_commit to off",
        )
        from alembic import command
        from alembic.config import Config

        config = Config()
        config.set_main_option("script_location", str(API / "migrations"))
        command.upgrade(config, "head")

    def _open(self) -> None:
        from sqlalchemy import create_engine

        from markx import registry  # noqa: F401
        from markx.core.db import get_engine
        from markx.worker.jobs import JOBS
        from play.clock import Clock
        from play.outside import Mail, Telegram

        # The superuser moves the clock; the program itself cannot.
        superuser = _superuser()
        self.engine = create_engine(
            f"postgresql+psycopg://{superuser['PGUSER']}:{superuser['PGPASSWORD']}"
            f"@{superuser['PGHOST']}:{superuser['PGPORT']}/{DATABASE}"
        )
        # Before each use of a connection MarkX asks whether the database is still there. Here it
        # stands beside the program and never goes away (D-196).
        get_engine().pool._pre_ping = False
        self.clock = Clock(self.engine)
        self.telegram = Telegram(self.clock.now, BOT)
        self.mail = Mail(self.smtp, self.clock.now)
        self._listen()
        self.passes = 0
        # All of MarkX's jobs. Two come less often here than in life, because they are most of the
        # work and change nothing that the book holds: the hourly look over the whole search, which
        # finds nothing to do while every change is taken over at once, and the watch over the server.
        seldom = {"search.rebuild_all": timedelta(days=10), "ops.watch": timedelta(hours=2)}
        # Each a second sooner: the worker passes on the full minute, and a job must not miss its
        # turn because the last one began some millionths of a second later.
        self.jobs = tuple(
            replace(job, every=seldom.get(job.name, job.every) - timedelta(seconds=1))
            for job in JOBS
        )
        # When the worker passed, and whether Telegram and the mail server took anything then.
        self.passed: list[tuple[datetime, bool, bool]] = []
        self.trouble: list[str] = []
        # The worker stands still until then.
        self.still_until: datetime | None = None

    def _listen(self) -> None:
        """Telegram's place, and which news each message is: MarkX's own name for it goes along
        with its words here, and nowhere else."""
        from markx.kept import texts as kept_texts
        from markx.notifications import email_texts, push
        from markx.ops import telegram_setup
        from play.outside import kind_now

        push.UrllibTransport = lambda: self.telegram  # type: ignore[assignment, attr-defined, misc]

        def asked(_: Any, method: str, params: dict[str, Any] | None = None) -> Any:
            return self.telegram.asked(method, params)

        # The worker asks about its bot by itself (D-202): here too, and never the real Telegram.
        telegram_setup.BotApi.call = asked  # type: ignore[assignment, method-assign]
        real = push.BotApiPushSender.send

        def send(sender: Any, *, template: str, **more: Any) -> Any:
            token = kind_now.set(template)
            try:
                return real(sender, template=template, **more)
            finally:
                kind_now.reset(token)

        push.BotApiPushSender.send = send  # type: ignore[assignment, method-assign]

        def noting(module: Any, name: str, kind: str | None = None) -> None:
            made = getattr(module, name)

            def wrapped(*args: Any, **named: Any) -> Any:
                return self.mail.writes(made(*args, **named), kind or str(named["template"]))

            setattr(module, name, wrapped)

        noting(email_texts, "order_email")
        noting(kept_texts, "news_email")
        noting(kept_texts, "link_email", "kept.link")
        noting(kept_texts, "lost_email", "kept.lost")
        noting(email_texts, "staff_email", "staff.waiting")
        noting(email_texts, "prices_email")

    # -- the worker ----------------------------------------------------------------------------

    def _stands_still(self, now: datetime) -> bool:
        if self.still_until is not None and now >= self.still_until:
            self.still_until = None
        return self.still_until is not None

    def deliver(self) -> None:
        """The messages that wait, and what they lead to. In life the worker comes back every few
        seconds, so here they go out after everything that somebody does."""
        from markx.worker import outbox

        now = self.clock.now()
        if self._stands_still(now):
            return
        self.passed.append((now, not self.telegram.away, not self.mail.away))
        while True:
            report = outbox.drain(self.clock.now(), limit=None)
            if report.failed:
                self.trouble.append(f"{report.failed} messages given up at {now}")
            if not report.done:
                break
        self.mail.fetch()

    def work(self) -> datetime | None:
        """A whole pass, with the jobs: when it began, or None while the worker stands still."""
        from markx.worker import runner

        now = self.clock.now()
        if self._stands_still(now):
            return None
        report = runner.run_once(outbox_limit=0, jobs=self.jobs)
        self.passes += 1
        self.trouble += [f"{o.name}: {o.error}" for o in report.jobs if not o.ok]
        if report.drain_error:
            self.trouble.append(report.drain_error)
        self.deliver()
        return now

    def stand_still(self, span: timedelta) -> None:
        self.still_until = self.clock.now() + span

    def close(self) -> None:
        self.clock.stop()
        self.smtp.stop()
