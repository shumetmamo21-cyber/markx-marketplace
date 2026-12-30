"""D-193: the five exports are written line by line, and hold exactly what they held before."""

from __future__ import annotations

import contextlib
from datetime import datetime
from typing import Any

import anyio
import pytest
from sqlalchemy import func, select, text
from sqlalchemy.exc import InternalError
from sqlalchemy.orm import Session as DbSession
from starlette.requests import ClientDisconnect

from markx.accounts.models import StaffRole
from markx.audit.models import AuditLog
from markx.audit.service import Actor
from markx.core.db import get_engine, read_as_of_now
from markx.exports import service
from markx.exports.router import Download
from markx.orders.deadlines import ADDIS_ABABA
from markx.payments.models import CommissionRule
from tests.api.test_reviews import Bought
from tests.bazaar import Bazaar
from tests.factories import staff_client


@pytest.fixture
def sold(db: DbSession) -> Bazaar:
    market = Bazaar(db)
    db.add(CommissionRule(scope="default", payment_kind="direct", rate_bps=300))
    db.commit()
    for _ in range(3):
        Bought(market, [(market.a128, 1), (market.b128, 1)])
    return market


def _today() -> service.Period:
    day = datetime.now(ADDIS_ABABA).date()
    return service.period(day, day)


def _file(client: Any, kind: str) -> Any:
    day = str(_today().first_day)
    answer = client.get(f"/admin/exports/{kind}", params={"first_day": day, "last_day": day})
    assert answer.status_code == 200, answer.text
    return answer


@pytest.mark.parametrize("kind", service.KINDS)
def test_a_file_is_the_same_whatever_is_read_at_a_time(
    sold: Bazaar, db: DbSession, monkeypatch: pytest.MonkeyPatch, kind: str
) -> None:
    finance = staff_client(db, "0911000304", StaffRole.FINANCE)
    whole = _file(finance, kind)
    monkeypatch.setattr(service, "ROWS_AT_ONCE", 1)
    in_ones = _file(finance, kind)
    assert in_ones.content == whole.content
    lines = whole.content.decode("utf-8-sig").splitlines()
    assert whole.content.startswith(b"\xef\xbb\xbf")
    assert whole.content.endswith(b"\r\n")
    # The number that is said and written down is that of the lines below the first.
    assert int(in_ones.headers["x-export-rows"]) == len(lines) - 1
    db.rollback()
    noted = db.scalars(
        select(AuditLog.after).where(AuditLog.action == "data.export").order_by(AuditLog.id)
    ).all()
    assert [one["rows"] for one in noted] == [len(lines) - 1] * 2  # type: ignore[index]
    if kind in ("fees", "ledger", "seller-orders"):
        assert len(lines) - 1 >= 6


def test_a_file_comes_in_pieces_and_all_of_it_as_of_one_moment(
    sold: Bazaar, db: DbSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(service, "ROWS_AT_ONCE", 2)
    made = service.export(db, Actor.system(), "seller-orders", _today())
    db.commit()
    assert made.rows == 6
    pieces = [next(made.lines)]
    assert pieces[0].count(b"\r\n") == 3  # the header and two orders
    # Somebody orders while it is downloaded: it is in no file whose number was said already.
    Bought(sold, [(sold.a128, 1)])
    pieces += list(made.lines)
    assert len(pieces) == 3
    assert b"".join(pieces).count(b"\r\n") == 1 + made.rows


def test_whoever_breaks_off_a_download_leaves_no_connection_behind(
    sold: Bazaar, db: DbSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(service, "ROWS_AT_ONCE", 1)
    ours = text(
        "select count(*) from pg_stat_activity where datname = current_database()"
        " and state = 'idle in transaction' and pid <> pg_backend_pid()"
    )
    made = service.export(db, Actor.system(), "fees", _today())
    db.commit()
    next(made.lines)
    with get_engine().connect() as other:
        assert other.scalar(ours) == 1
        other.rollback()
        made.lines.close()
        assert other.scalar(ours) == 0


def test_what_reads_for_a_download_writes_nothing(db: DbSession) -> None:
    with read_as_of_now() as reading:
        assert reading.scalar(select(func.count()).select_from(AuditLog)) == 0
        with pytest.raises(InternalError):
            reading.execute(text("delete from outbox"))


@pytest.mark.parametrize("how", ["the network breaks", "the browser goes"])
def test_the_page_that_gives_it_out_closes_it_too(
    sold: Bazaar, db: DbSession, monkeypatch: pytest.MonkeyPatch, how: str
) -> None:
    """As a server sees it: the first piece went out, and then nobody was there any more."""
    monkeypatch.setattr(service, "ROWS_AT_ONCE", 1)
    made = service.export(db, Actor.system(), "fees", _today())
    db.commit()
    sent: list[bytes] = []
    gone = anyio.Event()

    async def send(message: Any) -> None:
        if message["type"] == "http.response.body":
            sent.append(message["body"])
            if how == "the network breaks":
                raise OSError("broken pipe")
            gone.set()
            await anyio.sleep(0.2)

    async def receive() -> Any:
        await gone.wait()
        return {"type": "http.disconnect"}

    async def give() -> None:
        with contextlib.suppress(OSError, ClientDisconnect):
            await Download(made.lines)(
                {"type": "http", "asgi": {"spec_version": "2.3"}}, receive, send
            )

    anyio.run(give)
    assert len(sent) == 1
    with pytest.raises(StopIteration):
        next(made.lines)
