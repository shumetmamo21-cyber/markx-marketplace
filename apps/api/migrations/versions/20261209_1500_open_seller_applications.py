"""Anyone signed in may apply to sell (D-118; the founder's decision of 9
December 2026), replacing blueprint D.3's "invite-only at launch". Staff
still review every application, exactly as before.

The setting `sellers.invite_only` is now off by default in the code. A
server where staff stored it as on would keep asking for an invitation, so
a stored `true` becomes `false` here, with an audit-log row by the system
(the same `setting.change` row a staff change writes, before and after). A
stored `false`, and a server that never stored the setting, are left as
they are. Invitations themselves are unchanged: staff may still send them,
and a super administrator who switches the setting on again makes them
required again.

No table or column changes; nothing deleted.

Revision ID: 0030
Revises: 0029
Create Date: 2026-12-09 15:00:00+00:00
"""

import json
import os
import time as clock
import uuid
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0030"
down_revision: str | None = "0029"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

KEY = "sellers.invite_only"


def _uuid7() -> uuid.UUID:
    """A time-ordered id, as `markx.core.ids.uuid7` makes (RFC 9562, v7)."""
    millis = clock.time_ns() // 1_000_000
    value = (millis & ((1 << 48) - 1)) << 80
    value |= int.from_bytes(os.urandom(10), "big") & ((1 << 80) - 1)
    value = (value & ~(0xF << 76)) | (0x7 << 76)  # version 7
    value = (value & ~(0x3 << 62)) | (0x2 << 62)  # the RFC's variant
    return uuid.UUID(int=value)


def open_applications(connection: sa.Connection) -> bool:
    """Turn a stored "invitation only" off, as the founder decided. Safe to
    run again. Returns whether it changed anything."""
    stored = connection.execute(
        sa.text("select value from settings where key = :key for update"), {"key": KEY}
    ).first()
    if stored is None or stored.value is not True:
        return False
    connection.execute(
        sa.text(
            "update settings set value = cast(:value as jsonb), updated_at = now() "
            "where key = :key"
        ),
        {"value": json.dumps(False), "key": KEY},
    )
    connection.execute(
        sa.text(
            "insert into audit_log (id, actor_type, actor_user_id, action, target_type, "
            "target_id, before, after) values (:id, 'system', null, 'setting.change', "
            "'setting', :key, cast(:before as jsonb), cast(:after as jsonb))"
        ),
        {
            "id": _uuid7(),
            "key": KEY,
            "before": json.dumps({"value": True}),
            "after": json.dumps({"value": False}),
        },
    )
    return True


def upgrade() -> None:
    open_applications(op.get_bind())


def downgrade() -> None:
    # Migrations are forward-only (blueprint F.3). A mistake is corrected by a
    # new migration, never by rolling the schema back.
    raise NotImplementedError("migrations are forward-only")
