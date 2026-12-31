"""D-198: every change of the database leaves this server within minutes, and a day without an answer
from the backups' store loses nothing. The pieces here are made up; the real database is in
`infra/backup/minutes-drill.sh`. Every test fails on the code before D-198."""

from __future__ import annotations

import io
import json
import os
import shutil
import subprocess
import tarfile
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from markx.backup import crypto, minutes, minutes_back
from markx.backup.destination import DestinationUnavailable, LocalDestination, RemoteObject
from markx.backup.minutes import Minutes, following, look_through, missing_between, piece_key

ROOT = Path(__file__).resolve().parents[4]
ARCHIVE = ROOT / "infra/postgres/archive.sh"
KEYS = crypto.generate_keys()
SYSTEM = 7_300_000_000_000_000_001
FIRST = "0000000100000000000000FD"
BEGAN = datetime(2027, 1, 20, 8, 0, tzinfo=UTC)


class Store(LocalDestination):
    """A folder, which does not answer while `away`."""

    away = False

    def put_file(self, key: str, path: Path, sha256: str) -> RemoteObject:
        if self.away:
            raise DestinationUnavailable("timeout")
        if self.head(key) is not None:
            raise minutes.VerificationFailed("object_exists", key)  # as Google says it
        return super().put_file(key, path, sha256)

    def head(self, key: str) -> RemoteObject | None:
        if self.away:
            raise DestinationUnavailable("timeout")
        return super().head(key)


class Database:
    """What the service writes for the watch, and the piece that is being written."""

    def __init__(self) -> None:
        self.told: list[dict[str, Any]] = []
        self.piece = FIRST

    def connect(self, *_: Any, **__: Any) -> Database:
        return self

    def __enter__(self) -> Database:
        return self

    def __exit__(self, *_: object) -> None:
        pass

    def execute(self, query: str, params: dict[str, Any] | None = None) -> Any:
        if params is not None:
            self.told.append(params)
        return SimpleNamespace(fetchone=lambda: (self.piece,))

    def child_environment(self) -> dict[str, str]:
        return {"PATH": os.environ["PATH"]}


class World:
    def __init__(self, folder: Path) -> None:
        self.folder, self.now = folder, BEGAN
        self.store = Store(folder / "store", prefix="markx/production")
        self.database = Database()
        self.copies = folder / "data"
        self.copies.mkdir()
        (self.copies / "PG_VERSION").write_text("17\n")
        (self.copies / "base").mkdir()
        (self.copies / "base" / "1").write_bytes(b"\0" * 3_000_000 + b"orders")
        config = SimpleNamespace(
            work_dir=folder / "backups", database="markx", release="abc", copier="a-password",
            pg_basebackup_command=f"{folder}/pg_basebackup", minutes="on",
        )  # fmt: skip
        program = folder / "pg_basebackup"
        program.write_text(
            f'#!/bin/sh\n[ "$PGUSER" = markx_copier ] && exec tar -C {self.copies} -cf - .\nexit 1\n'
        )
        program.chmod(0o755)
        self.ctx: Any = SimpleNamespace(
            config=config, server=self.database, destination=self.store,
            recipient=KEYS.recovery.recipient, signing=KEYS.signing, clock=lambda: self.now,
        )  # fmt: skip
        self.minutes = Minutes.open(self.ctx)

    def piece(self, name: str, what: bytes = b"", *, system: int = SYSTEM) -> None:
        """As the database puts it there: the first bytes say of which database it is."""
        head = b"\x16\xd1" + b"\0" * 22 + system.to_bytes(8, "little")
        path = self.minutes.raw / name
        path.write_bytes((head + what).ljust(200_000, b"\0"))
        os.utime(path, (self.now.timestamp(), self.now.timestamp()))

    def there(self) -> list[str]:
        folder = self.folder / "store/markx/production/minutes" / str(SYSTEM) / "wal"
        return sorted(p.name for p in folder.rglob("*") if p.is_file()) if folder.exists() else []

    def look(self, days: float = 7) -> minutes.Look:
        found = look_through(self.store, KEYS.signing, since=self.now - timedelta(days=days))
        assert found is not None
        return found


@pytest.fixture
def world(tmp_path: Path) -> World:
    return World(tmp_path)


def _names(count: int, first: str = FIRST) -> list[str]:
    out = [first]
    while len(out) < count:
        out.append(following(out[-1]))
    return out


