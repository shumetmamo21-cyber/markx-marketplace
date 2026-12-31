"""No order is ever lost: every change leaves this server within some minutes (D-198).

The nightly set (D-094) holds the database of one moment. Between two of them PostgreSQL's own
write-ahead log is kept away from this server as well:

* PostgreSQL closes a piece of its log when it is full, or after two minutes, and
  `infra/postgres/archive.sh` copies it into `from-database/`, a folder on this server.
* `turn` seals each piece: it is packed, encrypted to the recovery key's public half as the sets are,
  and gets a signed head that says which piece it is. Sealed pieces lie in `waiting/` until the
  destination has taken them and they were read back; the raw ones are gone at once. So a day without
  an answer from there costs little room, and nothing is lost.
* Every night, and whenever a piece is missing, `take_base` copies the whole database as it is on the
  disk (`pg_basebackup`). From such a copy and the pieces after it the database can be brought back as it
  was at any moment since (`minutes_back.py`).

At the destination, all under the same prefix as the sets, and only ever added:

    minutes/<database system>/wal/<timeline>/<piece>
    minutes/<database system>/base/<when>/base.mxb2 and base.json

Nothing here can open what it sends: only the recovery key can.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import shutil
import subprocess
import threading
import time
import zlib
from collections.abc import Iterator
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import IO, Any

from markx.backup.crypto import Encryptor, SignerKey, SigningKey, sign_document, verify_document
from markx.backup.destination import (
    Destination,
    DestinationError,
    ObjectMissing,
    VerificationFailed,
)
from markx.backup.models import MENDED
from markx.backup.runner import BackupContext

logger = logging.getLogger("markx.backup.minutes")

PIECE = re.compile(r"[0-9A-F]{24}")
# A new timeline's history, and the note of a whole copy.
_SMALL = re.compile(r"[0-9A-F]{8}\.history|[0-9A-F]{24}\.[0-9A-F]{8}\.backup")
MAGIC = b"MXW1\n"
KIND_PIECE, KIND_BASE = "markx-minutes-piece/1", "markx-minutes-base/1"
_READ = 1024 * 1024
_HEAD_LIMIT = 8192
# A whole copy that failed is tried again after this long, and not at every turn.
BASE_AGAIN = timedelta(minutes=30)
# A copy that takes longer hangs: it is ended, and tried again like one that failed.
BASE_AT_MOST = timedelta(hours=3)
# How fast the database is read for it, in MB a second: at night, and beside people who are buying. By
# day it may take half an hour, so that a small machine hardly notices (D-199, section 4).
BY_NIGHT, BY_DAY_AT_LEAST, BY_DAY_WITHIN = 16, 2, timedelta(minutes=30)
# Below this the site needs the disk itself (the same two numbers stand in infra/postgres/archive.sh).
ROOM_FOR_THE_SITE = 1536 * 1024 * 1024
# The newest copy's own last piece may still be on its way there for so long.
ON_ITS_WAY = timedelta(minutes=15)
# Where a piece of PostgreSQL's log says which database it is of (XLogLongPageHeaderData).
_SYSTEM_AT = slice(24, 32)


class PieceRefused(Exception):
    """What was read is not a piece that this server sealed."""


class NoRoom(Exception):
    """The disk belongs to the site first."""


def room_left(folder: Path) -> int:
    """How many bytes may still be written before the site needs them."""
    disk = shutil.disk_usage(folder)
    return disk.free - max(disk.total // 10, ROOM_FOR_THE_SITE)


# -- the names of pieces ------------------------------------------------------------------


def following(name: str) -> str:
    """The piece after this one, on the same timeline (pieces of 16 MB: 256 of them make one number
    of the middle part)."""
    timeline, log, piece = name[:8], int(name[8:16], 16), int(name[16:24], 16)
    piece += 1
    if piece > 0xFF:
        log, piece = log + 1, 0
    return f"{timeline}{log:08X}{piece:08X}"


def missing_between(first: str, last: str, there: set[str]) -> list[str]:
    """Which pieces from `first` to `last` are not in `there` (one timeline)."""
    out, name = [], first
    while name <= last:
        if name not in there:
            out.append(name)
        name = following(name)
    return out


def piece_key(system: str, name: str) -> str:
    return f"minutes/{system}/wal/{name[:8]}/{name}"


# -- one piece, sealed ----------------------------------------------------------------------


def seal(raw: Path, sealed: Path, *, system: str, ctx: BackupContext, made_at: datetime) -> None:
    """`raw`, packed, encrypted and with a signed head, as one file. What the head says of the
    contents is of the encrypted bytes, so anybody with the signer's public key can check it."""
    body = sealed.with_suffix(".body")
    packer = zlib.compressobj(6)
    size, contents = 0, hashlib.sha256()
    with raw.open("rb") as source, body.open("wb") as out:
        encryptor = Encryptor(ctx.recipient, out)
        while data := source.read(_READ):
            size += len(data)
            contents.update(data)
            encryptor.write(packer.compress(data))
        encryptor.write(packer.flush())
        digest = encryptor.finish()
    head = sign_document(
        {
            "kind": KIND_PIECE, "system": system, "name": raw.name, "bytes": size,
            "made_at": made_at.isoformat(timespec="seconds"),
            # So that this server knows later whether what lies there is the same piece.
            "contents_sha256": contents.hexdigest(),
            "sealed_bytes": digest.ciphertext_bytes, "sealed_sha256": digest.ciphertext_sha256,
        },
        ctx.signing,
    )  # fmt: skip
    part = sealed.with_suffix(".part")
    with part.open("wb") as out, body.open("rb") as source:
        out.write(MAGIC + json.dumps(head, sort_keys=True).encode("ascii") + b"\n")
        while data := source.read(_READ):
            out.write(data)
        out.flush()
        os.fsync(out.fileno())
    body.unlink()
    part.replace(sealed)


