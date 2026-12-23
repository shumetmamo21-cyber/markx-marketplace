"""What the database says must exist (D-094): file references and row counts.

Both run on a plain psycopg connection, so they work on the live database
(inside the backup's exported snapshot) and on a restored copy alike.

**File references.** Every stored file a row points to:

- `seller_documents.file_key` and `problem_photos.file_key`, private;
- `product_images.source_key`, private, when set;
- the two renditions `<file_key>-320.webp` and `<file_key>-1200.webp`,
  public, once `processed_at` is set, and only while they are there: those of a
  picture that was taken down are taken out (`public_copies_removed_at`, D-137;
  a set made before that column has them all);
- a shop's logo, `<stores.logo_key>-256.webp`, public (S-03, D-106);
- `gate_photos.file_key`, private (C-08, D-107), once that table exists;
- `digital_assets.storage_key`, private, for a digital item's file (D-115;
  a link has no file), once that table exists.

`order_items.image_key` exists in the schema but nothing writes it today; if
it ever holds a value, it is counted as an *unclassified* reference, which
fails verification until this module learns which store it lives in.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any, LiteralString

from psycopg import Connection, sql

from markx.core.storage import StoreName
from markx.images.service import MAIN_SIDE, THUMB_SIDE
from markx.sellers.logos import logo_file


@dataclass(frozen=True, slots=True)
class KindOfFile:
    """One kind of file that MarkX keeps: where, and how its name begins."""

    store: StoreName
    prefix: str
    # The columns that name such files; none for a file that no row names.
    columns: tuple[str, ...] = ()


# **Every kind of file that MarkX keeps** (D-138). The rehearsal of a restore, on
# GitHub, makes one example of each, brings it back and compares it byte for byte
# (`contents.py`, `scripts/one_of_everything.py`), and fails when it meets a file
# or a column of the database that is not named here. So a new kind of file is
# added here, in `file_references` below where a row names it, and as an example.
KINDS: dict[str, KindOfFile] = {
    "seller_document": KindOfFile("private", "seller-documents/", ("seller_documents.file_key",)),
    "problem_photo": KindOfFile("private", "problem-photos/", ("problem_photos.file_key",)),
    "gate_photo": KindOfFile("private", "gate-photos/", ("gate_photos.file_key",)),
    "picture_source": KindOfFile(
        "private", "product-image-sources/", ("product_images.source_key",)
    ),
    "picture_copy": KindOfFile("public", "products/", ("product_images.file_key",)),
    "store_logo": KindOfFile("public", "stores/", ("stores.logo_key",)),
    # A logo that no shop shows any more (D-137): the record of actions has its key.
    "store_logo_taken_down": KindOfFile("private", "logos-taken-down/"),
    "digital_file": KindOfFile("private", "digital/", ("digital_assets.storage_key",)),
    # The watch's own small picture, by which it asks whether the store is private.
    "privacy_canary": KindOfFile("private", "ops/"),
}
# Columns named like a file's that name none.
NOT_FILES = frozenset(
    {
        "categories.path",
        "ops_alerts.key",
        "product_variants.attribute_key",
        "products.proposal_key",
        "rate_limit_counters.bucket",
        "search_documents.category_path",
        "settings.key",
        "order_items.image_key",  # nothing writes it: see `unclassified_references`
    }
)


def kind_of(store: str, key: str) -> str | None:
    """The kind of a stored file, by its name."""
    for name, kind in KINDS.items():
        if kind.store == store and key.startswith(kind.prefix):
            return name
    return None


def unnamed_columns(conn: Connection[Any]) -> list[str]:
    """Columns that look like a file's name and that nobody has decided about."""
    known = {column for kind in KINDS.values() for column in kind.columns} | NOT_FILES
    rows = conn.execute(
        "select table_name || '.' || column_name from information_schema.columns "
        "where table_schema = 'public' and data_type in ('text', 'character varying') "
        "and column_name ~ '(^|_)(key|file|path|object|blob|bucket|url|image|photo|picture|video|"
        "document|attachment)$' and column_name !~ '^(idempotency|proposal)_key$' order by 1"
    ).fetchall()
    return [str(row[0]) for row in rows if str(row[0]) not in known]


@dataclass(frozen=True, slots=True, order=True)
class FileReference:
    store: StoreName
    key: str
    kind: str


def _has_schema(conn: Connection[Any]) -> bool:
    row = conn.execute("select to_regclass('public.product_images') is not null").fetchone()
    return bool(row and row[0])


