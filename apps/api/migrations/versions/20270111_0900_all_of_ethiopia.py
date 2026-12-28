"""All of Ethiopia (D-180).

* `regions`, `towns`: the places of Ethiopia, from the file beside this folder, which says where the
  names come from. In each region one "other place", for a town that is not on the list; its name is
  typed (`addresses.place_name`, `sellers.place_name`).
* `delivery_zones.town_id`: every zone lies in a town; those that exist are Addis Ababa's. Each other
  town has one zone and one area with its own names, so that an address and an order point to a
  place as they always did.
* `sellers.town_id`: where a shop stands; those that exist stand in Addis Ababa. `sellers.seen_how`:
  whether MarkX visited it or saw it in a video call.
* `shop_deliveries`, `shop_delivery_prices`: where a shop sends, who carries it, the price and the
  days, and other prices for single regions and towns, or no way there. `other_towns`: to all of them,
  only to `some` that it names, or to none. A shop without a row says nothing, and keeps what held
  before.
* `offers.own_town_only`: one product that does not leave its town.
* `shipments`: a bus or another transport as a way (`transport`), and for goods that travel to
  another town who carries them, the number to call and the day on which they should arrive.
  `tracking_events` keeps these for each time a parcel went out.
* `rider_links`: a rider who is on the way for days has a link that lasts as long.

Nothing that exists is changed but for the new columns, which are filled with what is so today.

Revision ID: 0069
Revises: 0068
Create Date: 2027-01-11 09:00:00
"""

from __future__ import annotations

import uuid
from pathlib import Path

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import UUID

revision = "0069"
down_revision = "0068"
branch_labels = None
depends_on = None

PLACES = Path(__file__).parents[1] / "places_of_2026_12_28.tsv"
# The ids follow from the codes, so that Addis Ababa's can stand as the default of a column.
NAMESPACE = uuid.UUID("5a3f0e52-7c1d-4b7e-9c55-6d61726b7800")
MODES = ("seller_rider", "partner_courier", "shop_collection", "digital", "transport")
CARRIERS = "('seller_rider', 'transport')"
PHONE = r"^\+?[0-9][0-9 ]{2,19}$"
OTHER = ("Another place in {}", "ሌላ ቦታ በ{}")


def place_id(kind: str, code: str) -> uuid.UUID:
    return uuid.uuid5(NAMESPACE, f"{kind}:{code}")


ADDIS = place_id("town", "addis_ababa")


def read_places() -> tuple[list[dict[str, object]], list[dict[str, object]]]:
    """The regions and the towns of the file, as rows for their tables."""
    regions: list[dict[str, object]] = []
    towns: list[dict[str, object]] = []
    for line in PLACES.read_text(encoding="utf-8").splitlines():
        kind, *rest = line.split("\t")
        if kind == "region":
            code, name_en, name_am = rest
            regions.append(
                {"id": place_id("region", code), "code": code, "name_en": name_en,
                 "name_am": name_am, "position": len(regions)}
            )  # fmt: skip
            towns.append(
                {"id": place_id("town", f"other_{code}"), "region_id": place_id("region", code),
                 "code": f"other_{code}", "name_en": OTHER[0].format(name_en),
                 "name_am": OTHER[1].format(name_am), "other_names": "", "is_other": True,
                 "markx_prices": False}
            )  # fmt: skip
        elif kind == "town":
            region, code, name_en, name_am, others, _lists = rest
            towns.append(
                {"id": place_id("town", code), "region_id": place_id("region", region),
                 "code": code, "name_en": name_en, "name_am": name_am, "other_names": others,
                 "is_other": False, "markx_prices": code == "addis_ababa"}
            )  # fmt: skip
    return regions, towns


def fill_places(connection: sa.Connection) -> None:
    """The regions and the towns, in tables that are empty."""
    regions, towns = read_places()
    connection.execute(
        sa.text(
            "insert into regions (id, code, name_en, name_am, position)"
            " values (:id, :code, :name_en, :name_am, :position)"
        ),
        regions,
    )
    connection.execute(
        sa.text(
            "insert into towns (id, region_id, code, name_en, name_am, other_names, is_other,"
            " markx_prices) values (:id, :region_id, :code, :name_en, :name_am, :other_names,"
            " :is_other, :markx_prices)"
        ),
        towns,
    )


def fill_zones(connection: sa.Connection) -> None:
    """For every town but Addis Ababa one zone and one area with its names."""
    connection.execute(
        sa.text(
            "insert into delivery_zones (id, code, name_am, name_en, city, position, town_id)"
            " select gen_random_uuid(),"
            " case when exists (select 1 from delivery_zones z where z.code = t.code)"
            " then t.code || '_town' else t.code end,"
            " t.name_am, t.name_en, t.name_en, 0, t.id from towns t where not t.markx_prices"
        )
    )
    connection.execute(
        sa.text(
            "insert into delivery_areas (id, zone_id, name_am, name_en, position)"
            " select gen_random_uuid(), z.id, z.name_am, z.name_en, 0 from delivery_zones z"
            " join towns t on t.id = z.town_id where not t.markx_prices"
        )
    )