def read_head(stream: IO[bytes], signers: list[SignerKey], *, name: str) -> dict[str, Any]:
    """The signed head of a sealed piece, which must say that it is this one."""
    start = b""
    while not start.endswith(b"\n") or start == MAGIC:
        byte = stream.read(1)
        if not byte or len(start) > _HEAD_LIMIT:
            raise PieceRefused("no head")
        start += byte
    if not start.startswith(MAGIC):
        raise PieceRefused("not a sealed piece")
    try:
        head = verify_document(json.loads(start[len(MAGIC) :]), signers)
    except Exception as exc:
        raise PieceRefused(f"head: {type(exc).__name__}") from None
    if head.get("kind") != KIND_PIECE or head.get("name") != name:
        raise PieceRefused("it is another piece")
    return head


def check_sealed(stream: IO[bytes], signers: list[SignerKey], *, name: str) -> dict[str, Any]:
    """Reads a sealed piece to its end: this server's, this piece, and not a byte changed."""
    head = read_head(stream, signers, name=name)
    seen, size = hashlib.sha256(), 0
    while data := stream.read(_READ):
        seen.update(data)
        size += len(data)
    if (size, seen.hexdigest()) != (head["sealed_bytes"], head["sealed_sha256"]):
        raise PieceRefused("its bytes were changed")
    return head


# -- what this server knows ---------------------------------------------------------------


@dataclass(slots=True)
class State:
    """Kept in `state.json` beside the pieces, and shown to the watch (`backup_minutes`)."""

    system: str | None = None
    # The last piece that arrived there, and when it did.
    last_piece: str | None = None
    last_arrived_at: str | None = None
    # Since when a piece is missing, so that a whole copy is needed; None: nothing is.
    gap_since: str | None = None
    # How often a piece went missing: one that does so while a whole copy is taken needs another copy.
    gaps: int = 0
    base_at: str | None = None
    base_error: str | None = None
    base_tried_at: str | None = None
    base_bytes: int = 0
    waiting: int = 0
    waiting_bytes: int = 0
    error: str | None = None
    sent_bytes: int = 0
    # For the watch: since when pieces have been sent at all.
    began_at: str | None = None


