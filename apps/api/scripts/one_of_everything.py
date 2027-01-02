"""One example of everything MarkX keeps, for the rehearsal of a restore (D-138).

    uv run python -m scripts.seed_demo          first: shops, products, a buyer
    uv run python -m scripts.one_of_everything  then this

It puts one row into every table that has none, and one file of every kind in
`markx/core/files.py` (`KINDS`) into the stores, each the way its own row
names it. `python -m markx.backup drill --everything` then backs all of it up,
brings it back and compares it byte for byte (`markx/backup/contents.py`).

**A new table** gets a row by itself: its values are worked out from its columns
and its rules. Where the rules say more than one column can tell (two dates in an
order, a code only with a status), the row is written in `ROWS` below; the message
of the database says which rule. **A new kind of file** is named in `KINDS` and gets
its example in `files`; until then the rehearsal fails.

Laptop and CI only: it writes past the application's own rules, as the database's
superuser. Nothing in it is real.

A column that no row has a value in would prove nothing, so those get one too, in the
first row, wherever the table's rules let it stand alone. The others are printed.
"""

from __future__ import annotations

import io
import json
import re
import sys
import uuid
import zipfile
from typing import Any

import psycopg
from PIL import Image
from psycopg import Connection, sql

from markx.backup.config import BackupConfig
from markx.backup.contents import tables
from markx.backup.database import PgServer
from markx.core.config import get_config
from markx.core.files import KINDS
from markx.core.storage import ObjectStore, get_private_storage, get_public_storage
from markx.images.service import MAIN_SIDE, THUMB_SIDE
from markx.sellers.logos import kept_logo_file, logo_file

WHEN = "2026-12-01T09:30:15.123456+00:00"
LATER = "2026-12-02T10:45:30.654321+00:00"
# Letters and signs that a dump must not change: Amharic, a tab, a backslash, quotes.
WORDS = "ምሳሌ example\t\\N \"'%ü"

# In `ROWS`: the first row of the table that this column points at.
A_PARENT = object()
HASH = b"\x00\x01\\N\xff" + bytes(27)  # 32 bytes, as every hash that is kept

