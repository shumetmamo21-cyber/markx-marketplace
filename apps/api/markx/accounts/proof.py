"""What staff show before an important step (D-190). In a file of its own: its words are for the
pages of the staff alone, and no other page carries them."""

from __future__ import annotations

from datetime import datetime

from markx.accounts.models import Session
from markx.accounts.passwords import proved_recently
from markx.core.errors import ValidationFailed


def refuse_unproved_staff(session: Session, now: datetime) -> None:
    """The page then asks in the same place, sends the staff password to `POST /admin/prove`, and
    does the step again."""
    if not proved_recently(session, now):
        raise ValidationFailed("staff_password_required", "Enter your staff password.")