@dataclass(slots=True)
class Minutes:
    ctx: BackupContext
    folder: Path
    state: State = field(default_factory=State)
    _told: tuple[Any, ...] | None = None
    _told_at: float = 0.0
    # The pieces and a whole copy are looked after by two threads (`python -m markx.backup serve`).
    _lock: threading.Lock = field(default_factory=threading.Lock)
    copying: threading.Lock = field(default_factory=threading.Lock)

    @classmethod
    def open(cls, ctx: BackupContext) -> Minutes:
        folder = ctx.config.work_dir.resolve() / "minutes"
        for name in ("from-database", "waiting"):
            (folder / name).mkdir(parents=True, exist_ok=True, mode=0o700)
        made = cls(ctx, folder)
        try:
            kept = json.loads((folder / "state.json").read_text(encoding="utf-8"))
            made.state = State(**{k: v for k, v in kept.items() if k in State.__dataclass_fields__})
        except (OSError, ValueError, TypeError):
            pass
        for left in (*folder.glob("waiting/*.body"), *folder.glob("waiting/*.part")):
            left.unlink()  # a piece that was being sealed when the service stopped; it is still raw
        return made

    # -- the folder

    @property
    def raw(self) -> Path:
        return self.folder / "from-database"

    @property
    def waiting(self) -> Path:
        return self.folder / "waiting"

    def _keep(self) -> None:
        path = self.folder / "state.json"
        new = path.with_suffix(".new")
        with self._lock:
            new.write_text(json.dumps(asdict(self.state)), encoding="utf-8")
            new.replace(path)

    def _now(self) -> str:
        return self.ctx.clock().isoformat(timespec="seconds")

    def _missed(self, why: str) -> None:
        self.state.gaps += 1
        if self.state.gap_since is None:
            self.state.gap_since = self._now()
            logger.error("a piece of the last minutes is missing", extra={"why": why})

    # -- one turn

    def turn(self) -> None:
        """Seal what the database put there, and send what waits. Never raises, whatever happens to
        the disk: what went wrong is in the state, and the next turn tries again."""
        self.state.began_at = self.state.began_at or self._now()
        wrong: str | None = None
        # What is sealed already goes, also when the next piece cannot be sealed: sending makes room.
        for work in (self._take_the_mark, self._seal_all, self._send_all, self._keep_count):
            try:
                work()
            except DestinationError as exc:
                wrong = wrong or f"destination:{exc.reason}"[:200]
                logger.warning("the last minutes wait here", extra={"error_code": wrong})
            except Exception as exc:
                wrong = wrong or f"unexpected:{type(exc).__name__}"
                logger.exception("the last minutes could not be sent")
        self.state.error = wrong
        try:
            self._keep()
        except OSError as exc:
            self.state.error = wrong or f"unexpected:{type(exc).__name__}"
            logger.exception("how the last minutes stand could not be written down")
        self._tell()

    def _take_the_mark(self) -> None:
        mark = self.folder / "gap"
        if mark.exists():
            mark.unlink()
            self._missed("it was given up on this server (infra/postgres/archive.sh)")

    def _keep_count(self) -> None:
        left = [one.stat().st_size for one in self.waiting.iterdir()]
        self.state.waiting, self.state.waiting_bytes = len(left), sum(left)

    def _seal_all(self) -> None:
        for raw in sorted(self.raw.iterdir()):
            if raw.name.startswith("."):
                continue  # being written this moment
            if PIECE.fullmatch(raw.name):
                with raw.open("rb") as start:
                    said = start.read(32)[_SYSTEM_AT]
                system = str(int.from_bytes(said, "little"))
                if self.state.system not in (None, system):
                    # Another database than before: what is there of the old one stays there.
                    self.state = State(system=system, began_at=self.state.began_at)
                    self._missed("another database")
                self.state.system = system
            elif not _SMALL.fullmatch(raw.name):
                raw.unlink()  # half a piece from before a move to a new timeline: the whole one follows
                continue
            elif self.state.system is None:
                continue  # it is known with the first piece
            made_at = datetime.fromtimestamp(raw.stat().st_mtime, UTC)
            seal(raw, self.waiting / f"{self.state.system}.{raw.name}",
                 system=self.state.system, ctx=self.ctx, made_at=made_at)  # fmt: skip
            raw.unlink()

    def _send_all(self) -> None:
        for sealed in sorted(self.waiting.iterdir()):
            system, _, name = sealed.name.partition(".")
            self._send(sealed, piece_key(system, name), name)
            self.state.sent_bytes += sealed.stat().st_size
            sealed.unlink()
            self.state.last_arrived_at = self._now()
            if not PIECE.fullmatch(name):
                continue
            last = self.state.last_piece
            if last is not None and last[:8] == name[:8] and name > following(last):
                self._missed(f"{last} and then {name}")
            self.state.last_piece = max(name, last or name)

    def _send(self, sealed: Path, key: str, name: str) -> None:
        whole = hashlib.sha256()
        with sealed.open("rb") as source:
            while data := source.read(_READ):
                whole.update(data)
        destination = self.ctx.destination
        there = destination.head(key)
        if there is None:
            try:
                destination.put_file(key, sealed, whole.hexdigest())
                return
            except VerificationFailed as exc:
                if exc.reason != "object_exists":
                    raise
        # It was sent before, and this service stopped before it could note it: nothing is ever
        # written over. It must be this server's own, whole, and the same piece: after a second
        # bringing-back another database can come to the same name.
        with sealed.open("rb") as source:
            ours = read_head(source, [self.ctx.signing.signer], name=name)
        with destination.reader(key) as stream:
            try:
                there_already = check_sealed(stream, [self.ctx.signing.signer], name=name)
            except PieceRefused as why:
                self._missed(f"{name} is there already, and is not ours: {why}")
                return
        if there_already.get("contents_sha256") != ours["contents_sha256"]:
            self._missed(f"{name} is there already, with other contents")

    # -- for the watch

    def _tell(self) -> None:
        """One row of the database, when something changed that the watch looks at. Writing it is a
        change of the database too, so it is not done at every turn."""
        state = self.state
        now = (
            state.last_arrived_at,
            state.gap_since,
            state.base_at,
            state.base_error,
            state.error,
            state.waiting > 5,
        )
        if now == self._told and time.monotonic() - self._told_at < 600:
            return
        try:
            with self.ctx.server.connect(
                self.ctx.config.database, autocommit=True, connect_timeout=10
            ) as conn:
                conn.execute(
                    "insert into backup_minutes (id, began_at, last_arrived_at, last_piece, gap_since,"
                    " base_at, base_bytes, waiting, waiting_bytes, sent_bytes, error_code,"
                    " base_error_code, noted_at)"
                    " values (1, %(began_at)s, %(last_arrived_at)s, %(last_piece)s, %(gap_since)s,"
                    " %(base_at)s, %(base_bytes)s, %(waiting)s, %(waiting_bytes)s, %(sent_bytes)s,"
                    " %(error)s, %(base_error)s, now()) on conflict (id) do update set began_at = excluded.began_at,"
                    " last_arrived_at = excluded.last_arrived_at, last_piece = excluded.last_piece,"
                    " gap_since = excluded.gap_since, base_at = excluded.base_at,"
                    " base_bytes = excluded.base_bytes, waiting = excluded.waiting,"
                    " waiting_bytes = excluded.waiting_bytes, sent_bytes = excluded.sent_bytes,"
                    " error_code = excluded.error_code,"
                    " base_error_code = excluded.base_error_code, noted_at = now()",
                    asdict(state),
                )
            self._told, self._told_at = now, time.monotonic()
        except Exception as exc:
            logger.warning("the watch could not be told", extra={"error": type(exc).__name__})

    # -- the whole copy

    def base_is_needed(self) -> bool:
        """The first one, and one after a piece went missing. (The nightly one is asked for by the
        service itself.)"""
        state = self.state
        if state.system is None or (state.base_at is not None and state.gap_since is None):
            return False
        tried = state.base_tried_at
        return tried is None or self.ctx.clock() - datetime.fromisoformat(tried) >= BASE_AGAIN

    def take_base(self, *, by_night: bool = False) -> bool:
        """The database as it is on the disk, while it goes on working. True when it arrived."""
        with self.copying:
            return self._try_a_base(by_night)

    def _try_a_base(self, by_night: bool) -> bool:
        self.state.base_tried_at = self._now()
        gaps = self.state.gaps
        try:
            self._take_base(by_night)
        except Exception as exc:
            code = exc.reason if isinstance(exc, DestinationError) else type(exc).__name__
            self.state.base_error = f"base:{code}"[:200]
            logger.exception("no whole copy of the database could be taken")
        else:
            self.state.base_tried_at = self.state.base_error = None
            if self.state.gaps == gaps:
                self.state.gap_since = None  # what was missing is older than this copy
        try:
            self._keep()
        except OSError:
            logger.exception("how the last minutes stand could not be written down")
        self._tell()
        return self.state.base_error is None

    def _take_base(self, by_night: bool) -> None:
        path = self.folder / "base.mxb2"
        try:
            self._copy_and_send(path, by_night)
        finally:  # whatever happened: it is large, and of no use here
            path.unlink(missing_ok=True)

    def _copy_and_send(self, path: Path, by_night: bool) -> None:
        ctx, config = self.ctx, self.ctx.config
        assert self.state.system is not None
        large = self._size_now()
        if room_left(self.folder) < min(large, 2 * self.state.base_bytes or 2**62):
            raise NoRoom
        within = large / 1e6 / BY_DAY_WITHIN.total_seconds()
        rate = BY_NIGHT if by_night else min(max(BY_DAY_AT_LEAST, round(within)), 1000)
        # Before it begins the database writes down what it has in its memory: over some minutes, so
        # that nobody notices, also in the middle of the day when a piece went missing. Only the very
        # first copy, without which no piece is of any use, does not wait for that.
        pace = "fast" if self.state.base_at is None else "spread"
        began = ctx.clock()
        first = self._log_now()
        # Packed quickly rather than tightly: it is large, and the processor belongs to the people.
        packer = zlib.compressobj(1)
        size = looked_at = 0
        copier = ctx.server.child_environment() | {
            "PGUSER": "markx_copier", "PGPASSWORD": config.copier, "LC_ALL": "C",
        }  # fmt: skip
        words = [*config.pg_basebackup_command.split(), "--pgdata=-", "--format=tar", "--wal-method=none",
                 f"--checkpoint={pace}", f"--max-rate={rate}M", "--label=markx-minutes", "--no-password"]  # fmt: skip
        with path.open("wb") as out, (self.folder / "base.stderr").open("wb") as said:
            encryptor = Encryptor(ctx.recipient, out)
            process = subprocess.Popen(words, stdout=subprocess.PIPE, stderr=said, env=copier)  # noqa: S603
            assert process.stdout is not None
            hangs = threading.Timer(BASE_AT_MOST.total_seconds(), process.kill)
            hangs.daemon = True
            hangs.start()
            try:
                while data := process.stdout.read(_READ):
                    size += len(data)
                    encryptor.write(packer.compress(data))
                    if size - looked_at > 64 * _READ:
                        looked_at = size
                        if room_left(self.folder) < 0:
                            raise NoRoom
            except BaseException:
                process.kill()
                raise
            finally:
                hangs.cancel()
                process.stdout.close()
                code = process.wait()
            encryptor.write(packer.flush())
            digest = encryptor.finish()
        if code != 0 or size == 0:
            raise RuntimeError(f"pg_basebackup ended with {code}")
        last = self._log_now()
        ended = ctx.clock()
        where = f"minutes/{self.state.system}/base/{began:%Y%m%dT%H%M%SZ}"
        ctx.destination.put_file(f"{where}/base.mxb2", path, digest.ciphertext_sha256)
        # Written last: without it there is no copy.
        note = sign_document(
            {
                "kind": KIND_BASE, "system": self.state.system, "release": config.release,
                "began_at": began.isoformat(timespec="seconds"),
                # Any moment from here on can be brought back with it.
                "ended_at": (ended + timedelta(seconds=1)).isoformat(timespec="seconds"),
                "first_piece": first, "last_piece": last, "bytes": size,
                "sealed_bytes": digest.ciphertext_bytes, "sealed_sha256": digest.ciphertext_sha256,
            },
            ctx.signing,
        )  # fmt: skip
        beside = self.folder / "base.json"
        text = json.dumps(note, sort_keys=True).encode("ascii")
        beside.write_bytes(text)
        ctx.destination.put_file(f"{where}/base.json", beside, hashlib.sha256(text).hexdigest())
        self.state.base_at = ended.isoformat(timespec="seconds")
        self.state.base_bytes = digest.ciphertext_bytes

    def _size_now(self) -> int:
        with self.ctx.server.connect(self.ctx.config.database, connect_timeout=15) as conn:
            row = conn.execute("select sum(pg_database_size(oid))::bigint from pg_database where datallowconn").fetchone()  # fmt: skip
        return int(row[0]) if row is not None and row[0] else 0

    def _log_now(self) -> str:
        """The piece of the log that is being written this moment."""
        with self.ctx.server.connect(self.ctx.config.database, connect_timeout=15) as conn:
            row = conn.execute("select pg_walfile_name(pg_current_wal_lsn())").fetchone()
        assert row is not None
        return str(row[0])