# What the columns alone cannot tell. Every other value of a row is worked out.
ROWS: dict[str, dict[str, Any]] = {
    "account_invitations": {"kind": "seller_member", "seller_id": A_PARENT},
    # One reader, by a link; and a correction that was taken.
    "amharic_readings": {
        "verdict": "better", "better": "{count} ዕቃዎች", "better_hash": "0" * 32,
        "link_id": A_PARENT, "decision": "taken",
        "decided_by_user_id": A_PARENT, "decided_at": LATER, "live_since": LATER,
    },
    "brought_channels": {
        "channel_id": -1_001_000_000_001, "title": "የምሳሌ ቻናል", "state": "allowed", "held_at": WHEN,
        "decided_at": LATER, "decided_by": A_PARENT,
    },
    "brought_photos": {
        "file_id": "example", "state": "ready", "file_key": "brought/example-1",
        "small_key": "brought/example-1-small", "width": 30, "height": 20,
    },
    "brought_posts": {"words": "ስልክ 12,500 ብር", "channel_id": -1_001_000_000_001},
    "carts": {"user_id": A_PARENT},
    "digital_assets": {
        "kind": "file", "storage_key": "digital/example/pdf", "file_name": "ምሳሌ.pdf",
        "content_type": "application/pdf", "size_bytes": 1, "sha256": "0" * 64,
    },
    "dispute_replaced_items": {"key_encrypted": HASH},
    "email_messages": {"purpose": "confirm", "user_id": A_PARENT},
    "gate_photos": {"file_key": "gate-photos/example-1"},
    "rider_links": {
        "shipment_id": A_PARENT, "made_by": "seller", "created_at": WHEN, "expires_at": LATER,
        "opened_at": LATER, "ended_at": LATER, "ended": "handed_over",
    },
    # Kept by email: corrected once, and ended with one press.
    "kept_orders": {
        "channel": "email", "email": "example@example.com", "email_ref": HASH, "language": "am",
        "corrected_at": LATER, "stopped_at": LATER, "stop_reason": "stopped",
    },
    # A phone that says yes to an account's news (D-203).
    "phones": {
        "endpoint": "https://example.com/phone", "point": HASH + HASH + b"\x04", "secret": HASH[:16],
        "language": "am", "key_ref": "0" * 16, "user_id": A_PARENT, "session_id": A_PARENT,
    },
    # Somebody asked to delete the own account (D-204).
    "account_deletions": {"user_id": A_PARENT, "order_id": None},
    # Telegram said that the bot is prepared (D-202).
    "telegram_app_state": {"ready": True, "ready_since": WHEN},
    "orders": {
        "code": "MX-34679A", "buyer_user_id": A_PARENT, "delivery_zone_id": A_PARENT,
        "currency": "ETB", "items_total_santim": 100, "delivery_total_santim": 25,
        "grand_total_santim": 125, "is_digital": False,
    },
    # A number that Telegram confirmed for an order, and somebody who was turned away (D-208).
    "number_proofs": {
        "browser_hash": HASH, "token_hash": HASH, "phone": "+251911000000", "state": "asked",
        "confirmed_at": None,
    },
    "payment_claims": {"method": "telebirr"},
    # What somebody has hidden, and a buyer from whom a shop takes no orders (D-216).
    "hidden_shops": {"user_id": A_PARENT, "browser_hash": None},
    "hidden_writers": {
        "user_id": A_PARENT, "browser_hash": None, "writer_user_id": A_PARENT, "question_id": None,
        "review_id": None,
    },
    "buyer_refusals": {
        "user_id": A_PARENT, "phone_hash": None, "question_id": None, "seller_order_id": A_PARENT,
        "ended_at": None, "ended_by_user_id": None,
    },
    "price_reminders": {"hidden": 0, "soon": 2, "first_day": "2026-12-05"},
    "product_requests": {
        "query": "Kettle", "wish": "kettle", "status": "added", "answer": "added",
        "answered_at": LATER, "called_at": LATER, "called_by_user_id": A_PARENT,
        "contact_phone": "+251911000000",
    },
    # Two columns together name the version that was accepted.
    "rule_acceptances": {
        "how": "applied", "seller_id": A_PARENT, "kind": "shops", "version": 1,
    },
    # The buyer could not show the code, and MarkX called (D-183).
    "phone_confirmations": {
        "reached": "Abebe Kebede (example)", "phone": "0911 00 09 50",
        "status_before": "out_for_delivery", "confirmed_by_user_id": A_PARENT,
    },
    # Kept away by MarkX; one that the shop said has a day (D-171).
    "rest_days": {"day": "2027-01-07", "name_en": "Christmas", "name_am": "ገና"},
    # Answered, and taken down by staff (D-172).
    "product_questions": {
        "body": "ሳጥኑ ተዘግቷል? Is the box closed?", "answer": "አዎ። Yes.", "answered_at": LATER,
        "asker_user_id": A_PARENT, "idempotency_key": "example-question", "taken_down_at": LATER,
        "taken_down_by_user_id": A_PARENT, "taken_down_reason": "Example",
    },
    "rule_texts": {"kind": "shops", "version": 1},
    "search_synonyms": {"term_normalized": "one", "expansion_normalized": "ሁለት"},
    "search_words": {
        "code": "example", "what": "goods", "english": ["example"], "amharic": ["ምሳሌ"],
        "latin": ["misale"], "broader": ["stationery"], "category": "books-and-stationery",
    },
    "seller_bill_carried": {"amount_santim": 40},
    # Answered, with a word (D-175).
    "seller_bill_claims": {
        "method": "telebirr", "amount_santim": 190, "reference": "BFG7H2K1LM", "answer": "nothing",
        "answered_at": LATER, "answered_by_user_id": A_PARENT,
        "answer_words": "አልደረሰም። It did not come.",
    },
    "seller_bill_more_time": {
        "until": "2026-12-20", "words": "እስከዚያ ቀን ይጠብቃል። It waits until then.",
        "given_by_user_id": A_PARENT,
    },
    "seller_bill_payments": {
        "claim_id": A_PARENT, "reference": "BFG7H2K1LM", "paid_on": "2026-12-05",
        "amount_santim": 190, "for_bill_santim": 150, "recorded_by_user_id": A_PARENT,
    },
    "seller_bills": {
        "month": "2026-11-01", "fees_santim": 300, "reversals_santim": 100, "credit_santim": 50,
        "total_santim": 150,
    },
    "seller_orders": {
        "items_total_santim": 100, "delivery_fee_santim": 25, "total_santim": 125,
    },
    "seller_weekly_reports": {"week_start": "2026-11-30"},
    # A shop's own prices, and another one for a town (D-180).
    "shop_deliveries": {
        "own_town": "shop", "own_carrier": "seller_rider", "own_fee_santim": 6_050, "own_days": 1,
        "other_towns": "all", "other_carrier": "transport", "other_fee_santim": 25_000,
        "other_days": 4,
    },
    "shop_delivery_prices": {
        "town_id": A_PARENT, "sends": True, "fee_santim": 32_050, "days": 5,
    },
    "team_invitations": {"kind": "seller_member", "role": "manager", "seller_id": A_PARENT},
    "telegram_removals": {"status": "waiting_for_staff", "telegram_id": 7_000_000_001},
}  # fmt: skip


