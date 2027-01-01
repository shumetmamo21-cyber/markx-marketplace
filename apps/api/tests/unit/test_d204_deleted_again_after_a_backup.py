"""D-204: the list of who was deleted, beside the backups. All of it is new."""

from __future__ import annotations

import json
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from psycopg import errors

from markx.backup import crypto, gone
from markx.backup.destination import DestinationError, DestinationUnavailable, LocalDestination

KEYS = crypto.generate_keys()
OTHER = crypto.generate_keys()
NOW = datetime(2027, 1, 22, 9, 0, tzinfo=UTC)


class Database:
    """What `account_deletions` answers."""

    def __init__(self) -> None:
        self.rows: list[tuple[uuid.UUID | None, uuid.UUID | None, datetime]] | None = []

    def connect(self, *_: object, **__: object) -> Database:
        return self

    def __enter__(self) -> Database:
        return self

    def __exit__(self, *_: object) -> None: ...

    def execute(self, query: str) -> Any:
        assert "done_at is not null" in query
        if self.rows is None:
            raise errors.UndefinedTable("account_deletions")
        return SimpleNamespace(fetchall=lambda: list(self.rows or []))


class World:
    def __init__(self, folder: Path) -> None:
        self.database = Database()
        self.store = LocalDestination(folder / "store", prefix="markx/production")
        self.ctx: Any = SimpleNamespace(
            config=SimpleNamespace(database="markx", work_dir=folder / "work"),
            server=self.database, destination=self.store, recipient=KEYS.recovery.recipient,
            signing=KEYS.signing, clock=lambda: NOW,
        )  # fmt: skip
        self.lists = gone.Gone(self.ctx)

    def everyone(self) -> gone.Everyone:
        return gone.everyone(
            self.store,
            keys={KEYS.recovery.key_id: KEYS.recovery},
            signers=[KEYS.signing.signer],
        )


@pytest.fixture
def world(tmp_path: Path) -> World:
    return World(tmp_path)


def test_a_list_goes_out_when_somebody_was_deleted_and_only_then(world: World) -> None:
    world.database.rows = None  # a database from before
    assert world.lists.turn() is False
    world.database.rows = []
    assert world.lists.turn() is False
    who, order = uuid.uuid4(), uuid.uuid4()
    world.database.rows = [(who, None, NOW)]
    assert world.lists.turn() is True
    assert world.lists.turn() is False
    world.database.rows.append((None, order, NOW + timedelta(minutes=1)))
    assert world.lists.turn() is True
    # A start of the service sends nothing twice.
    assert gone.Gone(world.ctx).turn() is True
    files = list(world.store.list(gone.PREFIX))
    assert len(files) == 2
    for one in files:  # nobody reads in the store who it was
        assert str(who) not in world.store.read_bytes(one.key, limit=10**6).decode()
    found = world.everyone()
    assert (found.lists, found.unreadable) == (2, [])
    assert found.lines == [
        {"user_id": str(who), "done_at": NOW.isoformat()},
        {"order_id": str(order), "done_at": (NOW + timedelta(minutes=1)).isoformat()},
    ]


def test_a_database_that_came_back_and_knows_fewer_takes_nobody_off_the_list(world: World) -> None:
    first, second = uuid.uuid4(), uuid.uuid4()
    world.database.rows = [(first, None, NOW), (second, None, NOW + timedelta(hours=1))]
    world.lists.turn()
    # An older backup is brought back: it knows the first only.
    world.database.rows = [(first, None, NOW)]
    gone.Gone(world.ctx).turn()
    assert [line["user_id"] for line in world.everyone().lines] == [str(first), str(second)]


def test_a_list_that_is_not_ours_deletes_nobody_and_stops_nothing(
    world: World, tmp_path: Path
) -> None:
    mine = uuid.uuid4()
    world.database.rows = [(mine, None, NOW)]
    world.lists.turn()
    stranger: Any = SimpleNamespace(recipient=KEYS.recovery.recipient, signing=OTHER.signing)
    foreign = gone.seal([{"user_id": str(uuid.uuid4()), "done_at": NOW.isoformat()}], stranger, NOW)
    real = json.loads(
        gone.seal([{"user_id": str(mine), "done_at": NOW.isoformat()}], world.ctx, NOW)
    )
    for name, data in {
        "a-stranger": foreign,
        "nonsense": b"{",
        "changed": json.dumps({**real, "number": 7}).encode(),
    }.items():
        path = tmp_path / name
        path.write_bytes(data)
        world.store.put_file(
            f"{gone.PREFIX}{name}.json", path, gone.hashlib.sha256(data).hexdigest()
        )
    found = world.everyone()
    assert [line["user_id"] for line in found.lines] == [str(mine)]
    assert len(found.unreadable) == 3


def test_a_store_that_does_not_answer_stops_everything_and_a_large_file_nothing(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Else people who were deleted would be back, and nobody would know."""
    world.database.rows = [(uuid.uuid4(), None, NOW)]
    world.lists.turn()

    def reads(why: DestinationError) -> None:
        def read(*_: object, **__: object) -> bytes:
            raise why

        monkeypatch.setattr(world.store, "read_bytes", read)

    reads(DestinationError("object_too_large"))
    found = world.everyone()
    assert (found.lines, len(found.unreadable)) == ([], 1)
    for why in (DestinationUnavailable("connection_lost"), DestinationError("access_denied")):
        reads(why)
        with pytest.raises(DestinationError):
            world.everyone()
