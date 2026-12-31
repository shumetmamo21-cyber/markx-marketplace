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
        self.size = 3_000_000

    def connect(self, *_: Any, **__: Any) -> Database:
        return self

    def __enter__(self) -> Database:
        return self

    def __exit__(self, *_: object) -> None:
        pass

    def execute(self, query: str, params: dict[str, Any] | None = None) -> Any:
        if params is not None:
            self.told.append(params)
        size = "pg_database_size" in query
        return SimpleNamespace(fetchone=lambda: (self.size if size else self.piece,))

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
        return look_through(
            self.store, KEYS.signing, since=self.now - timedelta(days=days), now=self.now
        )


@pytest.fixture
def world(tmp_path: Path) -> World:
    return World(tmp_path)


def _change(file: Path) -> None:
    """One bit of it. (A byte that is written over may have been that byte before.)"""
    kept = file.read_bytes()
    file.write_bytes(kept[:-1] + bytes([kept[-1] ^ 1]))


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
    # What went wrong stays said, also after the next piece has arrived well.
    world.piece(following(FIRST))
    world.minutes.turn()
    assert (world.minutes.state.error, world.minutes.state.base_error) == (
        None,
        "base:RuntimeError",
    )
    assert world.database.told[-1]["base_error"] == "base:RuntimeError"
    assert not (world.minutes.folder / "base.mxb2").exists()
    assert not world.minutes.base_is_needed()
    world.now += minutes.BASE_AGAIN
    assert world.minutes.base_is_needed()
    assert minutes.bases(world.store, [KEYS.signing.signer]) == []  # half a copy is none