# Nothing writes it, and a backup of a database where it has a value says so
# (`markx/backup/references.py`, `unclassified_references`).
STAYS_EMPTY = {"order_items.image_key"}


class NoExample(Exception):
    pass


def _columns(conn: Connection[Any], table: str) -> list[dict[str, Any]]:
    rows = conn.execute(
        "select a.attname, format_type(a.atttypid, a.atttypmod), a.attnotnull, "
        "pg_get_expr(d.adbin, d.adrelid), a.attgenerated <> '' "
        "from pg_attribute a left join pg_attrdef d on d.adrelid = a.attrelid and d.adnum = a.attnum "
        "where a.attrelid = %s::regclass and a.attnum > 0 and not a.attisdropped order by a.attnum",
        (f"public.{table}",),
    ).fetchall()
    return [
        {"name": r[0], "type": r[1], "needed": r[2], "default": r[3], "made": r[4]} for r in rows
    ]


def _parents(conn: Connection[Any], table: str) -> dict[str, tuple[str, str]]:
    """Each column that points at another table, and what it points at."""
    rows = conn.execute(
        "select a.attname, f.relname, b.attname from pg_constraint c "
        "join pg_class f on f.oid = c.confrelid "
        "join pg_attribute a on a.attrelid = c.conrelid and a.attnum = c.conkey[1] "
        "join pg_attribute b on b.attrelid = c.confrelid and b.attnum = c.confkey[1] "
        "where c.contype = 'f' and c.conrelid = %s::regclass and array_length(c.conkey, 1) = 1",
        (f"public.{table}",),
    ).fetchall()
    return {str(r[0]): (str(r[1]), str(r[2])) for r in rows}


def _choices(conn: Connection[Any], table: str) -> dict[str, str]:
    """The first allowed value of a column that takes only some words."""
    found: dict[str, str] = {}
    for (rule,) in conn.execute(
        "select pg_get_constraintdef(oid) from pg_constraint "
        "where contype = 'c' and conrelid = %s::regclass", (f"public.{table}",),
    ).fetchall():  # fmt: skip
        # "CHECK ((kind = ANY (ARRAY['a'::text, ..." or "CHECK ((kind = 'a'::text))"
        one = re.match(r"CHECK \(\(\"?(\w+)\"? = (?:ANY \(ARRAY\[)?'([^']*)'::text", str(rule))
        if one:
            found.setdefault(one[1], one[2])
    return found


def _value(kind: str) -> Any:
    if kind == "uuid":
        return str(uuid.uuid4())
    if kind.startswith("timestamp"):
        return WHEN
    if kind == "date":
        return "2026-12-01"
    if kind in ("smallint", "integer", "bigint"):
        return 1
    if kind.startswith(("numeric", "double", "real")):
        return "0.125"
    if kind == "boolean":
        return True
    if kind == "bytea":
        return HASH
    if kind in ("json", "jsonb"):
        return json.dumps({"words": WORDS, "one": 1, "none": None, "list": [1, "ሁለት"]})
    if kind == "inet":
        return "198.51.100.7"
    if kind.endswith("[]"):
        return [] if not kind.startswith(("text", "character")) else [WORDS]
    if kind.startswith(("text", "character")):
        return WORDS
    raise NoExample(f"no example for a column of type {kind}")


def fill(conn: Connection[Any], table: str) -> None:
    """One row, with only what must be there and what `ROWS` says."""
    known, parents, choices = ROWS.get(table, {}), _parents(conn, table), _choices(conn, table)
    row: dict[str, Any] = {}
    for column in _columns(conn, table):
        name = column["name"]
        if column["made"]:
            continue
        if name in known and known[name] is not A_PARENT:
            row[name] = known[name]
        elif name in parents and (column["needed"] or name in known):
            parent, key = parents[name]
            found = conn.execute(
                sql.SQL("select {} from {} order by 1 limit 1").format(
                    sql.Identifier(key), sql.Identifier(parent)
                )
            ).fetchone()
            if found is None:
                raise NoExample(f"{table}.{name} needs a row of {parent} first")
            row[name] = found[0]
        elif name == "created_at":
            row[name] = WHEN
        elif not column["needed"] or column["default"] is not None:
            continue
        elif name.endswith(("expires_at", "_until")):
            row[name] = LATER
        elif name in choices:
            row[name] = choices[name]
        else:
            row[name] = _value(column["type"])
    values = [json.dumps(v) if isinstance(v, dict) else v for v in row.values()]
    conn.execute(
        sql.SQL("insert into {} ({}) values ({})").format(
            sql.Identifier(table),
            sql.SQL(", ").join(map(sql.Identifier, row)),
            sql.SQL(", ").join([sql.Placeholder()] * len(row)),
        ),
        values,
    )