# -- pieces ----------------------------------------------------------------------------------


def test_the_names_of_pieces_follow_each_other_as_postgresql_counts() -> None:
    assert _names(4) == [
        "0000000100000000000000FD", "0000000100000000000000FE", "0000000100000000000000FF",
        "000000010000000100000000",
    ]  # fmt: skip
    there = set(_names(4)) - {"0000000100000000000000FF"}
    assert missing_between(FIRST, "000000010000000100000000", there) == ["0000000100000000000000FF"]


def test_a_piece_arrives_sealed_signed_and_small_and_the_raw_one_is_gone(world: World) -> None:
    world.piece(FIRST, b"an order of Almaz")
    world.minutes.turn()
    assert world.there() == [FIRST]
    assert list(world.minutes.raw.iterdir()) == list(world.minutes.waiting.iterdir()) == []
    sealed = world.store.read_bytes(piece_key(str(SYSTEM), FIRST), limit=1_000_000)
    assert b"Almaz" not in sealed
    assert len(sealed) < 2_000  # what is empty in it takes no room
    signers = [KEYS.signing.signer]
    head = minutes.check_sealed(io.BytesIO(sealed), signers, name=FIRST)
    assert (head["name"], head["system"], head["made_at"]) == (
        FIRST,
        str(SYSTEM),
        BEGAN.isoformat(),
    )
    # Changed by one bit, as another piece, or signed by somebody else, it is refused.
    for wrong, who, name in (
        (sealed[:-1] + bytes([sealed[-1] ^ 1]), signers, FIRST),
        (sealed, signers, following(FIRST)),
        (sealed, [crypto.generate_keys().signing.signer], FIRST),
        (b"nonsense\n", signers, FIRST), (b"", signers, FIRST), (sealed[:-5], signers, FIRST),
    ):  # fmt: skip
        with pytest.raises(minutes.PieceRefused):
            minutes.check_sealed(io.BytesIO(wrong), who, name=name)
    assert world.database.told[-1]["last_piece"] == FIRST
    assert world.database.told[-1]["last_arrived_at"] == BEGAN.isoformat()


def test_a_day_without_an_answer_loses_nothing_and_takes_little_room(world: World) -> None:
    """The founder's own question: Google does not answer for a whole day."""
    world.store.away = True
    names = _names(720)  # one every two minutes
    for name in names:
        world.piece(name, os.urandom(500))
        world.minutes.turn()
        world.now += timedelta(minutes=2)
    state = world.minutes.state
    assert (world.there(), state.waiting, state.gap_since) == ([], 720, None)
    assert state.error == "destination:timeout"
    assert state.waiting_bytes < 720 * 2_500  # and not 720 times the size of a piece
    # The service was started again in between: what waits, waits.
    world.minutes = Minutes.open(world.ctx)
    world.store.away = False
    world.minutes.turn()
    assert world.there() == names
    assert world.minutes.state.waiting == 0
    assert world.minutes.state.error is None


def test_a_piece_that_was_sent_twice_is_there_once_and_one_that_is_not_ours_is_said(
    world: World,
) -> None:
    """The service stopped after a piece arrived and before it could note it."""
    world.piece(FIRST, b"x")
    world.minutes.turn()
    world.piece(FIRST, b"x")
    world.minutes.turn()
    assert world.there() == [FIRST]
    assert world.minutes.state.gap_since is None
    # Under the next name somebody has put something else.
    following_ = following(FIRST)
    path = world.folder / "store/markx/production" / piece_key(str(SYSTEM), following_)
    path.write_bytes(b"MXW1\nsomething else")
    world.piece(following_, b"y")
    world.minutes.turn()
    assert world.minutes.state.gap_since is not None
    assert path.read_bytes() == b"MXW1\nsomething else"  # nothing is ever written over


@pytest.mark.parametrize("how", ["a piece is missing", "there was no room", "another database"])
def test_what_is_missing_is_noticed_and_a_whole_copy_mends_it(world: World, how: str) -> None:
    names = _names(4)
    world.piece(names[0])
    world.minutes.turn()
    assert world.minutes.base_is_needed()  # the first one
    assert world.minutes.take_base()
    assert not world.minutes.base_is_needed()
    if how == "a piece is missing":
        world.piece(names[2])
    elif how == "there was no room":
        (world.minutes.folder / "gap").write_text("2027-01-20T08:00:00Z\n")
    else:
        world.piece(names[1], system=SYSTEM + 1)
    world.minutes.turn()
    assert world.minutes.state.gap_since is not None
    assert world.minutes.base_is_needed()
    world.now += timedelta(minutes=1)
    assert world.minutes.take_base()
    assert (world.minutes.state.gap_since, world.minutes.base_is_needed()) == (None, False)


