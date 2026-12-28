"""D-180: the shop that sells today keeps its products, its areas and its prices, and what was
ordered before stays as it was.

A database of its own stands where the last one stood before D-180, with a shop in Addis Ababa, the
areas and prices of MarkX, a buyer's address and an order on its way, and is brought up to date by
the migration itself."""

from __future__ import annotations

import subprocess
from typing import Any

from alembic import command
from alembic.config import Config
from sqlalchemy import Engine, text
from sqlalchemy.orm import Session

from markx.delivery import ways
from markx.offers.models import Offer
from tests.conftest import API_DIR, _psql_env
from tests.db.test_d175_bills_that_exist import NAME, before

__all__ = ["before"]

# What stands around a product or an order is of no matter here, so its keys are not looked at
# (`replica`). One of MarkX's areas has the code that a town gets as well.
OLD = """
set session_replication_role = replica;
insert into delivery_zones (id, code, name_am, name_en, city) values
  ('00000000-0000-0000-0000-0000000000a1', 'bole', 'ቦሌ', 'Bole', 'Addis Ababa'),
  ('00000000-0000-0000-0000-0000000000a2', 'adama', 'አዳማ ሰፈር', 'Adama quarter', 'Addis Ababa');
insert into delivery_areas (id, zone_id, name_am, name_en) values
  ('00000000-0000-0000-0000-0000000000b1', '00000000-0000-0000-0000-0000000000a1', 'አትላስ', 'Atlas');
insert into delivery_rates (id, zone_id, method, fee_santim, promised_hours) values
  (gen_random_uuid(), '00000000-0000-0000-0000-0000000000a1', 'seller_rider', 15000, 24),
  (gen_random_uuid(), '00000000-0000-0000-0000-0000000000a1', 'partner_courier', 20000, 48);
insert into sellers (id, kind, legal_name, trade_name, contact_phone, shop_address, tin, status, review_state,
  verification_level, shop_visited_at) values
  ('00000000-0000-0000-0000-0000000000c1', 'business', 'Old PLC', 'Old', '+251911000000',
   'Merkato', '0011223344', 'active', 'approved', 2, now() - interval '9 days'),
  ('00000000-0000-0000-0000-0000000000c2', 'business', 'New PLC', 'New', '+251911000001',
   'Bole', '0011223345', 'applied', 'pending', 0, null);
insert into offers (id, variant_id, seller_id, condition, price_santim, warranty_months,
  delivers_by_seller_rider, delivers_by_partner_courier, offers_shop_collection, status) values
  ('00000000-0000-0000-0000-0000000000d1', gen_random_uuid(),
   '00000000-0000-0000-0000-0000000000c1', 'new', 1850000, 12, true, false, false, 'active');
insert into addresses (id, user_id, recipient_name, phone, delivery_area_id, landmark) values
  (gen_random_uuid(), gen_random_uuid(), 'Sara', '+251911555001',
   '00000000-0000-0000-0000-0000000000b1', 'Behind the mall');
insert into shipments (id, seller_order_id, mode, fee_santim, promised_hours, status, rider_name) values
  (gen_random_uuid(), gen_random_uuid(), 'seller_rider', 15000, 24, 'out_for_delivery', 'Kebede');
"""
TABLES = (
    "delivery_zones", "delivery_areas", "delivery_rates", "sellers", "offers", "addresses",
    "shipments",
)  # fmt: skip


def _rows(engine: Engine) -> dict[str, list[dict[str, Any]]]:
    with engine.connect() as connection:
        return {
            table: [
                dict(row._mapping)
                for row in connection.execute(text(f"select * from {table} order by id"))
            ]
            for table in TABLES
        }


def test_the_shop_the_areas_the_prices_and_the_orders_of_today_stay(before: Engine) -> None:
    config = Config(str(API_DIR / "alembic.ini"))
    config.set_main_option("script_location", str(API_DIR / "migrations"))
    config.attributes["database_url"] = before.url.render_as_string(hide_password=False)
    command.upgrade(config, "0068")
    subprocess.run(
        ["psql", "-v", "ON_ERROR_STOP=1", "-q", "-d", NAME, "-c", OLD],
        check=True, env=_psql_env(), capture_output=True,
    )  # fmt: skip
    old = _rows(before)
    command.upgrade(config, "head")
    new = _rows(before)
    for table, rows in old.items():
        by_id = {row["id"]: row for row in new[table]}
        for row in rows:
            # Nothing is gone, and no word or price of it is another one.
            assert {name: by_id[row["id"]][name] for name in row} == row, table
    with before.connect() as connection:

        def one(sql: str) -> Any:
            return connection.execute(text(sql)).all()

        # The areas and the shops of today are Addis Ababa's.
        for table in ("delivery_zones", "sellers"):
            ids = "', '".join(str(row["id"]) for row in old[table])
            assert one(
                f"select distinct t.code from {table} o join towns t on t.id = o.town_id"
                f" where o.id in ('{ids}')"
            ) == [("addis_ababa",)]
        assert one("select seen_how from sellers order by id") == [("visit",), (None,)]
        assert one("select mode, to_other_town, courier_name, arrives_on from shipments") == [
            ("seller_rider", False, None, None)
        ]
        # Every other town got one zone with one area, and none of them a price of MarkX's.
        assert one("select count(*) from towns where not is_other") == [(349,)]
        assert one(
            "select count(*) from towns t where not markx_prices and (select count(*) from"
            " delivery_zones z join delivery_areas a on a.zone_id = z.id where z.town_id = t.id) <> 1"
        ) == [(0,)]
        assert one(
            "select z.code from delivery_zones z join towns t on t.id = z.town_id"
            " where t.code = 'adama'"
        ) == [("adama_town",)]
        assert len(new["delivery_rates"]) == 2
    with Session(before) as db:
        shop = new["sellers"][0]["id"]
        offer = db.get_one(Offer, new["offers"][0]["id"])
        # The shop says nothing: what held for it holds.
        there = ways.of_shops(db, ways.place_of(db, "bole"), [shop])[shop]
        assert [
            (way.method.value, way.fee_santim, way.hours) for way in there if way.carries(offer)
        ] == [("seller_rider", 15_000, 24)]
        assert ways.of_shops(db, ways.place_of(db, "hawassa"), [shop]) == {}
        sends = ways.sends(db, [shop])[shop]
        assert (sends.own_town, sends.other_towns) == ("markx", "none")
        assert sends.collected(offer) is False