def fill_columns(conn: Connection[Any], table: str) -> tuple[int, list[str]]:
    """A value in every column that has none in any row, as far as the table's rules
    let one row have it: how many got one, and the names of the others."""
    parents, choices = _parents(conn, table), _choices(conn, table)
    # Columns that point at a row together with another one: triggers are off here, so
    # PostgreSQL would first refuse them when the backup is restored.
    together = {
        str(name)
        for (name,) in conn.execute(
            "select a.attname from pg_constraint c join pg_attribute a "
            "on a.attrelid = c.conrelid and a.attnum = any(c.conkey) "
            "where c.contype = 'f' and c.conrelid = %s::regclass and array_length(c.conkey, 1) > 1",
            (f"public.{table}",),
        ).fetchall()
    }
    count, left = 0, []
    for column in _columns(conn, table):
        name, known = sql.Identifier(column["name"]), sql.Identifier(table)
        empty = f"{table}.{column['name']}" in STAYS_EMPTY
        if column["needed"] or column["made"] or empty or conn.execute(
            sql.SQL("select exists (select 1 from {} where {} is not null)").format(known, name)
        ).fetchone() == (True,):  # fmt: skip
            continue
        if column["name"] in together:
            left.append(f"{table}.{column['name']}")
            continue
        try:
            with conn.transaction():
                if column["name"] in parents:
                    parent, key = parents[column["name"]]
                    value: Any = sql.SQL("(select {} from {} order by 1 limit 1)").format(
                        sql.Identifier(key), sql.Identifier(parent)
                    )
                else:
                    value = sql.Literal(choices.get(column["name"]) or _value(column["type"]))
                done = conn.execute(
                    sql.SQL(
                        "update {t} set {c} = {v} "
                        "where ctid = (select ctid from {t} order by ctid limit 1)"
                    ).format(t=known, c=name, v=value)
                )
                count += done.rowcount
        except (NoExample, psycopg.Error):
            left.append(f"{table}.{column['name']}")
    return count, left


def _empty(conn: Connection[Any]) -> list[str]:
    return [
        name for name in tables(conn)
        if conn.execute(
            sql.SQL("select not exists (select 1 from {})").format(sql.Identifier(name))
        ).fetchone() == (True,)
    ]  # fmt: skip


def fill_tables(conn: Connection[Any]) -> list[str]:
    """A row for every table that has none, parents before children."""
    filled: list[str] = []
    left = _empty(conn)
    while left:
        waiting: dict[str, str] = {}
        for table in left:
            try:
                with conn.transaction():
                    fill(conn, table)
            except (NoExample, psycopg.Error) as exc:
                waiting[table] = str(exc).strip().splitlines()[0]
            else:
                filled.append(table)
        if len(waiting) == len(left):
            raise SystemExit(
                "no example could be made for:\n"
                + "\n".join(f"  {table}: {why}" for table, why in waiting.items())
                + "\nSay in ROWS (scripts/one_of_everything.py) what the rule asks for."
            )
        left = [table for table in left if table in waiting]
    return filled


# -- the files -----------------------------------------------------------------------------


def _picture(kind: str, shade: int) -> bytes:
    out = io.BytesIO()
    Image.new("RGB", (24, 16), (shade, 120, 90)).save(out, kind)
    return out.getvalue()


def _epub() -> bytes:
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as book:
        book.writestr("mimetype", "application/epub+zip", zipfile.ZIP_STORED)
        book.writestr("page.xhtml", "<p>ምሳሌ</p>")
    return out.getvalue()


# Everything a digital item's file may be (D-115), beside the first bytes that say so.
DIGITAL: dict[str, tuple[str, bytes]] = {
    "pdf": ("application/pdf", b"%PDF-1.7\n1 0 obj\n%\xe2\xe3\xcf\xd3\n%%EOF\n"),
    "epub": ("application/epub+zip", _epub()),
    "tagged.mp3": ("audio/mpeg", b"ID3\x04\x00\x00\x00\x00\x00\x0a" + bytes(range(256))),
    "plain.mp3": ("audio/mpeg", b"\xff\xfb\x90\x00" + bytes(range(256))),
    "jpg": ("image/jpeg", _picture("JPEG", 10)),
    "png": ("image/png", _picture("PNG", 20)),
    "webp": ("image/webp", _picture("WEBP", 30)),
}


