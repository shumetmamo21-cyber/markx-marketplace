"""Public pictures that a database from some minutes ago still counts on (D-201).

When the machine is lost, the database comes back as it was up to two minutes before. A logo that a shop
changed in those minutes, or a photo that staff took down, has its public file taken out already
(`copies.py`), and the row that says so is lost: no backup would be complete any more, and the launch
stops there. Each such file is made again from its private copy, which is never removed. What was
taken down in those minutes is then to be seen again until staff take it down once more; the runbook
says so.

The database may still be that of an older release, so it is asked as a backup asks it
(`backup/references.py`), and not through the models. `deploy.sh` runs this before its first backup,
and only when `rescue.sh` started it.
"""

from __future__ import annotations

import sys
from concurrent.futures import ThreadPoolExecutor
from typing import Any

import psycopg
from sqlalchemy.engine import make_url

from markx.backup.references import file_references
from markx.core.config import get_config
from markx.core.storage import StoredFileMissing, get_private_storage, get_public_storage
from markx.images.service import MAIN_SIDE, THUMB_SIDE, draw_from
from markx.sellers.logos import KEPT_LOGOS

AT_THE_SAME_TIME = 16


def make_again(conn: psycopg.Connection[Any]) -> tuple[int, list[str]]:
    """How many files were made again, and which could not be."""
    public, private = get_public_storage(), get_private_storage()
    wanted = [one for one in file_references(conn) if one.store == "public"]
    with ThreadPoolExecutor(AT_THE_SAME_TIME) as pool:
        there = list(pool.map(lambda one: public.exists(one.key), wanted))
    sources = dict(
        conn.execute(
            "select file_key, source_key from product_images where source_key is not null"
        ).fetchall()
    )
    made, not_made = 0, []
    drawn: dict[
        str, tuple[bytes, bytes]
    ] = {}  # of the picture at hand: its two sizes come together
    for one, is_there in zip(wanted, there, strict=True):
        if is_there:
            continue
        try:
            if one.kind == "store_logo":
                data = private.get(f"{KEPT_LOGOS}/{one.key}")
            else:
                side = THUMB_SIDE if one.kind == "picture_thumb" else MAIN_SIDE
                source = sources[one.key.removesuffix(f"-{side}.webp")]
                if source not in drawn:
                    thumb, main = draw_from(source)
                    drawn = {source: (thumb.data, main.data)}
                data = drawn[source][side == MAIN_SIDE]
        except (StoredFileMissing, KeyError):
            not_made.append(one.key)
            continue
        public.put(one.key, data, "image/webp")
        made += 1
    return made, not_made


def main() -> int:
    address = make_url(get_config().database_url).set(drivername="postgresql")
    with psycopg.connect(address.render_as_string(hide_password=False)) as conn:
        made, not_made = make_again(conn)
    sys.stdout.write(
        f"public pictures made again: {made}; without a private copy: {len(not_made)}\n"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
