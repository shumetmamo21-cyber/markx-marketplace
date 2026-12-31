"""The weekly check of the sets themselves (BK-11, D-138).

A backup is read back when it is written, and never again: a set that has gone
bad since would be found when it is needed. So once a week, at night, after that
night's backup, the service reads sets completely and compares every byte's
checksum:

- **the newest one**, which must be the last that this server wrote down as
  complete: a set whose manifest has gone is no set any more, and is found by that;
- **an older one**, the one that was read longest ago. The day a set was made
  counts as its first reading, because every byte was read back then;
- **every set that was found damaged before**, until it reads well or is gone. So
  the alert stays for as long as the damage does.

It compares the manifest with this service's key, the dump, the file list, the
details and the blob list with the manifest, and every blob with what this server
wrote down when it uploaded it (the ledger), or, for one it has no note of, with
the checksum the store keeps beside it. A damaged blob is not used again: the next
backup uploads its file anew (`runner.damaged_blobs`).

**The recovery key is not on the server, so nothing is decrypted here:** that a
set can be opened and brought back is proved by the rehearsal and the monthly
drill. What is proved here is that the bytes are still the ones that were
checked then.

The result is one row of `backup_runs` (kind `verify`), which the worker's watch
turns into alerts: a problem, a doubt, or no check for too long. What was found
before a check broke off is not lost. A check that did not end well is tried again
the next night. It changes nothing at the destination, takes no lock, so neither a
backup nor a deployment waits for it, reads piece by piece, so that it needs no
more memory for a large set than for a small one, and ends after `AT_MOST`, so
that it never keeps the next night's backup waiting.
"""

from __future__ import annotations

import hashlib
import json
import logging
import time
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from markx.backup import manifest as manifest_mod
from markx.backup.destination import Destination, DestinationError, ObjectMissing
from markx.backup.minutes import MENDED, Look, look_through
from markx.backup.records import RunRecord
from markx.backup.restore import SetRefused, list_sets, read_manifest
from markx.backup.runner import (
    BackupContext,
    damaged_blobs,
    known_checksums,
    note_damaged_blobs,
    real_blobs,
)

logger = logging.getLogger("markx.backup.weekly")

# PROVISIONAL (P-138-1): once a week. A few hours less, so that it keeps its night.
EVERY = timedelta(days=6, hours=12)
# PROVISIONAL (P-138-4): a check that takes longer is broken off and said.
AT_MOST = timedelta(hours=6)
# The founder's own number (D-198): any minute of so many days can be brought back.
MINUTES_DAYS = 7
_READ = 1024 * 1024
_STATE = "weekly-checks.json"


@dataclass(slots=True)
class SetCheck:
    backup_id: str
    pieces: int = 0
    blobs: int = 0
    problems: list[str] = field(default_factory=list)
    # Read completely, but there was nothing to compare it with.
    doubts: list[str] = field(default_factory=list)
    damaged_blobs: list[str] = field(default_factory=list)
    # Why the reading of this set did not end, if it did not.
    broke_off: str | None = None

    def as_dict(self) -> dict[str, Any]:
        # At most a few names of each: the row is for people.
        return {"backup_id": self.backup_id, "pieces": self.pieces, "blobs": self.blobs,
                "problems": self.problems[:20], "problem_count": len(self.problems),
                "doubts": self.doubts[:20], "doubt_count": len(self.doubts),
                "broke_off": self.broke_off}  # fmt: skip


class Stopped(Exception):
    """The service was told to stop, or it took too long: again the next night."""


def due(ctx: BackupContext, now: datetime) -> bool:
    """Whether the last check that ended well is a week old, or there is none."""
    try:
        with ctx.server.connect(ctx.config.database, autocommit=True, connect_timeout=10) as conn:
            row = conn.execute(
                "select max(started_at) from backup_runs where kind = 'verify' and verified"
            ).fetchone()
    except Exception as exc:
        # Checked once too often rather than never.
        logger.warning("the last weekly check is not known", extra={"error": type(exc).__name__})
        return True
    last = row[0] if row else None
    return last is None or now - last >= EVERY


def _hash(destination: Destination, key: str, stop: Callable[[], bool]) -> str:
    digest = hashlib.sha256()
    with destination.reader(key) as stream:
        while chunk := stream.read(_READ):
            if stop():
                raise Stopped
            digest.update(chunk)
    return digest.hexdigest()


