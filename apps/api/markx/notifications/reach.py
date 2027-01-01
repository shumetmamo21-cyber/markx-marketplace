"""How news of an order reaches one person outside MarkX (D-166): in Telegram, on the
phone, by email, or in no way. The pages say it to the person themselves, where they wait for such news."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Literal

from sqlalchemy.orm import Session

from markx.accounts import recovery_codes
from markx.accounts.models import User
from markx.core.config import get_config
from markx.notifications import email
from markx.notifications.push import get_push_sender
from markx.phones import service as phones


@dataclass(frozen=True, slots=True)
class Reach:
    by: Literal["telegram", "phone", "email", "none"]
    telegram_refuses: bool
    can_connect_telegram: bool
    email_to_do: Literal["confirm", "add"] | None
    bot_link: str | None
    # A browser may say yes to news here (D-203).
    phone_offered: bool = False


def of(db: Session, user: User) -> Reach:
    config = get_config()
    messages_there = get_push_sender() is not None
    connected = user.telegram_id is not None and messages_there
    refuses = connected and user.telegram_refused_at is not None
    emails = config.email_on and email.parts(db).orders > 0
    by_email = emails and user.email is not None and user.email_confirmed_at is not None
    return Reach(
        by=(
            "telegram"
            if connected and not refuses
            else "phone"
            if phones.of_account(db, user.id)
            else "email"
            if by_email
            else "none"
        ),
        telegram_refuses=refuses,
        can_connect_telegram=(
            user.telegram_id is None
            and messages_there
            and config.telegram_linking_ready
            # Not while an old one is taken off, or just after the account was recovered.
            and not recovery_codes.telegram_removal_waits(db, user.id)
            and recovery_codes.telegram_blocked_until(db, user.id, datetime.now(UTC)) is None
        ),
        email_to_do=None if not emails or by_email else "add" if user.email is None else "confirm",
        bot_link=(
            f"https://t.me/{config.telegram_bot_username}"
            if refuses and config.telegram_bot_username
            else None
        ),
        phone_offered=phones.is_on(db),
    )
