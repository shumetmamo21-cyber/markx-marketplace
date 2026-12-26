"""D-169: a buyer finds it, in any words.

`search_words`: what MarkX's staff wrote about words that mean the same; the list that goes with
the program is not in the database. `search_shop_words`: every word of the goods, with
what it sounds like, so that a word typed with a mistake finds the one that was meant.
`search_documents.kinds`: what a product is by its name; `form`: in which form a document is written.
They begin empty, and the worker fills them. Nothing that is there changes.

Revision ID: 0062
Revises: 0061
Create Date: 2027-01-04 09:00:00+00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0062"
down_revision: str | None = "0061"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _words(name: str) -> sa.Column:  # type: ignore[type-arg]
    return sa.Column(name, postgresql.ARRAY(sa.Text()), server_default="{}", nullable=False)


def upgrade() -> None:
    op.create_table(
        "search_words",
        sa.Column("code", sa.Text(), nullable=False),
        sa.Column("what", sa.Text(), nullable=False),
        sa.Column("category", sa.Text(), nullable=True),
        _words("broader"),
        _words("english"),
        _words("amharic"),
        _words("latin"),
        sa.Column("is_active", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        sa.Column("updated_by_user_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(),
                  nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(),
                  nullable=False),
        sa.CheckConstraint(
            "code ~ '^[a-z0-9]+(-[a-z0-9]+)*$'", name=op.f("ck_search_words_code_format")
        ),
        sa.CheckConstraint(
            "what in ('goods', 'who', 'colour', 'material', 'size', 'condition', 'brand', 'filler', 'head')",
            name=op.f("ck_search_words_what_allowed"),
        ),
        sa.CheckConstraint("not (code = any(broader))", name=op.f("ck_search_words_not_broader_than_itself")),
        sa.CheckConstraint(
            "cardinality(english) + cardinality(amharic) + cardinality(latin) between 1 and 200",
            name=op.f("ck_search_words_has_words"),
        ),
        sa.ForeignKeyConstraint(
            ["updated_by_user_id"], ["users.id"],
            name=op.f("fk_search_words_updated_by_user_id_users"), ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("code", name=op.f("pk_search_words")),
    )  # fmt: skip
    op.create_table(
        "search_shop_words",
        sa.Column("word", sa.Text(), nullable=False),
        sa.Column("near", postgresql.ARRAY(sa.Text()), nullable=False),
        sa.PrimaryKeyConstraint("word", name=op.f("pk_search_shop_words")),
    )
    op.create_index(
        "ix_search_shop_words_near", "search_shop_words", ["near"], postgresql_using="gin"
    )
    op.add_column(
        "search_documents", sa.Column("kinds", postgresql.ARRAY(sa.Text()), nullable=True)
    )
    op.create_index(
        "ix_search_documents_kinds", "search_documents", ["kinds"], postgresql_using="gin"
    )
    # Which form a document is written in. Those of before are 0, and the worker of this version
    # writes them anew within a minute (`search.rebuild_older`).
    op.add_column(
        "search_documents",
        sa.Column("form", sa.SmallInteger(), server_default=sa.text("0"), nullable=False),
    )


def downgrade() -> None:
    # Migrations are forward-only (blueprint F.3). A mistake is corrected by a
    # new migration, never by rolling the schema back.
    raise NotImplementedError("migrations are forward-only")