def test_a_piece_that_goes_missing_while_the_copy_is_taken_needs_another_copy(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The one that is being taken may need that very piece."""
    names = _names(9)
    world.piece(names[0])
    world.piece(names[2])
    world.minutes.turn()
    really = Minutes._copy_and_send

    def meanwhile(self: Minutes, path: Path, by_night: bool) -> None:
        really(self, path, by_night)
        world.piece(names[5])
        world.minutes.turn()

    monkeypatch.setattr(Minutes, "_copy_and_send", meanwhile)
    assert world.minutes.take_base()
    assert world.minutes.state.gap_since is not None
    assert world.minutes.base_is_needed()
    monkeypatch.setattr(Minutes, "_copy_and_send", really)
    world.now += timedelta(minutes=1)
    assert world.minutes.take_base()
    assert world.minutes.state.gap_since is None


def test_a_copy_by_day_is_a_gentle_one(world: World) -> None:
    """D-199: beside people who are buying a large database is read slowly; at night it goes quickly.
    A very large one is still there within about half an hour."""
    asked = world.folder / "asked"
    program = world.folder / "pg_basebackup"
    program.write_text(
        program.read_text().replace("#!/bin/sh\n", f'#!/bin/sh\necho "$@" >> {asked}\n')
    )
    world.piece(FIRST)
    world.minutes.turn()

    def rate(*, by_night: bool, gigabytes: float) -> str:
        world.now += timedelta(minutes=1)
        world.database.size = int(gigabytes * 1e9)
        assert world.minutes.take_base(by_night=by_night)
        line = asked.read_text().splitlines()[-1]
        assert "--checkpoint=" in line
        return next(word for word in line.split() if word.startswith("--max-rate="))

    assert rate(by_night=False, gigabytes=1.5) == "--max-rate=2M"
    assert "--checkpoint=fast" in asked.read_text().splitlines()[0]  # only the very first
    assert rate(by_night=True, gigabytes=1.5) == "--max-rate=16M"
    assert rate(by_night=False, gigabytes=54) == "--max-rate=30M"
    assert "--checkpoint=fast" not in "".join(asked.read_text().splitlines()[1:])


def test_a_full_disk_is_not_made_worse_and_the_sending_goes_on(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    world.piece(FIRST)
    world.minutes.turn()
    monkeypatch.setattr(minutes, "room_left", lambda _: 1000)
    assert not world.minutes.take_base()
    assert world.minutes.state.base_error == "base:NoRoom"
    # It gets full while the copy is taken: that ends, and what it had written is gone.
    room = iter([10**10, -1])
    monkeypatch.setattr(minutes, "room_left", lambda _: next(room))
    monkeypatch.setattr(minutes, "_READ", 1000)
    assert not world.minutes.take_base()
    assert world.minutes.state.base_error == "base:NoRoom"
    assert not (world.minutes.folder / "base.mxb2").exists()
    # Nothing at all can be written: the thread that sends must not end with it.
    really = Path.write_text

    def full(self: Path, *words: Any, **more: Any) -> int:
        if self.name == "state.new":
            raise OSError(28, "No space left on device")
        return really(self, *words, **more)

    monkeypatch.setattr(Path, "write_text", full)
    world.minutes.turn()
    assert world.minutes.state.error == "unexpected:OSError"
    monkeypatch.setattr(Path, "write_text", really)
    world.minutes.turn()
    assert world.minutes.state.error is None


def test_a_piece_that_cannot_be_sealed_keeps_no_other_one_back(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    world.store.away = True
    world.piece(FIRST)
    world.minutes.turn()
    world.store.away = False
    world.piece(following(FIRST))

    def fails(*_: Any, **__: Any) -> None:
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(minutes, "seal", fails)
    world.minutes.turn()
    assert world.there() == [FIRST]
    assert world.minutes.state.error == "unexpected:OSError"
    assert world.minutes.state.gap_since is None


def test_another_piece_under_the_same_name_is_not_taken_for_ours(world: World) -> None:
    """After a second bringing-back another database can come to a name that is there already."""
    world.piece(FIRST, b"the first")
    world.minutes.turn()
    assert world.minutes.state.gap_since is None
    world.piece(FIRST, b"another")
    world.minutes.turn()
    assert world.minutes.state.gap_since is not None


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


def test_pieces_that_nobody_collects_do_not_fill_the_disk(tmp_path: Path) -> None:
    """The backup service does not run, or is one from before D-198: 64 of them are a gigabyte."""
    spool = tmp_path / "minutes"
    (spool / "from-database").mkdir(parents=True)
    for name in _names(70):
        piece = tmp_path / name
        piece.write_bytes(b"1")
        assert _archive(spool, piece).returncode == 0
    assert len(list((spool / "from-database").iterdir())) == 64
    assert (spool / "gap").exists()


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
    # The last whole copy began at names[51]: a hole before it is one all the same, and mended.
    (folder / piece_key(str(SYSTEM), names[45])).unlink()
    (folder / piece_key(str(SYSTEM), names[55])).unlink()
    changed = folder / piece_key(str(SYSTEM), names[57])
    _change(changed)
    assert sorted(world.look().problems) == [
        f"piece {names[45]}: missing, before a newer whole copy",
        f"piece {names[55]}: missing",
        f"piece {names[57]}: its bytes were changed",
    ]
    copy = sorted(folder.rglob("base.mxb2"))[-1]
    copy.write_bytes(b"another")
    assert any(problem.endswith(": changed") for problem in world.look().problems)


def test_a_copy_without_its_own_pieces_is_seen(world: World) -> None:
    """The first piece that a copy needs, and the last one, are looked for by their names: nothing
    that is there says that they are missing."""
    names = _names(4)
    for name in names[:3]:
        world.piece(name)
        world.minutes.turn()
    world.database.piece = names[1]
    assert world.minutes.take_base()
    folder = world.folder / "store/markx/production"
    world.now += timedelta(minutes=5)
    assert world.look().problems == []
    (folder / piece_key(str(SYSTEM), names[1])).unlink()
    assert world.look().problems == []  # so soon after the copy it may be on its way
    world.now += timedelta(minutes=30)
    assert world.look().problems == [f"piece {names[1]}: missing"]


def test_pieces_without_a_whole_copy_are_of_no_use_and_the_look_says_so(world: World) -> None:
    for name in _names(5):
        world.piece(name)
        world.minutes.turn()
    assert world.look().problems == ["no whole copy of the database is there: no piece can be used"]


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
    names = _eight_days(world)
    copies = sorted((world.folder / "store/markx/production").rglob("base.mxb2"))
    _change(copies[-1])
    # The one before it is good, and every piece since is there.
    assert _back(world, None).base.first_piece == names[41]
    for copy in copies[:-1]:
        _change(copy)
    opened: list[str] = []
    monkeypatch.setattr(tarfile, "open", lambda *_: opened.append("opened"))
    with pytest.raises(minutes_back.CannotBringBack, match="no whole copy that is there"):
        _back(world, None, "none")
    assert opened == []


@pytest.mark.parametrize("what", ["on its way", "changed"])
def test_a_copy_whose_last_piece_is_not_there_gives_way_to_the_one_before(
    world: World, what: str
) -> None:
    """The note of a copy goes up some minutes before the last piece that it needs. A machine that is
    lost just then must not block the whole way back."""
    names = _eight_days(world)
    piece = world.folder / "store/markx/production" / piece_key(str(SYSTEM), names[51])
    if what == "changed":
        _change(piece)
    else:
        for name in names[51:]:
            (piece.parent / name).unlink()
    said: list[str] = []
    folder = world.folder / "back"
    brought = minutes_back.fetch(
        world.store, keys={KEYS.recovery.key_id: KEYS.recovery}, signers=[KEYS.signing.signer],
        data=folder / "data", log=folder / "pieces", say=said.append,
    )  # fmt: skip
    assert brought.base.first_piece == names[41]
    assert (folder / "pieces" / names[50]).exists()
    assert not (folder / "pieces" / names[51]).exists()
    assert any("I take the one before it" in line for line in said)


def test_an_earlier_state_than_asked_for_is_said(world: World) -> None:
    names = _eight_days(world)
    assert _back(world, None).short is None
    later = _back(world, world.now + timedelta(days=1), "later")
    assert "nothing later can be brought back" in (later.short or "")
    (world.folder / "store/markx/production" / piece_key(str(SYSTEM), names[54])).unlink()
    assert names[54] in (_back(world, None, "hole").short or "")


def test_a_hole_before_the_moment_is_said_also_when_the_database_went_on_elsewhere(
    world: World,
) -> None:
    """The pieces of the next timeline are later than the moment, and still do not hold it."""
    names = _names(12)
    for number, name in enumerate(names):
        if number == 6:
            continue
        world.piece(name)
        world.minutes.turn()
        if number == 0:
            world.database.piece = names[1]
            assert world.minutes.take_base()
        world.now += timedelta(minutes=2)
    world.piece("00000002" + following(names[-1])[8:])
    world.minutes.turn()
    brought = _back(world, BEGAN + timedelta(minutes=17))
    assert names[6] in (brought.short or "")
    # A moment before the hole is that moment.
    assert _back(world, BEGAN + timedelta(minutes=9), "before").short is None


def test_when_nothing_was_written_after_the_moment_all_of_it_is_played(world: World) -> None:
    """PostgreSQL ends then, because it finds no end; what is there is exactly that moment."""
    _eight_days(world)
    _back(world, BEGAN + timedelta(days=3))
    data = world.folder / "back/data"
    assert "recovery_target_time =" in (data / "postgresql.auto.conf").read_text()
    minutes_back.play_all(data)
    left = (data / "postgresql.auto.conf").read_text()
    assert "recovery_target_time =" not in left
    assert "restore_command" in left
    assert "recovery_target_timeline" in left
    (data / "recovery.signal").unlink()
    with pytest.raises(minutes_back.CannotBringBack):
        minutes_back.play_all(data)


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