def test_a_whole_copy_that_fails_is_tried_again_after_a_while(world: World) -> None:
    world.piece(FIRST)
    world.minutes.turn()
    (world.folder / "pg_basebackup").write_text("#!/bin/sh\necho half; exit 1\n")
    assert not world.minutes.take_base()
    assert (world.minutes.state.error or "").startswith("base:")
    assert not world.minutes.base_is_needed()
    world.now += minutes.BASE_AGAIN
    assert world.minutes.base_is_needed()
    assert minutes.bases(world.store, [KEYS.signing.signer]) == []  # half a copy is none


# -- what the database calls -------------------------------------------------------------------


def _archive(folder: Path, piece: Path, **env: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["sh", str(ARCHIVE), str(piece), piece.name], capture_output=True, text=True, check=False,
        env={"PATH": os.environ["PATH"], "MARKX_MINUTES_DIR": str(folder), **env},
    )  # fmt: skip


def test_the_database_hands_a_piece_over_and_never_waits_for_it(tmp_path: Path) -> None:
    piece, spool = tmp_path / FIRST, tmp_path / "minutes"
    piece.write_bytes(b"1" * 1000)
    (spool / "from-database").mkdir(parents=True)
    assert _archive(spool, piece).returncode == 0
    assert (spool / "from-database" / FIRST).read_bytes() == piece.read_bytes()
    assert [p.name for p in (spool / "from-database").iterdir()] == [FIRST]
    assert _archive(spool, piece).returncode == 0  # asked again: the same piece is there
    piece.write_bytes(b"2" * 1000)
    assert _archive(spool, piece).returncode == 1  # another one is never written over it


def test_a_full_disk_stops_the_pieces_and_not_the_site(tmp_path: Path) -> None:
    """PostgreSQL keeps what it cannot hand over, until the disk is full and everything stands still.
    So then the piece is given up, and a mark says so."""
    piece, spool, programs = tmp_path / FIRST, tmp_path / "minutes", tmp_path / "bin"
    piece.write_bytes(b"1")
    (spool / "from-database").mkdir(parents=True)
    programs.mkdir()
    df = programs / "df"
    df.write_text("#!/bin/sh\necho Filesystem\necho /dev/sda1 30000000 28000000 2000000 94% /\n")
    df.chmod(0o755)
    done = _archive(spool, piece, PATH=f"{programs}:{os.environ['PATH']}")
    assert done.returncode == 0
    assert list((spool / "from-database").iterdir()) == []
    assert (spool / "gap").exists()
    # And where the folder is not there at all.
    shutil.rmtree(spool / "from-database")
    assert _archive(spool, piece).returncode == 0


# -- the weekly look ----------------------------------------------------------------------------


def _eight_days(world: World) -> list[str]:
    names = _names(60)
    for number, name in enumerate(names):
        world.piece(name, os.urandom(50))
        world.minutes.turn()
        if number % 10 == 0:
            world.database.piece = following(name)
            assert world.minutes.take_base()
        world.now += timedelta(hours=3, minutes=20)
    return names


def test_the_weekly_look_sees_that_nothing_is_missing_and_what_is(world: World) -> None:
    names = _eight_days(world)
    found = world.look()
    assert found.problems == []
    assert found.pieces > 40
    assert datetime.fromisoformat(found.since or "") <= world.now - timedelta(days=7)
    folder = world.folder / "store/markx/production"
    # The last whole copy began at names[51]: before it a hole is only some minutes that are gone.
    (folder / piece_key(str(SYSTEM), names[45])).unlink()
    (folder / piece_key(str(SYSTEM), names[55])).unlink()
    changed = folder / piece_key(str(SYSTEM), names[57])
    changed.write_bytes(changed.read_bytes()[:-1] + b"?")
    assert sorted(world.look().problems) == [
        f"piece {names[45]}: missing, before a newer whole copy",
        f"piece {names[55]}: missing",
        f"piece {names[57]}: its bytes were changed",
    ]
    copy = sorted(folder.rglob("base.mxb2"))[-1]
    copy.write_bytes(b"another")
    assert any(problem.endswith(": changed") for problem in world.look().problems)


