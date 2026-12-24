"""D-140: who asks for a product gets an answer.

* `product_requests` gets the words as they are compared (`wish`), a keyed hash of who
  asked, staff's answer, a call, and when the phone number was taken off.
* `product_wishes`: what shops may read of it, in the words staff chose.

Only additions. The requests that exist keep an empty `wish`; the application fills it when
somebody first opens the list, by the one rule it has. Those that somebody had marked
`added` or `dismissed` by hand (no page of MarkX could) count as answered on the day of
this change.

Revision ID: 0045
Revises: 0044
Create Date: 2026-12-24 21:00:00+00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0045"
down_revision: str | None = "0044"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

T = "product_requests"


def upgrade() -> None:
    op.add_column(T, sa.Column("wish", sa.Text(), server_default="", nullable=False))
    op.add_column(T, sa.Column("asker_hash", sa.LargeBinary(), nullable=True))
    op.add_column(T, sa.Column("answer", sa.Text(), nullable=True))
    op.add_column(T, sa.Column("answer_note", sa.Text(), nullable=True))
    op.add_column(
        T, sa.Column("answer_product_id", postgresql.UUID(as_uuid=True), nullable=True)
    )
    op.add_column(T, sa.Column("answered_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column(
        T, sa.Column("answered_by_user_id", postgresql.UUID(as_uuid=True), nullable=True)
    )
    op.add_column(T, sa.Column("called_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column(
        T, sa.Column("called_by_user_id", postgresql.UUID(as_uuid=True), nullable=True)
    )
    op.add_column(T, sa.Column("number_removed_at", sa.DateTime(timezone=True), nullable=True))
    op.execute(
        "update product_requests set "
        "answer = case status when 'added' then 'added' when 'dismissed' then 'not_yet' end, "
        "answered_at = now() where status <> 'open'"
    )
    for name, rule in (
        ("answer_allowed", "answer in ('added', 'not_yet', 'called')"),
        ("answer_and_when", "(answer is null) = (answered_at is null)"),
        ("answered_is_not_open", "(answer is null) = (status = 'open')"),
        ("called_by_and_when", "(called_at is null) = (called_by_user_id is null)"),
    ):
        op.create_check_constraint(op.f(f"ck_product_requests_{name}"), T, rule)
    for column, table in (
        ("answer_product_id", "products"),
        ("answered_by_user_id", "users"),
        ("called_by_user_id", "users"),
    ):
        op.create_foreign_key(
            op.f(f"fk_product_requests_{column}_{table}"), T, table, [column], ["id"],
            ondelete="RESTRICT",
        )  # fmt: skip
    op.create_index("ix_product_requests_wish", T, ["wish"])
    op.create_index("ix_product_requests_answered_at", T, ["answered_at"])
    # The reading role sees this table column by column (0040): what staff wrote to
    # somebody stays hidden, and from now on what somebody typed: `wish` has no number.
    op.execute("revoke select (query) on product_requests from markx_readonly")
    op.execute(
        "grant select (wish, answer, answer_product_id, answered_at, answered_by_user_id,"
        " called_at, called_by_user_id, number_removed_at) on product_requests to markx_readonly"
    )
    op.create_table(
        "product_wishes",
        sa.Column("wish", sa.Text(), nullable=False),
        sa.Column("words", sa.Text(), nullable=False),
        sa.Column("released_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("released_by_user_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("withdrawn_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
        ),
        sa.CheckConstraint("length(btrim(words)) > 0", name=op.f("ck_product_wishes_words_present")),
        sa.ForeignKeyConstraint(
            ["released_by_user_id"], ["users.id"],
            name=op.f("fk_product_wishes_released_by_user_id_users"), ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_product_wishes")),
        sa.UniqueConstraint("wish", name=op.f("uq_product_wishes_wish")),
    )  # fmt: skip


def downgrade() -> None:
    raise NotImplementedError("Migrations are forward-only (AGENTS.md)")
