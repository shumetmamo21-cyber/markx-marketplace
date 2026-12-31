"""The database as it was at any moment of the last days (D-198): away from the running site.

    fetch      from the backups' store into a folder: the newest whole copy before that moment, and
               every piece of the log after it, each opened with the recovery key and checked
    make_ready says to PostgreSQL what it finds there and at which moment to stop
    play_all   when PostgreSQL ends with "recovery ended before configured recovery target was reached":
               nothing was written between that moment and the end of the last piece that was fetched.
               Then all of it is exactly what was there at that moment, and it plays it to the end

PostgreSQL then does the rest by itself when it starts on that folder: it plays the pieces, stops at the
moment, and is an ordinary database from there on. Which PostgreSQL that is, is the caller's: a
throwaway one of the drill (`infra/backup/minutes-drill.sh`), or that of a new server
(`infra/production/rescue.sh`). Never the running site's own folder: `fetch` takes an empty one only.
"""

from __future__ import annotations

import hashlib
import shutil
import tarfile
import tempfile
import zlib
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import IO, cast

from markx.backup.crypto import DecryptionError, RecoveryKey, SignerKey, decrypt_stream
from markx.backup.destination import Destination, ObjectMissing
from markx.backup.minutes import (
    PIECE,
    Base,
    PieceRefused,
    bases,
    following,
    missing_between,
    pieces,
    read_head,
)

_READ = 1024 * 1024
# How the folder with the pieces is called where PostgreSQL itself runs.
PIECES_THERE = "/pieces"


class CannotBringBack(Exception):
    """The reason, in words for whoever restores."""


class _Unusable(Exception):
    """This whole copy cannot be used; an older one may."""


@dataclass(slots=True)
class BroughtBack:
    base: Base
    at: datetime | None  # the moment asked for; None: the last there is
    pieces: int = 0
    # When the last piece that was fetched was closed: nothing later can be there.
    until: datetime | None = None
    missing: list[str] = field(default_factory=list)

    @property
    def short(self) -> str | None:
        """Why this is an earlier state than what was asked for; None: it is that."""
        end = f"{self.until:%Y-%m-%d %H:%M:%S} UTC" if self.until else "the whole copy"
        if self.at is not None and (self.until is None or self.at > self.until):
            return f"the pieces that are there end at {end}: nothing later can be brought back"
        # A hole behind the moment never comes here: the fetching ends before it.
        if self.missing:
            return f"piece {self.missing[0]} is missing or changed: nothing after {end} can be brought back"  # fmt: skip
        return None


def choose(every: list[Base], at: datetime | None) -> list[Base]:
    """The copies from which that moment can be reached, the best one first."""
    if not every:
        raise CannotBringBack(
            "there is no whole copy of the database: only the nightly sets are there"
        )
    if at is None:
        return every[::-1]
    before = [base for base in every if base.ended_at <= at]
    if not before:
        first = every[0].ended_at
        raise CannotBringBack(
            f"the oldest whole copy is of {first:%Y-%m-%d %H:%M:%S} UTC: no moment before it can be brought back"
        )
    return before[::-1]


def fetch(
    destination: Destination,
    *,
    keys: dict[str, RecoveryKey],
    signers: list[SignerKey],
    data: Path,
    log: Path,
    at: datetime | None = None,
    say: Callable[[str], None] = lambda _: None,
) -> BroughtBack:
    """The copy into `data`, the pieces into `log`. Both must be empty or not there."""
    for folder in (data, log):
        if folder.exists() and any(folder.iterdir()):
            raise CannotBringBack(f"{folder} is not empty: nothing is ever put over something else")
    data.mkdir(parents=True, exist_ok=True)
    data.chmod(0o700)
    log.mkdir(parents=True, exist_ok=True)
    # The newest one may not be whole yet: its note goes up a little before the last piece that it needs.
    for base in choose(bases(destination, signers), at):
        try:
            return _from(base, destination, keys, signers, data, log, at, say)
        except _Unusable as why:
            say(f"the whole copy of {base.ended_at:%Y-%m-%d %H:%M:%S} UTC cannot be used ({why}): I take the one before it")  # fmt: skip
            for folder in (data, log):
                _empty(folder)
    raise CannotBringBack("no whole copy that is there can be used")


def _empty(folder: Path) -> None:
    for one in folder.iterdir():
        if one.is_dir() and not one.is_symlink():
            shutil.rmtree(one)
        else:
            one.unlink()