def file_references(conn: Connection[Any]) -> list[FileReference]:
    if not _has_schema(conn):
        return []  # not migrated yet: no row can refer to a file
    refs: list[FileReference] = []
    rows: Iterable[tuple[Any, ...]] = conn.execute(
        "select file_key from seller_documents order by id"
    ).fetchall()
    refs += [FileReference("private", row[0], "seller_document") for row in rows]
    rows = conn.execute("select file_key from problem_photos order by id").fetchall()
    refs += [FileReference("private", row[0], "problem_photo") for row in rows]
    # A restore of an older set may predate migration 0043.
    taken_out = conn.execute(
        "select exists (select 1 from information_schema.columns where table_schema = 'public' "
        "and table_name = 'product_images' and column_name = 'public_copies_removed_at')"
    ).fetchone()
    there: LiteralString = "processed_at is not null"
    if taken_out and taken_out[0]:
        there += " and public_copies_removed_at is null"
    rows = conn.execute(
        sql.SQL("select file_key, source_key, {} from product_images order by id").format(
            sql.SQL(there)
        )
    ).fetchall()
    for file_key, source_key, processed in rows:
        if source_key is not None:
            refs.append(FileReference("private", source_key, "picture_source"))
        if processed:
            refs.append(FileReference("public", f"{file_key}-{THUMB_SIDE}.webp", "picture_thumb"))
            refs.append(FileReference("public", f"{file_key}-{MAIN_SIDE}.webp", "picture_main"))
    rows = conn.execute(
        "select logo_key from stores where logo_key is not null order by id"
    ).fetchall()
    refs += [FileReference("public", logo_file(row[0]), "store_logo") for row in rows]
    # A restore of an older set may predate migration 0023.
    gate_table = conn.execute("select to_regclass('public.gate_photos') is not null").fetchone()
    if gate_table and gate_table[0]:
        rows = conn.execute("select file_key from gate_photos order by id").fetchall()
        refs += [FileReference("private", row[0], "gate_photo") for row in rows]
    # ... and migration 0027 (D-115): the files of digital items.
    digital_table = conn.execute(
        "select to_regclass('public.digital_assets') is not null"
    ).fetchone()
    if digital_table and digital_table[0]:
        rows = conn.execute(
            "select storage_key from digital_assets where storage_key is not null order by id"
        ).fetchall()
        refs += [FileReference("private", row[0], "digital_file") for row in rows]
    return sorted(refs)


def unclassified_references(conn: Connection[Any]) -> int:
    if not _has_schema(conn):
        return 0
    row = conn.execute("select count(*) from order_items where image_key is not null").fetchone()
    return int(row[0]) if row else 0


def row_counts(conn: Connection[Any]) -> dict[str, int]:
    """Every table of the public schema and its exact row count."""
    tables = [
        row[0]
        for row in conn.execute(
            "select tablename from pg_tables where schemaname = 'public' order by tablename"
        ).fetchall()
    ]
    counts: dict[str, int] = {}
    for table in tables:
        row = conn.execute(
            sql.SQL("select count(*) from {}").format(sql.Identifier("public", table))
        ).fetchone()
        counts[table] = int(row[0]) if row else 0
    return counts


def alembic_revision(conn: Connection[Any]) -> str | None:
    """The migration the database is at; None before the first migration (a
    first deployment backs up the empty database before migrating it)."""
    exists = conn.execute("select to_regclass('public.alembic_version') is not null").fetchone()
    if not (exists and exists[0]):
        return None
    row = conn.execute("select version_num from alembic_version").fetchone()
    return str(row[0]) if row else None


def schema_problems(conn: Connection[Any]) -> list[str]:
    """Structural damage a restore must not have: invalid indexes and
    constraints that were never validated."""
    problems: list[str] = []
    row = conn.execute(
        "select count(*) from pg_index i join pg_class c on c.oid = i.indrelid "
        "join pg_namespace n on n.oid = c.relnamespace "
        "where n.nspname = 'public' and not (i.indisvalid and i.indisready)"
    ).fetchone()
    if row and row[0]:
        problems.append(f"{row[0]} invalid indexes")
    row = conn.execute(
        "select count(*) from pg_constraint c join pg_namespace n on n.oid = c.connamespace "
        "where n.nspname = 'public' and not c.convalidated"
    ).fetchone()
    if row and row[0]:
        problems.append(f"{row[0]} constraints not validated")
    return problems


@dataclass(frozen=True, slots=True)
class DatabaseIdentity:
    name: str
    server_version: str
    system_identifier: str | None


def database_identity(conn: Connection[Any]) -> DatabaseIdentity:
    row = conn.execute("select current_database(), current_setting('server_version')").fetchone()
    assert row is not None
    system_identifier: str | None = None
    try:
        with conn.transaction():
            ident = conn.execute(
                "select system_identifier::text from pg_control_system()"
            ).fetchone()
            system_identifier = str(ident[0]) if ident else None
    except Exception:  # not every role may read it; the identity is then name and version
        system_identifier = None
    return DatabaseIdentity(str(row[0]), str(row[1]), system_identifier)