def test_without_anything_there_is_nothing_to_look_through(world: World) -> None:
    assert look_through(world.store, KEYS.signing, since=BEGAN) is None


# -- bringing it back ------------------------------------------------------------------------------


def _back(world: World, at: datetime | None, name: str = "back") -> minutes_back.BroughtBack:
    folder = world.folder / name
    keys = {KEYS.recovery.key_id: KEYS.recovery}
    brought = minutes_back.fetch(
        world.store, keys=keys, signers=[KEYS.signing.signer], data=folder / "data",
        log=folder / "pieces", at=at,
    )  # fmt: skip
    minutes_back.make_ready(folder / "data", brought)
    return brought


def test_a_moment_is_brought_back_with_the_copy_before_it_and_the_pieces_after_it(
    world: World,
) -> None:
    names = _eight_days(world)
    at = BEGAN + timedelta(hours=3, minutes=20) * 24 + timedelta(minutes=5)
    brought = _back(world, at)
    # The copy of the 21st piece, and every piece from there to the one that was closed after it.
    assert brought.base.first_piece == names[21]
    folder = world.folder / "back"
    assert sorted(p.name for p in (folder / "pieces").iterdir()) == names[21:26]
    assert (folder / "data/base/1").read_bytes() == (world.copies / "base/1").read_bytes()
    said = (folder / "data/postgresql.auto.conf").read_text()
    assert "recovery_target_time = '2027-01-23 16:05:00.000000+00'" in said
    assert (folder / "data/recovery.signal").exists()
    assert (folder / "data").stat().st_mode & 0o777 == 0o700
    # And the last there is: no moment is named, or PostgreSQL would look for it in vain.
    last = _back(world, None, "last")
    assert last.pieces == 60 - 51
    assert (
        "recovery_target_time ="
        not in (world.folder / "last/data/postgresql.auto.conf").read_text()
    )
    minutes_back.forget_how_it_was_brought_back(folder / "data")
    left = (folder / "data/postgresql.auto.conf").read_text()
    assert "hot_standby = off" in said  # the pieces may come from a bigger machine
    assert "restore_command" not in left
    assert "hot_standby" not in left


def test_what_cannot_be_brought_back_is_said_and_nothing_is_put_over_anything(world: World) -> None:
    refused = minutes_back.CannotBringBack
    with pytest.raises(refused, match="only the nightly sets"):
        _back(world, None)
    names = _eight_days(world)
    with pytest.raises(refused, match="no moment before it"):
        _back(world, BEGAN - timedelta(days=1))
    (world.folder / "full/data").mkdir(parents=True)
    (world.folder / "full/data/mine").write_text("x")
    with pytest.raises(refused, match="not empty"):
        _back(world, None, "full")
    folder = world.folder / "store/markx/production"
    (folder / piece_key(str(SYSTEM), names[54])).unlink()
    brought = _back(world, None, "hole")
    assert brought.missing[0] == names[54]  # nothing behind a hole can be played
    assert brought.pieces == 3


def test_a_copy_that_somebody_changed_is_never_opened(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    _eight_days(world)
    copy = sorted((world.folder / "store/markx/production").rglob("base.mxb2"))[-1]
    copy.write_bytes(copy.read_bytes()[:-1] + b"?")
    opened: list[str] = []
    monkeypatch.setattr(tarfile, "open", lambda *_: opened.append("opened"))
    with pytest.raises(minutes_back.CannotBringBack, match="note"):
        _back(world, None)
    assert opened == []


def test_nothing_of_it_can_be_opened_without_the_key(world: World) -> None:
    _eight_days(world)
    other = crypto.generate_keys().recovery
    with pytest.raises(crypto.DecryptionError):
        minutes_back.fetch(
            world.store, keys={other.key_id: other}, signers=[KEYS.signing.signer],
            data=world.folder / "a", log=world.folder / "b",
        )  # fmt: skip


def test_the_note_of_a_copy_must_be_this_servers(world: World) -> None:
    _eight_days(world)
    note = sorted((world.folder / "store/markx/production").rglob("base.json"))[-1]
    said = json.loads(note.read_text())
    note.write_text(json.dumps(said | {"ended_at": "2020-01-01T00:00:00+00:00"}))
    every = minutes.bases(world.store, [KEYS.signing.signer])
    assert len(every) == 5
    assert all(base.where != note.parent.name for base in every)
