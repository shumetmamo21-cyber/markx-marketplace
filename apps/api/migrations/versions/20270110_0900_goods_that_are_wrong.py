"""The goods came, and they are wrong (D-176).

* `dispute_cases`: where a problem stands (`stage`), what its reporter would like, the shop's answer
  and what came of it. Every case that exists waits for staff, or is done, as before.
* `dispute_items`: which goods of the order are wrong; of a case that is still open, all of them.
* `dispute_replaced_items`: the key or the file that gave way to another one, each of them.
* A guest reports too: nobody's account stands beside their case, words and photos.
* `seller_orders.given_back_santim`: the money that the shop gave back.
* `inventory_reservations.replacement`: the piece that is held for "another piece", beside the one
  that was ordered. `returned`: goods that came back and are good to sell again.

Revision ID: 0068
Revises: 0067
Create Date: 2027-01-10 09:00:00
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0068"
down_revision = "0067"
branch_labels = None
depends_on = None

TYPES = ("not_received", "wrong_item", "not_as_described", "damaged", "suspected_fake", "other")
MORE_TYPES = (*TYPES, "does_not_fit", "file_does_not_open", "key_does_not_work")
DECISIONS = ("no_action", "seller_refunded", "part_back", "another_piece")
REASONS = ("initial", "seller_adjust", "staff_adjust", "reserve", "release", "commit", "returned")
STAGES = ("shop", "buyer", "doing", "check", "staff", "done")
WISHES = ("another_piece", "part_back", "all_back", "unknown")
WAYS = ("another_piece", "part_back", "all_back", "none")
WHYS = ("kind", "no_answer", "disagrees", "buyer_no", "buyer_silent", "not_done", "buyer_says_not")


def _allowed(column: str, values: tuple[str, ...]) -> str:
    return f"{column} in ({', '.join(repr(one) for one in values)})"


def _wider(table: str, column: str, values: tuple[str, ...]) -> None:
    name = op.f(f"ck_{table}_{column}_allowed")
    op.drop_constraint(name, table, type_="check")
    op.create_check_constraint(name, table, _allowed(column, values))


def upgrade() -> None:
    _wider("dispute_cases", "problem_type", MORE_TYPES)
    _wider("dispute_cases", "decision", DECISIONS)
    _wider("inventory_movements", "reason", REASONS)

    when = sa.DateTime(timezone=True)
    for column in (
        sa.Column("stage", sa.Text(), nullable=False, server_default="staff"),
        sa.Column("wish", sa.Text(), nullable=False, server_default="unknown"),
        sa.Column("answer_due_at", when, nullable=True),
        sa.Column("reminded_at", when, nullable=True),
        sa.Column("offer_number", sa.SmallInteger(), nullable=False, server_default="0"),
        sa.Column("way", sa.Text(), nullable=True),
        sa.Column("amount_santim", sa.BigInteger(), nullable=True),
        sa.Column("goods_back", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("way_reason", sa.Text(), nullable=True),
        sa.Column("offered_at", when, nullable=True),
        sa.Column("asked_again_at", when, nullable=True),
        sa.Column("settled_by", sa.Text(), nullable=True),
        sa.Column("settled_at", when, nullable=True),
        sa.Column("do_by", when, nullable=True),
        sa.Column("said_done_at", when, nullable=True),
        sa.Column("done_by", sa.Text(), nullable=True),
        sa.Column("staff_why", sa.Text(), nullable=True),
        sa.Column("staff_since", when, nullable=True),
        sa.Column("goods_good_at", when, nullable=True),
        # What the shop had answered, once staff decided something else.
        sa.Column("shop_way", sa.Text(), nullable=True),
        sa.Column("shop_amount_santim", sa.BigInteger(), nullable=True),
        sa.Column("shop_goods_back", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("shop_reason", sa.Text(), nullable=True),
    ):
        op.add_column("dispute_cases", column)
    op.execute(
        "update dispute_cases set stage = case when status = 'resolved' then 'done' else 'staff' end, "
        "staff_since = created_at, staff_why = 'kind'"
    )
    # A case begins with the shop; only the ones that exist waited for staff.
    op.alter_column("dispute_cases", "stage", server_default="shop")
    for name, rule in (
        ("stage_allowed", _allowed("stage", STAGES)),
        ("wish_allowed", _allowed("wish", WISHES)),
        ("way_allowed", _allowed("way", WAYS)),
        ("shop_way_allowed", _allowed("shop_way", WAYS)),
        ("staff_why_allowed", _allowed("staff_why", WHYS)),
        ("settled_by_allowed", _allowed("settled_by", ("both", "staff"))),
        ("done_by_allowed", _allowed("done_by", ("buyer", "time", "staff"))),
        ("done_is_resolved", "(stage = 'done') = (status = 'resolved')"),
        ("part_has_an_amount", "(way is not distinct from 'part_back') = (amount_santim is not null)"),
        ("amount_positive", "amount_santim > 0"),
        ("goods_back_with_the_money", "not goods_back or way = 'all_back'"),
        ("settled_together", "(settled_by is null) = (settled_at is null)"),
        ("settled_on_a_way", "settled_by is null or way <> 'none'"),
        ("doing_was_settled", "stage not in ('doing', 'check') or settled_by is not null"),
        ("staff_know_why", "stage <> 'staff' or (staff_why is not null and staff_since is not null)"),
    ):
        op.create_check_constraint(op.f(f"ck_dispute_cases_{name}"), "dispute_cases", rule)
    op.create_index("ix_dispute_cases_stage", "dispute_cases", ["stage", "answer_due_at"])
    # A guest has no account (C-07): who they are is the order's own link.
    op.alter_column("dispute_cases", "opened_by_user_id", nullable=True)
    for table, by in (("dispute_messages", "author_user_id"), ("problem_photos", "uploaded_by_user_id")):  # fmt: skip
        op.alter_column(table, by, nullable=True)
        op.create_check_constraint(
            op.f(f"ck_{table}_only_a_guest_has_no_account"), table,
            f"{by} is not null or author_type = 'buyer'",
        )  # fmt: skip
        op.create_index(
            f"uq_{table}_case_guest_key", table, ["case_id", "idempotency_key"], unique=True,
            postgresql_where=sa.text(f"idempotency_key is not null and {by} is null"),
        )  # fmt: skip

    op.create_table(
        "dispute_items",
        sa.Column("case_id", sa.UUID(), nullable=False),
        sa.Column("order_item_id", sa.UUID(), nullable=False),
        sa.Column("quantity", sa.Integer(), nullable=False),
        sa.CheckConstraint("quantity > 0", name=op.f("ck_dispute_items_quantity_positive")),
        sa.ForeignKeyConstraint(
            ["case_id"], ["dispute_cases.id"],
            name=op.f("fk_dispute_items_case_id_dispute_cases"), ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["order_item_id"], ["order_items.id"],
            name=op.f("fk_dispute_items_order_item_id_order_items"), ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("case_id", "order_item_id", name=op.f("pk_dispute_items")),
    )  # fmt: skip
    op.execute("revoke delete, truncate on dispute_items from markx_app")
    # Who reported until now could not say which goods are wrong: all of them, as for whoever names none.
    op.execute(
        "insert into dispute_items (case_id, order_item_id, quantity) "
        "select c.id, i.id, i.quantity from dispute_cases c "
        "join order_items i on i.seller_order_id = c.seller_order_id where c.status <> 'resolved'"
    )
    op.create_table(
        "dispute_replaced_items",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("case_id", sa.UUID(), nullable=False),
        sa.Column("order_item_id", sa.UUID(), nullable=False),
        sa.Column("key_encrypted", sa.LargeBinary(), nullable=True),
        sa.Column("asset_id", sa.UUID(), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
        ),
        sa.CheckConstraint(
            "num_nonnulls(key_encrypted, asset_id) = 1",
            name=op.f("ck_dispute_replaced_items_a_key_or_a_file"),
        ),
        sa.ForeignKeyConstraint(
            ["case_id"], ["dispute_cases.id"],
            name=op.f("fk_dispute_replaced_items_case_id_dispute_cases"), ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["order_item_id"], ["order_items.id"],
            name=op.f("fk_dispute_replaced_items_order_item_id_order_items"), ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["asset_id"], ["digital_assets.id"],
            name=op.f("fk_dispute_replaced_items_asset_id_digital_assets"), ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_dispute_replaced_items")),
    )  # fmt: skip
    op.create_index(
        "ix_dispute_replaced_items_line", "dispute_replaced_items", ["case_id", "order_item_id"]
    )
    op.execute("revoke update, delete, truncate on dispute_replaced_items from markx_app")

    op.add_column(
        "seller_orders",
        sa.Column("given_back_santim", sa.BigInteger(), nullable=False, server_default="0"),
    )
    op.create_check_constraint(
        op.f("ck_seller_orders_given_back_fits"), "seller_orders",
        "given_back_santim >= 0 and given_back_santim <= total_santim and (given_back_santim = 0 "
        "or status = 'refunded' or (status = 'completed' and given_back_santim < items_total_santim))",
    )  # fmt: skip
    # Of the orders that were refunded until now, all of it was given back.
    op.execute("update seller_orders set given_back_santim = total_santim where status = 'refunded'")

    op.add_column(
        "inventory_reservations",
        sa.Column("replacement", sa.Boolean(), nullable=False, server_default=sa.false()),
    )
    op.drop_constraint(
        op.f("uq_inventory_reservations_order_item_id"), "inventory_reservations", type_="unique"
    )
    op.create_index(
        "uq_inventory_reservations_ordered", "inventory_reservations", ["order_item_id"],
        unique=True, postgresql_where=sa.text("not replacement"),
    )  # fmt: skip
    op.create_index(
        "uq_inventory_reservations_replacement", "inventory_reservations", ["order_item_id"],
        unique=True, postgresql_where=sa.text("replacement and status <> 'released'"),
    )  # fmt: skip

    # The role for figures reads how a problem ended, and nobody's words.
    op.execute(
        "grant select (stage, wish, answer_due_at, reminded_at, offer_number, way, amount_santim, "
        "goods_back, offered_at, asked_again_at, settled_by, settled_at, do_by, said_done_at, "
        "done_by, staff_why, staff_since, goods_good_at, shop_way, shop_amount_santim, "
        "shop_goods_back) "
        "on dispute_cases to markx_readonly"
    )
    op.execute("grant select (given_back_santim) on seller_orders to markx_readonly")
    op.execute("revoke all on dispute_items from markx_readonly")
    op.execute("grant select (case_id, order_item_id, quantity) on dispute_items to markx_readonly")
    op.execute("revoke all on dispute_replaced_items from markx_readonly")
    op.execute(
        "grant select (id, case_id, order_item_id, asset_id, created_at) on dispute_replaced_items "
        "to markx_readonly"
    )


def downgrade() -> None:
    # Migrations are forward-only (blueprint F.3). A mistake is corrected by a
    # new migration, never by rolling the schema back.
    raise NotImplementedError("migrations are forward-only")