def _from(
    base: Base,
    destination: Destination,
    keys: dict[str, RecoveryKey],
    signers: list[SignerKey],
    data: Path,
    log: Path,
    at: datetime | None,
    say: Callable[[str], None],
) -> BroughtBack:
    out = BroughtBack(base, at)
    there = list(pieces(destination, base.system))
    lost = missing_between(base.first_piece, base.last_piece, {name for name, _ in there})
    if lost:
        raise _Unusable(f"piece {lost[0]} is missing")
    say(
        f"the whole copy of {base.ended_at:%Y-%m-%d %H:%M:%S} UTC ({base.sealed_bytes / 1e6:.1f} MB)"
    )
    _whole_copy(destination, base, keys, data, work=log)
    for name, key in _needed(there, base, out):
        try:
            with destination.reader(key) as stream:
                made_at = _piece(stream, signers, keys, name=name, into=log / name)
        except (PieceRefused, DecryptionError, ObjectMissing) as why:
            if base.first_piece <= name <= base.last_piece:
                raise _Unusable(f"piece {name}: {why}") from None
            say(f"piece {name} cannot be used ({why}): what comes after it cannot be played")
            out.missing.append(name)
            break
        out.pieces += 1
        out.until = max(out.until or made_at, made_at)
        if out.pieces % 200 == 0:
            say(f"{out.pieces} pieces of the log")
        # The piece that was closed after the moment holds it; no later one is needed.
        if at is not None and PIECE.fullmatch(name) and made_at > at and name >= base.last_piece:
            break
    say(
        f"{out.pieces} pieces of the log, up to {out.until:%Y-%m-%d %H:%M:%S} UTC"
        if out.until
        else "no piece"
    )
    return out


def _needed(
    there: list[tuple[str, str]], base: Base, out: BroughtBack
) -> Iterator[tuple[str, str]]:
    """From the copy's first piece on, as far as they follow each other. A database that was brought
    back once goes on under a new timeline: its pieces, and the notes that say so, are needed too."""
    expected: dict[str, str] = {}
    for name, key in there:
        if not PIECE.fullmatch(name):
            if name.endswith(".history"):
                yield name, key
            continue
        if name[8:] < base.first_piece[8:] or name[:8] < base.first_piece[:8]:
            continue
        timeline = name[:8]
        if timeline in expected and name != expected[timeline]:
            # What comes behind a hole cannot be played.
            out.missing.append(expected[timeline])
            continue
        expected[timeline] = following(name)
        yield name, key


class _Hashing:
    """What is read through it is hashed."""

    def __init__(self, stream: IO[bytes]) -> None:
        self._stream = stream
        self.seen = hashlib.sha256()
        self.size = 0

    def read(self, size: int = -1) -> bytes:
        data = self._stream.read(size)
        self.seen.update(data)
        self.size += len(data)
        return data


class _WithHoles:
    """A file in which what is empty takes no room: a piece has 16 MB, and on a quiet day nearly all
    of it is empty. A day has 720 of them."""

    BLOCK = 65_536

    def __init__(self, file: IO[bytes]) -> None:
        self._file = file
        self._empty = bytes(self.BLOCK)

    def write(self, data: bytes) -> None:
        for at in range(0, len(data), self.BLOCK):
            block = data[at : at + self.BLOCK]
            if block == self._empty[: len(block)]:
                self._file.seek(len(block), 1)
            else:
                self._file.write(block)

    def finish(self) -> None:
        self._file.truncate(self._file.tell())


class _Unpacking:
    """Writes to `out` what is packed in what is written to it."""

    def __init__(self, out: IO[bytes] | _WithHoles) -> None:
        self._out = out
        self._packed = zlib.decompressobj()

    def write(self, data: bytes) -> None:
        # At most a megabyte at a time: a page of zeros is packed to nearly nothing.
        while data:
            self._out.write(self._packed.decompress(data, _READ))
            data = self._packed.unconsumed_tail

    def finish(self) -> None:
        self._out.write(self._packed.flush())
        if not self._packed.eof:
            raise PieceRefused("it breaks off")