def check_set(ctx: BackupContext, result: SetCheck, seen: dict[str, str],
              stop: Callable[[], bool]) -> None:  # fmt: skip
    """Reads one set completely and writes down in `result` what it finds, as it
    finds it. `seen`: the blobs another set of this check has read already, and
    what was found. Raises when the place does not answer or the check is stopped."""
    destination = ctx.destination
    try:
        body = read_manifest(destination, result.backup_id, [ctx.signing.signer])
    except SetRefused as exc:
        result.problems.append(f"manifest: {exc.reason}")
        return
    files, database = body["files"], body["database"]
    pieces = [
        ("database.dump.mxb", database["object"], database["ciphertext_sha256"]),
        ("files.index.mxb", files["index_object"], files["index_ciphertext_sha256"]),
        ("blobs.txt", files["blobs_object"], files["blobs_sha256"]),
    ]
    if "details" in body:  # not in a set from before D-138
        pieces.append(
            ("details.mxb", body["details"]["object"], body["details"]["ciphertext_sha256"])
        )
    good: set[str] = set()
    for name, key, expected in pieces:
        found = _read(destination, key, expected, stop)
        result.pieces += 1
        if found == "ok":
            good.add(name)
        else:
            result.problems.append(f"{name}: {found}")
    if "blobs.txt" not in good:
        return
    listed = destination.read_bytes(files["blobs_object"], limit=256 * 1024 * 1024)
    checksums = known_checksums(ctx)
    for blob in real_blobs(ctx.signing, listed.decode("ascii").splitlines()):
        found = seen.get(blob) or _read(
            destination, manifest_mod.blob_key(blob), checksums.get(blob), stop
        )
        seen[blob] = found
        result.blobs += 1
        if found == "unproved":
            result.doubts.append(blob[:16])
        elif found != "ok":
            result.problems.append(f"blob {blob[:16]}: {found}")
            result.damaged_blobs.append(blob)


def _read(
    destination: Destination, key: str, expected: str | None, stop: Callable[[], bool]
) -> str:
    """One object, completely: `ok`, `altered`, `missing`, `unproved` (nothing to
    compare it with), or that this one cannot be read though the place answers."""
    try:
        found = _hash(destination, key, stop)
        expected = expected or destination.stated_sha256(key)
    except ObjectMissing:
        return "missing"
    except DestinationError as exc:
        if exc.retryable:
            raise
        return f"cannot be read ({exc.reason})"
    if expected is None:
        return "unproved"
    return "ok" if found == expected else "altered"


@dataclass(slots=True)
class _Notes:
    """What this service remembers from one check to the next, in its own folder."""

    read: dict[str, str] = field(default_factory=dict)  # set -> when it was read well
    damaged: list[str] = field(default_factory=list)  # sets


def _notes(work: Path) -> _Notes:
    try:
        found = json.loads((work / _STATE).read_text(encoding="utf-8"))
        return _Notes({str(k): str(v) for k, v in found["read"].items()},
                      [str(one) for one in found["damaged"]])  # fmt: skip
    except (OSError, ValueError, AttributeError, KeyError, TypeError):
        return _Notes()


def choose(sets: list[str], notes: _Notes) -> list[str]:
    """Which sets to read, of those that are there (newest first): the newest, those
    found damaged before, and the older one that was read longest ago."""
    if not sets:
        return []
    chosen = [sets[0], *(one for one in sets[1:] if one in notes.damaged)]
    others = [one for one in sets if one not in chosen]
    if others:
        chosen.append(min(others, key=lambda one: notes.read.get(one) or _made(one)))
    return chosen


def _made(backup_id: str) -> str:
    """When a set was made, written as the notes write a time."""
    return datetime.strptime(backup_id[:16], "%Y%m%dT%H%M%SZ").replace(tzinfo=UTC).isoformat()


def _last_written_down(ctx: BackupContext) -> str | None:
    """The newest complete set that this server says it made at this place."""
    try:
        with ctx.server.connect(ctx.config.database, autocommit=True, connect_timeout=10) as conn:
            row = conn.execute(
                "select backup_id from backup_runs where kind = 'backup' and status = 'succeeded' "
                "and destination = %s order by started_at desc limit 1",
                (ctx.destination.identity,),
            ).fetchone()
    except Exception as exc:
        logger.warning("the last backup is not known", extra={"error": type(exc).__name__})
        return None
    return str(row[0]) if row and row[0] else None


