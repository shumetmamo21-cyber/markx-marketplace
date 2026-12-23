"""The weekly check of the sets themselves (BK-11, D-138).

A backup is read back when it is written, and never again: a set that has gone
bad since would be found when it is needed. So once a week, at night, after that
night's backup, the service reads two sets completely, the newest and one older
one (the one whose last check is longest ago), and compares every byte's checksum:

- the manifest: signed by this service's key;
- the dump, the file list, the details, the blob list: with the manifest;
- every blob: with what this server wrote down when it uploaded it (the ledger),
  or, for one it has no note of, with the checksum the store keeps beside it.

**The recovery key is not on the server, so nothing is decrypted here:** that a
set can be opened and brought back is proved by the rehearsal and the monthly
drill. What is proved here is that the bytes are still the ones that were
checked then.

The result is one row of `backup_runs` (kind `verify`), which the worker's watch
turns into alerts: a problem, a doubt, or no check for too long. A failed check
is tried again the next night. It changes nothing at the destination, takes no
lock, so neither a backup nor a deployment waits for it, and reads piece by
piece: it needs no more memory for a large set than for a small one.
"""

from __future__ import annotations

import hashlib
import json
import logging
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from markx.backup import manifest as manifest_mod
from markx.backup.destination import Destination, DestinationError, ObjectMissing
from markx.backup.records import RunRecord
from markx.backup.restore import SetRefused, list_sets, read_manifest
from markx.backup.runner import BackupContext, known_checksums, real_blobs

logger = logging.getLogger("markx.backup.weekly")

# PROVISIONAL (P-138-1): once a week. A few hours less, so that it keeps its night.
EVERY = timedelta(days=6, hours=12)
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

    def as_dict(self) -> dict[str, Any]:
        # At most a few names of each: the row is for people.
        return {"backup_id": self.backup_id, "pieces": self.pieces, "blobs": self.blobs,
                "problems": self.problems[:20], "problem_count": len(self.problems),
                "doubts": self.doubts[:20], "doubt_count": len(self.doubts)}  # fmt: skip


class Stopped(Exception):
    """The service was told to stop: the check begins again the next night."""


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


def check_set(
    ctx: BackupContext, backup_id: str, seen: dict[str, str], stop: Callable[[], bool]
) -> SetCheck:
    """Reads one set completely. `seen`: the blobs another set of this check has
    read already, and what was found."""
    result = SetCheck(backup_id)
    destination = ctx.destination
    try:
        body = read_manifest(destination, backup_id, [ctx.signing.signer])
    except SetRefused as exc:
        result.problems.append(f"manifest: {exc.reason}")
        return result
    files, database = body["files"], body["database"]
    pieces = [
        ("database.dump.mxb", database["object"], database["ciphertext_sha256"]),
        ("files.index.mxb", files["index_object"], files["index_ciphertext_sha256"]),
    ]
    if "details" in body:  # not in a set from before D-138
        pieces.append(
            ("details.mxb", body["details"]["object"], body["details"]["ciphertext_sha256"])
        )
    for name, key, expected in pieces:
        try:
            good = _hash(destination, key, stop) == expected
        except ObjectMissing:
            result.problems.append(f"{name}: missing")
            continue
        result.pieces += 1
        if not good:
            result.problems.append(f"{name}: altered")
    try:
        listed = destination.read_bytes(files["blobs_object"], limit=256 * 1024 * 1024)
    except ObjectMissing:
        result.problems.append("blobs.txt: missing")
        return result
    result.pieces += 1
    if hashlib.sha256(listed).hexdigest() != files["blobs_sha256"]:
        result.problems.append("blobs.txt: altered")
        return result
    checksums = known_checksums(ctx)
    for blob in real_blobs(ctx.signing, backup_id, listed.decode("ascii").splitlines()):
        found = seen.get(blob)
        if found is None:
            found = seen[blob] = _check_blob(destination, blob, checksums.get(blob), stop)
        result.blobs += 1
        if found == "unproved":
            result.doubts.append(blob[:16])
        elif found != "ok":
            result.problems.append(f"blob {blob[:16]}: {found}")
    return result


def _check_blob(
    destination: Destination, blob: str, expected: str | None, stop: Callable[[], bool]
) -> str:
    key = manifest_mod.blob_key(blob)
    try:
        found = _hash(destination, key, stop)
        expected = expected or destination.stated_sha256(key)
    except ObjectMissing:
        return "missing"
    if expected is None:
        return "unproved"
    return "ok" if found == expected else "altered"


def _state(work: Path) -> dict[str, str]:
    try:
        found = json.loads((work / _STATE).read_text(encoding="utf-8"))
        return {str(k): str(v) for k, v in found.items()}
    except (OSError, ValueError, AttributeError):
        return {}


def choose(sets: list[str], checked: dict[str, str]) -> list[str]:
    """The newest set, and the older one whose last check is longest ago: one never
    checked first, and of those the oldest. `sets`: newest first."""
    if len(sets) < 2:
        return sets
    older = min(reversed(sets[1:]), key=lambda backup_id: checked.get(backup_id, ""))
    return [sets[0], older]


def run_weekly_check(ctx: BackupContext, *, stop: Callable[[], bool] = lambda: False) -> RunRecord:
    """One check, written down whatever happens. Never raises."""
    work = ctx.config.work_dir.resolve()
    started = ctx.clock()
    record = RunRecord(
        kind="verify", environment=ctx.config.env, destination=ctx.destination.identity,
        offsite=ctx.destination.offsite, started_at=started,
    )  # fmt: skip
    ctx.recorder.abandon_running("verify", started)
    ctx.recorder.start(record)
    results: list[SetCheck] = []
    try:
        checked = _state(work)
        complete = _complete_sets(ctx)
        seen: dict[str, str] = {}
        for backup_id in choose(complete, checked):
            result = check_set(ctx, backup_id, seen, stop)
            if result.problems and backup_id not in list_sets(ctx.destination):
                continue  # retention, away from this server, has just removed it
            results.append(result)
            if not result.problems:
                checked[backup_id] = started.isoformat()
        if not results:
            record.status, record.error_code = "failed", "no_set_to_check"
        elif any(result.problems for result in results):
            record.status, record.error_code = "failed", "a_set_is_damaged"
        elif any(result.doubts for result in results):
            record.status, record.error_code = "incomplete", "blobs_not_comparable"
        else:
            record.status, record.verified = "succeeded", True
        _remember(work, {k: v for k, v in checked.items() if k in complete})
    except Stopped:
        record.status, record.details = "skipped", {"reason": "the service was told to stop"}
    except DestinationError as exc:
        record.status, record.error_code = "failed", f"destination:{exc.reason}"
    except Exception as exc:
        logger.exception("the weekly check of the backups broke off")
        record.status, record.error_code = "failed", f"unexpected:{type(exc).__name__}"
    record.backup_id = results[0].backup_id if results else None
    record.object_count = sum(result.blobs for result in results)
    if results:
        record.details = {"sets": [result.as_dict() for result in results]}
        problems = [f"{r.backup_id}: {p}" for r in results for p in r.problems]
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
                # not this check's to tell, and retention keeps it.
                continue
            found.append(backup_id)
            continue
        if body.get("status") == manifest_mod.STATUS_COMPLETE:
            found.append(backup_id)
    return found


def _remember(work: Path, checked: dict[str, str]) -> None:
    try:
        path = work / _STATE
        tmp = path.with_name(_STATE + ".tmp")
        tmp.write_text(json.dumps(checked), encoding="utf-8")
        tmp.replace(path)
    except OSError:
        logger.warning("could not note which backup sets were checked")
