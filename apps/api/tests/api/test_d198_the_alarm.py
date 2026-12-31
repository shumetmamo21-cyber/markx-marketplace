"""D-198: an alarm comes when nothing of the last minutes has arrived at the backups' store for 15
minutes, or when a piece is missing. Every test fails on the code before D-198."""

from __future__ import annotations

import json
from datetime import datetime, timedelta
from typing import Any

import pytest
from sqlalchemy import Engine, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session as DbSession

from markx.core.config import get_config
from markx.ops import checks
from tests.api.test_backup_monitoring import NOW, _run, _watch


@pytest.fixture
def watched(monkeypatch: pytest.MonkeyPatch) -> None:
    config = get_config().model_copy(update={"backup_monitoring": "on", "minutes": "on"})
    monkeypatch.setattr(checks, "get_config", lambda: config)


def _stands(engine: Engine, **fields: Any) -> None:
    row = {
        "id": 1, "began_at": NOW - timedelta(days=9), "last_arrived_at": NOW - timedelta(minutes=2),
        "base_at": NOW - timedelta(hours=3), "gap_since": None, "waiting": 0, "error_code": None,
    } | fields  # fmt: skip
    with engine.begin() as conn:
        conn.execute(text("delete from backup_minutes"))
        conn.execute(
            text(
                f"insert into backup_minutes ({', '.join(row)}) values ({', '.join(':' + k for k in row)})"
            ),
            row,
        )


def _minutes(db: DbSession, now: datetime = NOW) -> dict[str, str]:
    found = _watch(db, now)
    return {k: v.severity for k, v in found.items() if k.startswith("backup.minutes")}


@pytest.mark.usefixtures("watched")
def test_an_alarm_after_15_minutes_and_quiet_as_soon_as_something_arrives(
    db: DbSession, migrator_engine: Engine
) -> None:
    _stands(migrator_engine)
    assert _minutes(db) == {}
    _stands(migrator_engine, last_arrived_at=NOW - timedelta(minutes=15))
    assert _minutes(db) == {}
    _stands(
        migrator_engine, last_arrived_at=NOW - timedelta(minutes=16), waiting=8, error_code="destination:timeout",
    )  # fmt: skip
    assert _minutes(db) == {"backup.minutes_late": "critical"}
    said = _watch(db)["backup.minutes_late"].summary
    assert "for 16 minutes" in said
    assert "8 piece(s) wait" in said
    _stands(migrator_engine)
    assert _minutes(db) == {}


@pytest.mark.usefixtures("watched")
def test_a_server_that_never_sent_anything_is_an_alarm_too(
    db: DbSession, migrator_engine: Engine
) -> None:
    _stands(
        migrator_engine, began_at=NOW - timedelta(minutes=5), last_arrived_at=None, base_at=None
    )
    assert _minutes(db) == {}
    _stands(
        migrator_engine, began_at=NOW - timedelta(minutes=20), last_arrived_at=None, base_at=None
    )
    assert _minutes(db) == {"backup.minutes_late": "critical"}
    with migrator_engine.begin() as conn:
        conn.execute(text("delete from backup_minutes"))
    assert _minutes(db) == {"backup.minutes_late": "critical"}


@pytest.mark.usefixtures("watched")
def test_a_missing_piece_and_an_old_copy_are_said(db: DbSession, migrator_engine: Engine) -> None:
    _stands(migrator_engine, gap_since=NOW - timedelta(minutes=10))
    assert _minutes(db) == {"backup.minutes_gap": "warning"}
    _stands(migrator_engine, gap_since=NOW - timedelta(hours=3), base_at=NOW - timedelta(days=4))
    assert _minutes(db) == {
        "backup.minutes_gap": "critical", "backup.minutes_base_old": "warning",
    }  # fmt: skip


@pytest.mark.usefixtures("watched")
def test_the_weekly_look_says_when_a_minute_could_not_be_brought_back(
    db: DbSession, migrator_engine: Engine
) -> None:
    _stands(migrator_engine)
    _run(
        migrator_engine, kind="verify", status="failed", verified=False,
        error_code="a_piece_of_the_minutes_is_missing", error_summary="piece 0000000100000000000000FE: missing",
    )  # fmt: skip
    found = _watch(db)
    assert "backup.minutes_damaged" in found
    assert "backup.set_damaged" not in found
    assert "0000000100000000000000FE" in found["backup.minutes_damaged"].summary


@pytest.mark.usefixtures("watched")
def test_a_hole_behind_which_a_newer_copy_was_taken_is_said_more_mildly(
    db: DbSession, migrator_engine: Engine
) -> None:
    _stands(migrator_engine)
    problem = "piece 0000000100000000000000FE: missing, before a newer whole copy"
    _run(
        migrator_engine, kind="verify", status="failed", verified=False, error_summary=problem,
        error_code="a_piece_of_the_minutes_is_missing", details=json.dumps({"minutes": {"problems": [problem]}}),
    )  # fmt: skip
    found = _watch(db)["backup.minutes_damaged"]
    assert found.severity == "warning"
    assert "Everything since the newest whole copy is there" in found.summary


@pytest.mark.usefixtures("watched")
def test_a_first_whole_copy_that_never_comes_is_an_alarm(
    db: DbSession, migrator_engine: Engine
) -> None:
    """Pieces arrive every two minutes, and not one of them could be used."""
    fresh = {"base_at": None, "base_error_code": "base:RuntimeError"}
    _stands(migrator_engine, began_at=NOW - timedelta(hours=1), **fresh)
    assert _minutes(db) == {}
    _stands(migrator_engine, began_at=NOW - timedelta(hours=3), **fresh)
    assert _minutes(db) == {"backup.minutes_no_base": "critical"}
    assert "base:RuntimeError" in _watch(db)["backup.minutes_no_base"].summary


def test_where_it_is_switched_off_nobody_is_woken(
    db: DbSession, migrator_engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    config = get_config().model_copy(update={"backup_monitoring": "on", "minutes": "off"})
    monkeypatch.setattr(checks, "get_config", lambda: config)
    _stands(migrator_engine, last_arrived_at=NOW - timedelta(days=2))
    assert _minutes(db) == {}


def test_the_application_may_only_read_it(db: DbSession, migrator_engine: Engine) -> None:
    _stands(migrator_engine)
    assert db.scalar(text("select waiting from backup_minutes")) == 0
    for wrong in ("update backup_minutes set waiting = 1", "delete from backup_minutes"):
        with pytest.raises(DBAPIError):
            db.execute(text(wrong))
        db.rollback()