def _piece(
    stream: IO[bytes],
    signers: list[SignerKey],
    keys: dict[str, RecoveryKey],
    *,
    name: str,
    into: Path,
) -> datetime:
    head = read_head(stream, signers, name=name)
    body = _Hashing(stream)
    part = into.with_name(f".{into.name}.new")
    with part.open("wb") as file:
        out = _WithHoles(file)
        unpacking = _Unpacking(out)
        for plain in decrypt_stream(cast("IO[bytes]", body), keys):
            unpacking.write(plain)
        unpacking.finish()
        out.finish()
    if (body.size, body.seen.hexdigest()) != (head["sealed_bytes"], head["sealed_sha256"]):
        part.unlink()
        raise PieceRefused(f"{name}: its bytes were changed")
    if part.stat().st_size != head["bytes"]:
        part.unlink()
        raise PieceRefused(f"{name}: it is not whole")
    part.replace(into)
    return datetime.fromisoformat(head["made_at"])


def _whole_copy(
    destination: Destination, base: Base, keys: dict[str, RecoveryKey], data: Path, *, work: Path
) -> None:
    """First all of it is fetched and compared with the signed note, and only then opened."""
    with tempfile.TemporaryDirectory(prefix=".base-", dir=work) as folder:
        sealed, tar = Path(folder) / "sealed", Path(folder) / "tar"
        seen, size = hashlib.sha256(), 0
        try:
            with destination.reader(f"{base.where}/base.mxb2") as stream, sealed.open("wb") as out:
                while piece := stream.read(_READ):
                    seen.update(piece)
                    size += len(piece)
                    out.write(piece)
        except ObjectMissing:
            raise _Unusable("it is not there") from None
        if (size, seen.hexdigest()) != (base.sealed_bytes, base.sealed_sha256):
            raise _Unusable("it is not what this server's note says of it")
        with sealed.open("rb") as source, tar.open("wb") as out:
            unpacking = _Unpacking(out)
            for plain in decrypt_stream(source, keys):
                unpacking.write(plain)
            unpacking.finish()
        sealed.unlink()
        with tarfile.open(tar) as archive:
            # "data": nothing outside the folder, no device, no link that leads out.
            archive.extractall(data, filter="data")
    for one in data.rglob("*"):
        one.chmod(0o700 if one.is_dir() else 0o600)


def make_ready(data: Path, brought: BroughtBack, *, pieces_there: str = PIECES_THERE) -> None:
    """PostgreSQL finds the pieces and plays them until the moment (or all of them), and then goes on
    as an ordinary database."""
    lines = [
        "# Bringing the database back (markx/backup/minutes_back.py)",
        f"restore_command = 'cp {pieces_there}/%f \"%p\"'",
        "recovery_target_timeline = 'latest'",
        "recovery_target_action = 'promote'",
        # Nobody reads it before it is there. With this on, PostgreSQL would refuse the pieces of a machine
        # that was made for more people at once than the one on which they are played.
        "hot_standby = off",
    ]
    # A moment after the last change would be no end that PostgreSQL finds: then all of it is played.
    if brought.at is not None and brought.until is not None and brought.at < brought.until:
        lines.append(
            f"recovery_target_time = '{brought.at.astimezone(UTC):%Y-%m-%d %H:%M:%S.%f+00}'"
        )
    with (data / "postgresql.auto.conf").open("a", encoding="ascii") as out:
        out.write("\n".join(lines) + "\n")
    (data / "recovery.signal").touch(mode=0o600)
    for leftover in ("postmaster.pid", "postmaster.opts", "standby.signal"):
        (data / leftover).unlink(missing_ok=True)


def play_all(data: Path) -> None:
    """After PostgreSQL has ended because nothing was written after the moment (see above)."""
    path = data / "postgresql.auto.conf"
    if not (data / "recovery.signal").exists():
        raise CannotBringBack(f"{data} is no database that is being brought back")
    _without(path, ("recovery_target_time =",))


def forget_how_it_was_brought_back(data: Path) -> None:
    """After it has started once: the settings above are no part of the database."""
    _without(
        data / "postgresql.auto.conf",
        ("restore_command", "recovery_target", "hot_standby", "# Bringing the database back"),
    )


def _without(path: Path, starts: tuple[str, ...]) -> None:
    lines = path.read_text(encoding="ascii").splitlines()
    kept = [line for line in lines if not line.startswith(starts)]
    new = path.with_suffix(".new")
    new.write_text("\n".join(kept) + "\n", encoding="ascii")
    shutil.copymode(path, new)
    new.replace(path)