def files(conn: Connection[Any], private: ObjectStore, public: ObjectStore) -> dict[str, int]:
    """One file of each kind, under the name its row has. A row that names a file
    which was never written (made here, or by an older run) gets it."""
    made = dict.fromkeys(KINDS, 0)

    def put(kind: str, key: str, content_type: str, data: bytes) -> None:
        store = private if KINDS[kind].store == "private" else public
        if not store.exists(key):
            store.put(key, data, content_type)
        made[kind] += 1

    def named(kind: str, table: str, column: str) -> list[str]:
        """The names that rows of `table` have, each brought under its kind's own."""
        rows = conn.execute(
            sql.SQL("select id, {c} from {t} where {c} is not null").format(
                c=sql.Identifier(column), t=sql.Identifier(table)
            )
        ).fetchall()
        keys = []
        for row_id, key in rows:
            if not str(key).startswith(KINDS[kind].prefix):
                key = f"{KINDS[kind].prefix}{row_id}/example-{row_id}"
                conn.execute(
                    sql.SQL("update {t} set {c} = %s where id = %s").format(
                        c=sql.Identifier(column), t=sql.Identifier(table)
                    ), (key, row_id),
                )  # fmt: skip
            keys.append(str(key))
        return keys

    webp = "image/webp"
    for n, key in enumerate(named("seller_document", "seller_documents", "file_key")):
        put("seller_document", key, "image/jpeg", _picture("JPEG", n))
    for key in named("problem_photo", "problem_photos", "file_key"):
        put("problem_photo", key, webp, _picture("WEBP", 41))
    for key in named("gate_photo", "gate_photos", "file_key"):
        put("gate_photo", key, webp, _picture("WEBP", 42))
    for column in ("file_key", "small_key"):
        for key in named("brought_photo", "brought_photos", column):
            put("brought_photo", key, webp, _picture("WEBP", 46))
    for key in named("picture_source", "product_images", "source_key"):
        put("picture_source", key, "image/png", _picture("PNG", 43))
    for key in named("picture_copy", "product_images", "file_key"):
        put("picture_copy", f"{key}-{THUMB_SIDE}.webp", webp, _picture("WEBP", 44))
        put("picture_copy", f"{key}-{MAIN_SIDE}.webp", webp, _picture("WEBP", 45))
    conn.execute(
        "update stores set logo_key = 'stores/' || id || '/logo-example' where logo_key is null"
    )
    # The logo of a suspended shop lies in the private store (D-145).
    out = {
        str(row[0])
        for row in conn.execute(
            "select logo_key from stores where logo_public_copy_removed_at is not null"
        ).fetchall()
    }
    for n, key in enumerate(named("store_logo", "stores", "logo_key")):
        if key in out:
            put("store_logo_taken_down", kept_logo_file(key), webp, _picture("WEBP", 50 + n))
        else:
            put("store_logo", logo_file(key), webp, _picture("WEBP", 50 + n))
    put("store_logo_taken_down", kept_logo_file("stores/example/logo-old"), webp,
        _picture("WEBP", 60))  # fmt: skip
    for key in named("digital_file", "digital_assets", "storage_key"):
        put("digital_file", key, *DIGITAL["pdf"])
    for ending, (content_type, data) in DIGITAL.items():
        put("digital_file", f"digital/example/{ending}", content_type, data)
    put("privacy_canary", "ops/example.png", "image/png", _picture("PNG", 70))
    return made


def main() -> int:
    config = get_config()
    if config.env not in ("local", "test"):
        raise SystemExit(f"only on a laptop and in CI, not on {config.env}")
    database = BackupConfig().database
    with PgServer.from_environment().connect(database) as conn:
        # Past the application's own triggers; every rule of a table itself holds.
        conn.execute("set session_replication_role = replica")
        filled = fill_tables(conn)
        columns, left = 0, []
        for table in tables(conn):
            count, others = fill_columns(conn, table)
            columns, left = columns + count, left + others
        made = files(conn, get_private_storage(), get_public_storage())
        conn.commit()
    without = [kind for kind, count in made.items() if not count]
    if without:
        raise SystemExit(f"no example of a file: {', '.join(without)}")
    sys.stdout.write(
        f"one of everything: a row in {len(filled)} more tables, files of {len(made)} kinds,\n"
        f"a value in {columns} columns that had none. Still without one, because a rule of\n"
        f"the table asks for more than one column can tell: {len(left)}: {', '.join(left)}\n"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
