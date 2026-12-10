"""F-35, decided by the founder (D-120): when someone continues with
Telegram and no MarkX account has that Telegram account, MarkX asks first,
"Create a new account" or "Sign in with email and connect Telegram", and
makes nothing until they choose.

* `telegram_sign_ins.status`: a new state, `choosing`. Telegram has
  confirmed the person's Telegram account and number; no account was made.
* `telegram_sign_ins.phone`: the number Telegram confirmed, kept only while
  the sign-in is `choosing` (a check says so), for the account the person
  may choose to make.
* `telegram_sign_ins.failure_reason`: two new reasons for the email way,
  `account_has_other_telegram` and `telegram_in_use`.
* The checks that list the states still waiting (`finished_once_settled`)
  and the states opened by a Telegram account
  (`opened_by_a_telegram_account`) include `choosing`.

No row is changed or deleted: rows from before have no number and are not
`choosing`.

Revision ID: 0033
Revises: 0032
Create Date: 2026-12-10 15:00:00+00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0033"
down_revision: str | None = "0032"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# The same pattern as `users.phone` (`markx.accounts.models.PHONE_PATTERN`).
PHONE_PATTERN = r"^\+251[79][0-9]{8}$"
STATUSES = ("pending", "opened", "choosing", "confirmed", "consumed", "refused", "revoked")
SIGN_IN_FAILURES = (
    "phone_not_ethiopian",
    "phone_on_other_telegram",
    "phone_in_use",
    "account_inactive",
    "recently_recovered",
    "account_has_other_telegram",
    "telegram_in_use",
)


def _listed(values: Sequence[str]) -> str:
    return ", ".join(f"'{value}'" for value in values)


def _replace_check(name: str, condition: str) -> None:
    op.drop_constraint(op.f(f"ck_telegram_sign_ins_{name}"), "telegram_sign_ins", type_="check")
    op.create_check_constraint(op.f(f"ck_telegram_sign_ins_{name}"), "telegram_sign_ins", condition)


def upgrade() -> None:
    op.add_column("telegram_sign_ins", sa.Column("phone", sa.Text(), nullable=True))
    _replace_check("status_allowed", f"status in ({_listed(STATUSES)})")
    _replace_check(
        "failure_reason_allowed",
        f"failure_reason is null or failure_reason in ({_listed(SIGN_IN_FAILURES)})",
    )
    _replace_check(
        "opened_by_a_telegram_account",
        "status not in ('opened', 'choosing', 'confirmed', 'consumed') "
        "or telegram_id is not null",
    )
    _replace_check(
        "finished_once_settled",
        "(finished_at is null) = (status in ('pending', 'opened', 'choosing', 'confirmed'))",
    )
    op.create_check_constraint(
        op.f("ck_telegram_sign_ins_phone_while_choosing"),
        "telegram_sign_ins",
        "(phone is not null) = (status = 'choosing')",
    )
    op.create_check_constraint(
        op.f("ck_telegram_sign_ins_phone_format"),
        "telegram_sign_ins",
        f"phone is null or phone ~ '{PHONE_PATTERN}'",
    )


def downgrade() -> None:
    # Migrations are forward-only (blueprint F.3). A mistake is corrected by a
    # new migration, never by rolling the schema back.
    raise NotImplementedError("migrations are forward-only")