# -- what lies there -------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Base:
    system: str
    where: str
    began_at: datetime
    ended_at: datetime
    first_piece: str
    last_piece: str
    sealed_bytes: int
    sealed_sha256: str


def bases(destination: Destination, signers: list[SignerKey]) -> list[Base]:
    """Every whole copy with a note that this server signed, the oldest first."""
    out = []
    for one in destination.list("minutes/"):
        found = re.fullmatch(r"(minutes/(\d+)/base/[0-9TZ]+)/base\.json", one.key)
        if found is None:
            continue
        try:
            note = verify_document(
                json.loads(destination.read_bytes(one.key, limit=_HEAD_LIMIT)), signers
            )
        except (ObjectMissing, ValueError):
            continue
        except Exception as exc:
            logger.warning("a copy without a good note", extra={"error": type(exc).__name__})
            continue
        if note.get("kind") != KIND_BASE or note.get("system") != found.group(2):
            continue
        out.append(
            Base(found.group(2), found.group(1), datetime.fromisoformat(note["began_at"]),
                 datetime.fromisoformat(note["ended_at"]), note["first_piece"], note["last_piece"],
                 int(note["sealed_bytes"]), note["sealed_sha256"])
        )  # fmt: skip
    return sorted(out, key=lambda base: base.ended_at)


