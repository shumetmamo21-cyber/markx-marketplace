"""After the crowd: every order that somebody was told of is in the database once, with its sum and
its pieces; nothing else is there; and no shelf is below zero. Reads `seen.json` from standard
input. Exit 1 when something is wrong."""

from __future__ import annotations

import json
import sys
from collections import Counter

from sqlalchemy import text

from markx.core.db import session_scope
from play.crowd.seed import SCARCE_PIECES


def main() -> int:
    told = {one["id"]: one for one in json.load(sys.stdin)["orders"]}
    wrong = []
    with session_scope() as db:
        there = {
            row.id: row
            for row in db.execute(
                text(
                    "select o.id::text as id, o.idempotency_key as key, o.grand_total_santim as total,"
                    " count(*) as lines, min(i.offer_id::text) as offer, sum(i.quantity) as pieces,"
                    " min(i.unit_price_santim) as price from orders o join seller_orders s on"
                    " s.order_id = o.id join order_items i on i.seller_order_id = s.id group by o.id"
                )
            )
        }
        for id_ in told.keys() - there.keys():
            wrong.append(f"an order that somebody was told of is not there: {told[id_]['code']}")
        for id_ in there.keys() - told.keys():
            wrong.append(f"an order is there that nobody was told of: {id_}")
        keys = Counter(row.key for row in there.values())
        wrong += [f"one press made {n} orders" for n in keys.values() if n > 1]
        ordered: Counter[str] = Counter()
        for id_ in told.keys() & there.keys():
            mine, row = told[id_], there[id_]
            sum_ = mine["price"] * mine["pieces"] + 15_000
            if (row.offer, row.pieces, row.total, mine["total"]) != (mine["offer"], mine["pieces"], sum_, sum_):  # fmt: skip
                wrong.append(f"order {mine['code']} is not what was ordered")
        for row in there.values():
            ordered[row.offer] += row.pieces
        for row in db.execute(
            text(
                "select offer_id::text as offer, on_hand, reserved from inventory order by offer_id"
            )
        ):
            if not 0 <= row.reserved <= row.on_hand:
                wrong.append(f"a shelf holds {row.on_hand}, of which {row.reserved} are held")
            if row.on_hand == SCARCE_PIECES and ordered[row.offer] > SCARCE_PIECES:
                wrong.append(f"{ordered[row.offer]} pieces of {SCARCE_PIECES} were ordered")
        gone = db.execute(
            text("select count(*) from inventory where on_hand = :n and reserved = :n"),
            {"n": SCARCE_PIECES},
        ).scalar_one()
    sys.stdout.write(f"{len(there)} orders, of which {gone} times the last piece was ordered\n")
    for one in wrong[:20]:
        sys.stdout.write(f"WRONG  {one}\n")
    return 1 if wrong else 0


if __name__ == "__main__":
    sys.exit(main())
