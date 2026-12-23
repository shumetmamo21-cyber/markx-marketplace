"""D-130 (F-25, decided by the founder): a link to MarkX's bot opens nothing by
itself. The bot shows a code of six digits, and only the browser in which the
step began can use it.

* `telegram_sign_ins`: a new state, `code_shown` (Telegram confirmed the
  number, and the code is waited for), in which the number is kept as in
  `choosing`; `code_attempts`, `code_typed_at` and `choice` (what the person
  pressed in the bot before the code was typed); one more refusal reason,
  `wrong_codes`.
* `telegram_link_tokens`: which Telegram account opened the link, and when,
  only while its code is waited for; `code_attempts`; the same new reason.
* `email_messages.purpose`: `notice` (something changed on the account) and
  `warning` (MarkX staff made a recovery code for it). The emails themselves
  are not stored, as before.

The checks that are replaced allow everything they allowed before, and more.
No existing row is changed and nothing is deleted. A sign-in that was under way
when this runs starts again: its number was confirmed without a code.

Revision ID: 0038
Revises: 0037
Create Date: 2026-12-23 15:00:00+00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0038"
down_revision: str | None = "0037"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

SIGN_IN_STATUSES = (
    "pending",
    "opened",
    "code_shown",
    "choosing",
    "confirmed",
    "consumed",
    "refused",
    "revoked",
)
SIGN_IN_FAILURES = (
    "phone_not_ethiopian",
    "phone_on_other_telegram",
    "phone_in_use",
    "account_inactive",
    "recently_recovered",
    "account_has_other_telegram",
    "telegram_in_use",
    "phone_on_other_account",
    "wrong_codes",
)
LINK_FAILURES = (
    "telegram_in_use",
    "already_connected",
    "account_inactive",
    "session_ended",
    "recently_recovered",
    "wrong_codes",
)
EMAIL_PURPOSES = ("confirm", "reset", "test", "notice", "warning")


def _listed(values: Sequence[str]) -> str:
    return ", ".join(f"'{value}'" for value in values)


def _replace(table: str, name: str, condition: str) -> None:
    op.drop_constraint(op.f(f"ck_{table}_{name}"), table, type_="check")
    op.create_check_constraint(op.f(f"ck_{table}_{name}"), table, condition)


def _add(table: str, name: str, condition: str) -> None:
    op.create_check_constraint(op.f(f"ck_{table}_{name}"), table, condition)


def upgrade() -> None:
    sign_ins = "telegram_sign_ins"
    op.add_column(
        sign_ins, sa.Column("code_attempts", sa.Integer(), server_default="0", nullable=False)
    )
    op.add_column(sign_ins, sa.Column("code_typed_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column(sign_ins, sa.Column("choice", sa.Text(), nullable=True))
    _replace(sign_ins, "status_allowed", f"status in ({_listed(SIGN_IN_STATUSES)})")
    _replace(
        sign_ins,
        "failure_reason_allowed",
        f"failure_reason is null or failure_reason in ({_listed(SIGN_IN_FAILURES)})",
    )
    _replace(
        sign_ins,
        "opened_by_a_telegram_account",
        "status not in ('opened', 'code_shown', 'choosing', 'confirmed', 'consumed') "
        "or telegram_id is not null",
    )
    _replace(
        sign_ins,
        "finished_once_settled",
        "(finished_at is null) = "
        "(status in ('pending', 'opened', 'code_shown', 'choosing', 'confirmed'))",
    )
    _replace(
        sign_ins,
        "phone_while_choosing",
        "(phone is not null) = (status in ('code_shown', 'choosing'))",
    )
    _add(sign_ins, "code_attempts_range", "code_attempts between 0 and 5")
    _add(
        sign_ins,
        "no_code_typed_before_it_is_shown",
        "code_typed_at is null or status not in ('pending', 'opened', 'code_shown')",
    )
    _add(sign_ins, "choice_allowed", "choice is null or choice in ('create', 'email')")

    links = "telegram_link_tokens"
    op.add_column(links, sa.Column("telegram_id", sa.BigInteger(), nullable=True))
    op.add_column(links, sa.Column("opened_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column(
        links, sa.Column("code_attempts", sa.Integer(), server_default="0", nullable=False)
    )
    _replace(
        links,
        "failure_reason_allowed",
        f"failure_reason is null or failure_reason in ({_listed(LINK_FAILURES)})",
    )
    _add(
        links,
        "telegram_account_only_while_it_waits",
        "telegram_id is null or (status = 'pending' and opened_at is not null)",
    )
    _add(links, "code_attempts_range", "code_attempts between 0 and 5")

    _replace("email_messages", "purpose_allowed", f"purpose in ({_listed(EMAIL_PURPOSES)})")


def downgrade() -> None:
    # Migrations are forward-only (blueprint F.3). A mistake is corrected by a
    # new migration, never by rolling the schema back.
    raise NotImplementedError("migrations are forward-only")