def pieces(destination: Destination, system: str) -> Iterator[tuple[str, str]]:
    """The name and the key of every piece of one database's log, in their order."""
    prefix = f"minutes/{system}/wal/"
    found = [(one.key.rsplit("/", 1)[-1], one.key) for one in destination.list(prefix)]
    yield from sorted(found)


@dataclass(slots=True)
class Look:
    """What the weekly look found (`look_through`)."""

    pieces: int = 0
    bytes: int = 0
    since: str | None = None
    problems: list[str] = field(default_factory=list)


def look_through(
    destination: Destination,
    signing: SigningKey,
    *,
    since: datetime,
    now: datetime,
    stop: Any = lambda: False,
) -> Look:
    """Reads everything that is needed to bring back any moment since `since`: from the newest
    copy before it on, no piece is missing, each is this server's own, and not a byte was changed.
    A hole behind which a newer whole copy was taken is one all the same: the minutes from it to
    that copy are gone, and only what comes after is there (`MENDED`)."""
    signers = [signing.signer]
    every = bases(destination, signers)
    if not every:
        return Look(problems=["no whole copy of the database is there: no piece can be used"])
    newest = every[-1]
    ours = [base for base in every if base.system == newest.system]
    before = [base for base in ours if base.ended_at <= since]
    begin = before[-1] if before else ours[0]
    used = [base for base in ours if base.ended_at >= begin.ended_at]
    out = Look(since=begin.ended_at.isoformat(timespec="seconds"))
    for base in used:
        if stop():
            return out
        seen, size = hashlib.sha256(), 0
        try:
            with destination.reader(f"{base.where}/base.mxb2") as stream:
                while data := stream.read(_READ):
                    seen.update(data)
                    size += len(data)
        except ObjectMissing:
            out.problems.append(f"copy of {base.ended_at:%Y-%m-%d %H:%M}: missing")
            continue
        out.bytes += size
        if seen.hexdigest() != base.sealed_sha256:
            out.problems.append(f"copy of {base.ended_at:%Y-%m-%d %H:%M}: changed")
    by_timeline: dict[str, set[str]] = {}
    for name, key in pieces(destination, newest.system):
        if not PIECE.fullmatch(name) or name[8:] < begin.first_piece[8:]:
            continue
        if stop():
            return out
        by_timeline.setdefault(name[:8], set()).add(name)
        try:
            with destination.reader(key) as stream:
                out.bytes += int(check_sealed(stream, signers, name=name)["sealed_bytes"])
        except (PieceRefused, ObjectMissing) as why:
            out.problems.append(f"piece {name}: {why}")
        out.pieces += 1
    # A copy needs every piece from its first to its last; those of the newest may be on their way.
    arrived = [base for base in used if now - base.ended_at > ON_ITS_WAY]
    for base in arrived:
        by_timeline.setdefault(base.first_piece[:8], set())
    for timeline, names in sorted(by_timeline.items()):
        needed = names | {
            piece
            for base in arrived
            for piece in (base.first_piece, base.last_piece)
            if piece[:8] == timeline
        }
        for lost in missing_between(min(needed), max(needed), names):
            # Also when that copy is of the timeline after this one: the database was brought back.
            word = f"missing, {MENDED}" if lost < newest.first_piece else "missing"
            out.problems.append(f"piece {lost}: {word}")
    return out
