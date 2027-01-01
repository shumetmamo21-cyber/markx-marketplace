"""Whom MarkX deleted, kept beside the backups (D-204).

A backup is older than what happened after it. Somebody who had the own account deleted since would
be back with it. So the backup service writes a list to the store, `gone/`, each time somebody was
deleted: an id and a time for each, and nothing else of anybody. It is encrypted and signed as a
secrets copy is, and only the recovery key opens it. Whoever brings a backup back takes the list
from the store (`python -m markx.backup gone`), and the site deletes them again before it opens
(`python -m markx.leaving again`; `deploy.sh` does it).

Every list holds everybody that its database knew of. A database that was just brought back knows
fewer, so all lists count together (`everyone`), and none is ever replaced.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import json
import logging
import tempfile
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from psycopg import errors

from markx.backup import crypto
from markx.backup.crypto import RecoveryKey, SignatureError, SignerKey
from markx.backup.destination import Destination, DestinationError
from markx.backup.runner import BackupContext

logger = logging.getLogger("markx.backup.gone")
FORMAT = "markx-deleted/1"
PREFIX = "gone/"
MAX_BYTES = 64 * 1024 * 1024
Line = dict[str, str]


def in_the_database(ctx: BackupContext) -> list[Line]:
    """One line for each that is done. An older database has no such table, and nobody deleted."""
    try:
        with ctx.server.connect(ctx.config.database, autocommit=True, connect_timeout=10) as conn:
            rows = conn.execute(
                "select user_id, order_id, done_at from account_deletions "
                "where done_at is not null order by done_at, id"
            ).fetchall()
    except errors.UndefinedTable:
        return []
    return [
        {
            ("user_id" if user_id is not None else "order_id"): str(user_id or order_id),
            "done_at": done_at.astimezone(UTC).isoformat(),
        }
        for user_id, order_id, done_at in rows
    ]


def seal(lines: list[Line], ctx: BackupContext, now: datetime) -> bytes:
    sealed = crypto.encrypt_bytes(ctx.recipient, json.dumps(lines).encode("ascii"))
    envelope = {
        "format": FORMAT,
        "created_at": now.astimezone(UTC).isoformat(),
        "number": len(lines),
        "ciphertext_sha256": hashlib.sha256(sealed).hexdigest(),
        "ciphertext": base64.b64encode(sealed).decode("ascii"),
    }
    return json.dumps(crypto.sign_document(envelope, ctx.signing)).encode("ascii")


class Gone:
    """The service's side: a new list as soon as somebody was deleted."""

    def __init__(self, ctx: BackupContext) -> None:
        self.ctx = ctx
        self.sent: str | None = None  # what the last list held; unknown after a start

    def turn(self) -> bool:
        lines = in_the_database(self.ctx)
        what = hashlib.sha256(json.dumps(lines).encode("ascii")).hexdigest()
        if not lines or what == self.sent:
            return False
        now = self.ctx.clock()
        # The same list has the same name, so a start of the service sends nothing twice.
        key = f"{PREFIX}{len(lines):09d}-{what[:32]}.json"
        if self.ctx.destination.head(key) is None:
            data = seal(lines, self.ctx, now)
            work = self.ctx.config.work_dir
            work.mkdir(parents=True, exist_ok=True)
            with tempfile.TemporaryDirectory(dir=work, prefix="gone-") as folder:
                path = Path(folder) / "list"
                path.write_bytes(data)
                self.ctx.destination.put_file(key, path, hashlib.sha256(data).hexdigest())
        self.sent = what
        return True


@dataclass(frozen=True, slots=True)
class Everyone:
    lines: list[Line]
    lists: int
    unreadable: list[str]


def _open(data: bytes, keys: dict[str, RecoveryKey], signers: list[SignerKey]) -> list[Line]:
    document: Any = json.loads(data)
    body = crypto.verify_document(document, signers)
    if body.get("format") != FORMAT:
        raise ValueError("another kind of file")
    sealed = base64.b64decode(str(body["ciphertext"]), validate=True)
    lines = json.loads(crypto.decrypt_bytes(sealed, keys))
    return [
        {str(k): str(v) for k, v in line.items() if k in ("user_id", "order_id", "done_at")}
        for line in lines
    ]


def everyone(
    destination: Destination, *, keys: dict[str, RecoveryKey], signers: list[SignerKey]
) -> Everyone:
    """Of every list that is ours. One that is not ours, or damaged, is named and stops nothing; a
    store that does not answer stops everything."""
    found: dict[str, Line] = {}
    lists, unreadable = 0, []
    for one in destination.list(PREFIX):
        try:
            lines = _open(destination.read_bytes(one.key, limit=MAX_BYTES), keys, signers)
        except DestinationError as exc:
            # A file that is too large is none of ours. A store that does not answer, or refuses, is
            # another thing: then nobody knows who is missing, and nothing may go on.
            if str(exc) != "object_too_large":
                raise
            unreadable.append(one.key)
            continue
        except (
            ValueError, KeyError, TypeError, AttributeError, binascii.Error, SignatureError,
            crypto.DecryptionError,
        ):  # fmt: skip
            unreadable.append(one.key)
            continue
        lists += 1
        for line in lines:
            found.setdefault(line.get("user_id") or line["order_id"], line)
    return Everyone(sorted(found.values(), key=lambda line: line["done_at"]), lists, unreadable)
