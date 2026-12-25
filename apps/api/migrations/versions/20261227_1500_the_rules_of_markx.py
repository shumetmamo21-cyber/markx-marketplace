"""D-153: the rules of MarkX, in the founder's own words.

`rule_drafts`: the four texts as they are being written, one row for each.
`rule_texts`: every published version, in both languages. `rule_acceptances`: which version
a new account was shown and a shop accepted, and when. The last two are never changed nor
emptied, which the database itself sees to, as for the audit log.

Three new, empty tables; no existing row changes, and nothing is published.

Revision ID: 0051
Revises: 0050
Create Date: 2026-12-27 15:00:00+00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0051"
down_revision: str | None = "0050"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

ID = postgresql.UUID(as_uuid=True)
WHEN = sa.DateTime(timezone=True)
KINDS = "kind in ('buyers', 'shops', 'privacy', 'returns')"


def upgrade() -> None:
    t = "rule_drafts"
    op.create_table(
        t,
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("body_en", sa.Text(), nullable=False),
        sa.Column("body_am", sa.Text(), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("updated_by_user_id", ID, nullable=False),
        sa.Column("updated_at", WHEN, server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint(KINDS, name=op.f(f"ck_{t}_kind_allowed")),
        sa.CheckConstraint("revision > 0", name=op.f(f"ck_{t}_revision_positive")),
        sa.ForeignKeyConstraint(
            ["updated_by_user_id"], ["users.id"], name=op.f(f"fk_{t}_updated_by_user_id_users"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("kind", name=op.f(f"pk_{t}")),
    )  # fmt: skip
    t = "rule_texts"
    op.create_table(
        t,
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("body_en", sa.Text(), nullable=False),
        sa.Column("body_am", sa.Text(), nullable=False),
        sa.Column("holds_from", sa.Date(), nullable=False),
        sa.Column("published_by_user_id", ID, nullable=False),
        sa.Column("id", ID, nullable=False),
        sa.Column("created_at", WHEN, server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint(KINDS, name=op.f(f"ck_{t}_kind_allowed")),
        sa.CheckConstraint("version > 0", name=op.f(f"ck_{t}_version_positive")),
        sa.CheckConstraint(
            "length(btrim(body_en)) > 0 and length(btrim(body_am)) > 0",
            name=op.f(f"ck_{t}_both_languages"),
        ),
        sa.ForeignKeyConstraint(
            ["published_by_user_id"], ["users.id"],
            name=op.f(f"fk_{t}_published_by_user_id_users"), ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f(f"pk_{t}")),
        sa.UniqueConstraint("kind", "version", name=op.f(f"uq_{t}_kind_version")),
    )  # fmt: skip
    t = "rule_acceptances"
    op.create_table(
        t,
        sa.Column("user_id", ID, nullable=False),
        sa.Column("seller_id", ID, nullable=True),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("how", sa.Text(), nullable=False),
        sa.Column("id", ID, nullable=False),
        sa.Column("created_at", WHEN, server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint(
            "how in ('registered', 'applied', 'seller_centre')", name=op.f(f"ck_{t}_how_allowed")
        ),
        sa.CheckConstraint(
            "(how = 'registered') = (seller_id is null)", name=op.f(f"ck_{t}_a_shop_or_a_person")
        ),
        sa.ForeignKeyConstraint(
            ["kind", "version"], ["rule_texts.kind", "rule_texts.version"],
            name=op.f(f"fk_{t}_kind_version_rule_texts"), ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["seller_id"], ["sellers.id"], name=op.f(f"fk_{t}_seller_id_sellers"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"], ["users.id"], name=op.f(f"fk_{t}_user_id_users"), ondelete="RESTRICT"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f(f"pk_{t}")),
    )  # fmt: skip
    op.create_index(
        f"uq_{t}_shop", t, ["seller_id", "kind", "version"], unique=True,
        postgresql_where=sa.text("seller_id is not null"),
    )  # fmt: skip
    op.create_index(
        f"uq_{t}_person", t, ["user_id", "kind", "version"], unique=True,
        postgresql_where=sa.text("seller_id is null"),
    )  # fmt: skip
    for table in ("rule_texts", "rule_acceptances"):
        op.execute(
            f"create trigger trg_{table}_append_only before update or delete on {table} "
            "for each row execute function markx_forbid_change()"
        )
        op.execute(f"revoke update, delete, truncate on {table} from markx_app")
    # Nothing of it is for figures: a draft is for staff, who accepted what is about a person.
    for table in ("rule_drafts", "rule_texts", "rule_acceptances"):
        op.execute(f"revoke all on {table} from markx_readonly")


def downgrade() -> None:
    raise NotImplementedError("Migrations are forward-only (AGENTS.md)")