def run_weekly_check(ctx: BackupContext, *, stop: Callable[[], bool] = lambda: False) -> RunRecord:
    """One check, written down whatever happens. Never raises."""
    work = ctx.config.work_dir.resolve()
    started = ctx.clock()
    begun = time.monotonic()
    record = RunRecord(
        kind="verify", environment=ctx.config.env, destination=ctx.destination.identity,
        offsite=ctx.destination.offsite, started_at=started,
    )  # fmt: skip
    ctx.recorder.abandon_running("verify", started)
    ctx.recorder.start(record)
    results: list[SetCheck] = []
    broke_off: str | None = None
    minutes: Look | None = None

    def enough() -> bool:
        nonlocal broke_off
        if time.monotonic() - begun > AT_MOST.total_seconds():
            broke_off = "took_too_long"
        elif stop():
            broke_off = "stopped"
        return broke_off is not None

    try:
        notes = _notes(work)
        # Asked in this order: a backup that ends just now is in the list by then.
        last = _last_written_down(ctx)
        there = _complete_sets(ctx)
        if last is not None and last not in there:
            # The set that this server relies on is no set any more.
            results.append(SetCheck(last, problems=["manifest: missing, or not this server's"]))
        seen: dict[str, str] = {}
        for backup_id in choose(there, notes):
            result = SetCheck(backup_id)
            results.append(result)
            try:
                check_set(ctx, result, seen, enough)
            except (Stopped, DestinationError) as exc:
                result.broke_off = broke_off or f"destination:{getattr(exc, 'reason', exc)}"
                broke_off = result.broke_off
                break
            except Exception as exc:
                logger.exception("the weekly check of the backups broke off")
                result.broke_off = broke_off = f"unexpected:{type(exc).__name__}"
                break
            if result.problems and backup_id not in list_sets(ctx.destination):
                results.remove(result)  # retention, away from this server, has just removed it
                continue
            if result.doubts and backup_id in notes.damaged:
                # Damaged when there was something to compare it with: no doubt is
                # an end of that.
                result.problems.append("found damaged before, and not comparable now")
            if not result.problems:
                notes.read[backup_id] = started.isoformat()
        if broke_off is None and ctx.config.minutes == "on":
            minutes = look_through(ctx.destination, ctx.signing, stop=enough,
                                   since=started - timedelta(days=MINUTES_DAYS))  # fmt: skip
        damaged = [one.backup_id for one in results if one.problems and one.backup_id in there]
        well = {one.backup_id for one in results if not one.problems and one.broke_off is None}
        notes.damaged = sorted({*damaged, *(set(notes.damaged) & set(there)) - well})
        notes.read = {k: v for k, v in notes.read.items() if k in there}
        _remember(work, _STATE, {"read": notes.read, "damaged": notes.damaged})
        well_read = {blob for blob, found in seen.items() if found == "ok"}
        bad = {blob for one in results for blob in one.damaged_blobs}
        note_damaged_blobs(work, (set(damaged_blobs(work)) | bad) - well_read)
    except DestinationError as exc:
        broke_off = f"destination:{exc.reason}"
    except Exception as exc:
        logger.exception("the weekly check of the backups broke off")
        broke_off = f"unexpected:{type(exc).__name__}"

    # What was found stands, whatever happened afterwards.
    lost = [one for one in (minutes.problems if minutes else []) if not one.endswith(MENDED)]
    if any(one.problems for one in results):
        record.status, record.error_code = "failed", "a_set_is_damaged"
    elif lost:
        record.status, record.error_code = "failed", "a_piece_of_the_minutes_is_missing"
    elif broke_off == "stopped":
        record.status = "skipped"
    elif broke_off is not None:
        record.status, record.error_code = "failed", broke_off
    elif not results:
        record.status, record.error_code = "failed", "no_set_to_check"
    elif any(one.doubts for one in results):
        record.status, record.error_code = "incomplete", "blobs_not_comparable"
    else:
        record.status, record.verified = "succeeded", True
    record.backup_id = results[0].backup_id if results else None
    record.object_count = sum(one.blobs for one in results)
    record.details = {
        "sets": [one.as_dict() for one in results], "broke_off": broke_off,
        "minutes": asdict(minutes) | {"problems": minutes.problems[:20]} if minutes else None,
    }  # fmt: skip
    problems = [f"{one.backup_id}: {problem}" for one in results for problem in one.problems]
    problems += lost
    record.error_summary = "; ".join(problems)[:500] or None
    record.finished_at = max(ctx.clock(), started)
    ctx.recorder.finish(record)
    log = logger.info if record.status in ("succeeded", "skipped") else logger.error
    log("weekly check of the backups: %s", record.status, extra={"error_code": record.error_code})
    return record


def _complete_sets(ctx: BackupContext) -> list[str]:
    """Newest first: the sets that a restore would take. One whose manifest does not
    verify is named too, so that the check says so."""
    found = []
    for backup_id in list_sets(ctx.destination):
        try:
            body = read_manifest(ctx.destination, backup_id, [ctx.signing.signer])
        except SetRefused as exc:
            if "not trusted" in exc.reason:
                # Another key's, from before a change of keys (BK-12), or a forgery:
                # not this check's to tell, and retention keeps it. When it stands in
                # place of this server's own last set, that set is missed above.
                continue
            found.append(backup_id)
            continue
        if body.get("status") == manifest_mod.STATUS_COMPLETE:
            found.append(backup_id)
    return found


def _remember(work: Path, name: str, what: Any) -> None:
    try:
        tmp = work / f"{name}.tmp"
        tmp.write_text(json.dumps(what), encoding="utf-8")
        tmp.replace(work / name)
    except OSError:
        logger.warning("could not note what the weekly check found", extra={"file": name})
