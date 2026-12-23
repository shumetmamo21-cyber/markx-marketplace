"""The rehearsal's last question (D-138): is what came back exactly what was there?

A restore counts rows and checks each file's checksum against the set's own list.
Neither tells when the backup never took something, or a restore wrote it another
way: what shops sold as files was in every set, and no restore could bring it back
(D-133). So on a laptop and on GitHub, where the original still stands beside the
copy, everything is compared with it:

- **every table**, all its columns and rows, as PostgreSQL itself writes them out,
  byte for byte. A table without a single row proves nothing and fails;
- **every file** of both stores, byte for byte. Each kind of file in
  `core/files.py` must be there; a stored file, or a column of the database
  that looks like a file's name, that nobody has named there fails.

`scripts/one_of_everything.py` makes one example of each first. Never on a server:
it needs the original and a restored copy side by side.
"""

from __future__ import annotations

import hashlib
from collections.abc import Mapping
from datetime import datetime
from typing import Any

from psycopg import Connection, sql

from markx.backup.database import PgServer
from markx.backup.references import unnamed_columns
from markx.backup.sources import Skipped, Source
from markx.core.files import KINDS, kind_of
from markx.core.storage import ObjectStore, StoredFileMissing, StoreName

Row = tuple[str, bool, str]
STORES: tuple[StoreName, ...] = ("private", "public")


def tables(conn: Connection[Any]) -> list[str]:
    rows = conn.execute(
        "select tablename from pg_tables where schemaname = 'public' order by tablename"
    ).fetchall()
    return [str(row[0]) for row in rows]


def table_digest(conn: Connection[Any], table: str, *, before: datetime | None) -> tuple[int, str]:
    """A table's rows and a hash of their bytes, in the order of those bytes.
    `before`: rows of `backup_runs` from then on are the rehearsal's own, which goes
    on writing them, and are left out."""
    only: sql.Composable = sql.SQL("")
    if before is not None and table == "backup_runs":
        only = sql.SQL("where started_at < {}").format(sql.Literal(before))
    statement = sql.SQL('copy (select t.* from {} t {} order by t::text collate "C") to stdout')
    digest = hashlib.sha256()
    rows = 0
    with (
        conn.cursor() as cursor,
        cursor.copy(statement.format(sql.Identifier("public", table), only)) as copy,
    ):
        for chunk in copy:
            data = bytes(chunk)
            digest.update(data)
            rows += data.count(b"\n")
    return rows, digest.hexdigest()


def compare_tables(
    server: PgServer, original: str, restored: str, *, before: datetime
) -> list[Row]:
    checks: list[Row] = []
    with server.connect(original) as was, server.connect(restored) as now:
        for conn in (was, now):
            # The same words for the same value on both sides, whatever the server says.
            conn.execute("set timezone = 'UTC'")
            conn.execute("set extra_float_digits = 3")
        names, back = tables(was), tables(now)
        checks.append(("the same tables", names == back, _differ(names, back)))
        empty: list[str] = []
        other: list[str] = []
        for name in names:
            if name not in back:
                continue
            rows, digest = table_digest(was, name, before=before)
            if rows == 0:
                empty.append(name)
            if (rows, digest) != table_digest(now, name, before=before):
                other.append(name)
        checks.append((
            "every table came back byte for byte", not other,
            f"different: {', '.join(other)}" if other else f"{len(names)} tables",
        ))  # fmt: skip
        checks.append((
            "an example of every table", not empty,
            f"without a row, so nothing is proved: {', '.join(empty)} "
            "(scripts/one_of_everything.py)" if empty else "",
        ))  # fmt: skip
        unnamed = unnamed_columns(was)
        checks.append((
            "every column that names a file is known", not unnamed,
            f"{', '.join(unnamed)}: a new kind of file? (core/files.py, KINDS)"
            if unnamed else "",
        ))  # fmt: skip
    return checks


def compare_files(source: Source, restored: Mapping[StoreName, ObjectStore]) -> list[Row]:
    seen: set[str] = set()
    unknown: list[str] = []
    lost: list[str] = []
    other: list[str] = []
    count = 0
    for store in STORES:
        for item in source.list(store):
            if isinstance(item, Skipped):
                unknown.append(f"{store}: a file that was passed over ({item.reason})")
                continue
            count += 1
            kind = kind_of(store, item.key)
            if kind is None:
                unknown.append(f"{store}:{item.key.split('/')[0]}/")
            else:
                seen.add(kind)
            try:
                copy = restored[store].get(item.key)
            except StoredFileMissing:
                lost.append(f"{store}:{item.key}")
                continue
            with source.open(item) as stream:
                if stream.read() != copy:
                    other.append(f"{store}:{item.key}")
    missing = sorted(set(KINDS) - seen)
    return [
        ("every file came back byte for byte", not lost and not other,
         f"{count} files" + (f"; missing: {', '.join(lost[:5])}" if lost else "")
         + (f"; different: {', '.join(other[:5])}" if other else "")),
        ("an example of every kind of file", not missing,
         f"none of: {', '.join(missing)} (scripts/one_of_everything.py)" if missing else
         f"{len(seen)} kinds"),
        ("every stored file is of a known kind", not unknown,
         f"{', '.join(sorted(set(unknown))[:5])}: a new kind of file? (core/files.py, KINDS)"
         if unknown else ""),
    ]  # fmt: skip


def _differ(names: list[str], back: list[str]) -> str:
    gone, new = sorted(set(names) - set(back)), sorted(set(back) - set(names))
    return "; ".join(
        text for text in (
            f"missing: {', '.join(gone)}" if gone else "", f"new: {', '.join(new)}" if new else "",
        ) if text
    ) or f"{len(names)}"  # fmt: skip