def _named(table: str) -> tuple[sa.Column[str], ...]:
    return (
        sa.Column("code", sa.Text(), nullable=False),
        sa.Column("name_am", sa.Text(), nullable=False),
        sa.Column("name_en", sa.Text(), nullable=False),
        sa.CheckConstraint("code ~ '^[a-z][a-z0-9_]*$'", name=op.f(f"ck_{table}_code_format")),
        sa.CheckConstraint(
            "length(btrim(name_am)) > 0 and length(btrim(name_en)) > 0",
            name=op.f(f"ck_{table}_named_in_both_languages"),
        ),
        sa.UniqueConstraint("code", name=op.f(f"uq_{table}_code")),
        sa.PrimaryKeyConstraint("id", name=op.f(f"pk_{table}")),
    )


def _made() -> sa.Column[object]:
    return sa.Column(
        "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
    )


def upgrade() -> None:
    key = UUID(as_uuid=True)
    op.create_table(
        "regions",
        sa.Column("id", key, nullable=False),
        sa.Column("position", sa.Integer(), nullable=False, server_default="0"),
        _made(),
        *_named("regions"),
    )
    op.create_table(
        "towns",
        sa.Column("id", key, nullable=False),
        sa.Column("region_id", key, nullable=False),
        sa.Column("other_names", sa.Text(), nullable=False, server_default=""),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("is_other", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("markx_prices", sa.Boolean(), nullable=False, server_default=sa.false()),
        _made(),
        *_named("towns"),
        sa.ForeignKeyConstraint(
            ["region_id"], ["regions.id"], name=op.f("fk_towns_region_id_regions"),
            ondelete="RESTRICT",
        ),
    )  # fmt: skip
    op.create_index("ix_towns_region_id", "towns", ["region_id"])
    op.create_index(
        "uq_towns_one_other_of_a_region", "towns", ["region_id"], unique=True,
        postgresql_where=sa.text("is_other"),
    )  # fmt: skip
    connection = op.get_bind()
    fill_places(connection)

    addis = sa.text(f"'{ADDIS}'::uuid")
    for table in ("delivery_zones", "sellers"):
        op.add_column(table, sa.Column("town_id", key, nullable=False, server_default=addis))
        op.create_foreign_key(
            op.f(f"fk_{table}_town_id_towns"), table, "towns", ["town_id"], ["id"],
            ondelete="RESTRICT",
        )  # fmt: skip
        op.create_index(f"ix_{table}_town_id", table, ["town_id"])
    fill_zones(connection)

    for table in ("addresses", "sellers"):
        op.add_column(table, sa.Column("place_name", sa.Text(), nullable=True))
        op.create_check_constraint(
            op.f(f"ck_{table}_place_name_length"), table,
            "place_name is null or length(btrim(place_name)) between 1 and 80",
        )  # fmt: skip

    op.add_column("sellers", sa.Column("seen_how", sa.Text(), nullable=True))
    op.execute("update sellers set seen_how = 'visit' where shop_visited_at is not null")
    op.create_check_constraint(
        op.f("ck_sellers_seen_how_allowed"), "sellers", "seen_how in ('visit', 'video_call')"
    )

    op.add_column(
        "offers",
        sa.Column("own_town_only", sa.Boolean(), nullable=False, server_default=sa.false()),
    )

    op.create_table(
        "shop_deliveries",
        sa.Column("seller_id", key, nullable=False),
        sa.Column("own_town", sa.Text(), nullable=False),
        sa.Column("own_carrier", sa.Text(), nullable=True),
        sa.Column("own_fee_santim", sa.BigInteger(), nullable=True),
        sa.Column("own_days", sa.SmallInteger(), nullable=True),
        sa.Column("other_towns", sa.Text(), nullable=False, server_default="none"),
        sa.Column("other_carrier", sa.Text(), nullable=True),
        sa.Column("other_fee_santim", sa.BigInteger(), nullable=True),
        sa.Column("other_days", sa.SmallInteger(), nullable=True),
        sa.Column("said_by_user_id", key, nullable=True),
        sa.Column(
            "said_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.PrimaryKeyConstraint("seller_id", name=op.f("pk_shop_deliveries")),
        sa.ForeignKeyConstraint(
            ["seller_id"], ["sellers.id"], name=op.f("fk_shop_deliveries_seller_id_sellers"),
            ondelete="RESTRICT",
        ),
        sa.CheckConstraint(
            "own_town in ('markx', 'shop', 'none')", name=op.f("ck_shop_deliveries_own_town_allowed")
        ),
        sa.CheckConstraint(
            f"(own_town = 'shop') = ((own_carrier in {CARRIERS} and own_fee_santim >= 0"
            " and own_days between 1 and 30) is true)",
            name=op.f("ck_shop_deliveries_own_town_whole"),
        ),
        sa.CheckConstraint(
            "other_towns in ('all', 'some', 'none')",
            name=op.f("ck_shop_deliveries_other_towns_allowed"),
        ),
        sa.CheckConstraint(
            f"(other_towns <> 'none') = ((other_carrier in {CARRIERS}) is true)",
            name=op.f("ck_shop_deliveries_other_towns_carrier"),
        ),
        sa.CheckConstraint(
            "(other_towns = 'all') ="
            " ((other_fee_santim >= 0 and other_days between 1 and 30) is true)",
            name=op.f("ck_shop_deliveries_other_towns_whole"),
        ),
    )  # fmt: skip
    op.create_table(
        "shop_delivery_prices",
        sa.Column("id", key, nullable=False),
        sa.Column("seller_id", key, nullable=False),
        sa.Column("region_id", key, nullable=True),
        sa.Column("town_id", key, nullable=True),
        sa.Column("sends", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("fee_santim", sa.BigInteger(), nullable=True),
        sa.Column("days", sa.SmallInteger(), nullable=True),
        _made(),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_shop_delivery_prices")),
        *(
            sa.ForeignKeyConstraint(
                [column], [target], name=op.f(f"fk_shop_delivery_prices_{column}_{table}"),
                ondelete="RESTRICT",
            )
            for column, table, target in (
                ("seller_id", "shop_deliveries", "shop_deliveries.seller_id"),
                ("region_id", "regions", "regions.id"),
                ("town_id", "towns", "towns.id"),
            )
        ),
        sa.CheckConstraint(
            "(region_id is null) <> (town_id is null)",
            name=op.f("ck_shop_delivery_prices_a_region_or_a_town"),
        ),
        sa.CheckConstraint(
            "sends = ((fee_santim >= 0 and days between 1 and 30) is true)",
            name=op.f("ck_shop_delivery_prices_a_price_where_it_sends"),
        ),
    )  # fmt: skip
    for column in ("region_id", "town_id"):
        op.create_index(
            f"uq_shop_delivery_prices_seller_{column}", "shop_delivery_prices",
            ["seller_id", column], unique=True, postgresql_where=sa.text(f"{column} is not null"),
        )  # fmt: skip

    name = op.f("ck_shipments_mode_allowed")
    op.drop_constraint(name, "shipments", type_="check")
    op.create_check_constraint(name, "shipments", f"mode in {MODES!r}")
    op.add_column(
        "shipments",
        sa.Column("to_other_town", sa.Boolean(), nullable=False, server_default=sa.false()),
    )
    for table in ("shipments", "tracking_events"):
        if table == "tracking_events":
            op.add_column(table, sa.Column("courier_name", sa.Text(), nullable=True))
        op.add_column(table, sa.Column("courier_phone", sa.Text(), nullable=True))
        op.add_column(table, sa.Column("arrives_on", sa.Date(), nullable=True))
        op.create_check_constraint(
            op.f(f"ck_{table}_courier_phone_format"), table,
            f"courier_phone is null or courier_phone ~ '{PHONE}'",
        )  # fmt: skip

    # A link lasts for 72 hours, or for as long as a longer way was promised, and a day.
    op.drop_constraint(op.f("ck_rider_links_at_most_72_hours"), "rider_links", type_="check")
    op.create_check_constraint(
        op.f("ck_rider_links_at_most_31_days"), "rider_links",
        "expires_at <= created_at + interval '744 hours'",
    )  # fmt: skip

    # Of new tables and columns the readonly role reads what is about no person.
    op.execute("revoke all on shop_deliveries from markx_readonly")
    op.execute(
        "grant select (seller_id, own_town, own_carrier, own_fee_santim, own_days, other_towns,"
        " other_carrier, other_fee_santim, other_days, said_at)"
        " on shop_deliveries to markx_readonly"
    )
    op.execute("grant select (town_id, seen_how) on sellers to markx_readonly")
    op.execute("grant select (to_other_town, arrives_on) on shipments to markx_readonly")
    op.execute("grant select (arrives_on) on tracking_events to markx_readonly")
    # With whom it goes may be the name of a driver now.
    op.execute("revoke select (courier_name) on shipments from markx_readonly")


def downgrade() -> None:
    # Migrations are forward-only (blueprint F.3). A mistake is corrected by a
    # new migration, never by rolling the schema back.
    raise NotImplementedError("migrations are forward-only")
