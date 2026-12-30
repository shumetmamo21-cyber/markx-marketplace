"""Whoever waited too long for a turn to have a password worked out (D-190). In a file of its own:
only the pages where a password is typed carry these words."""

from __future__ import annotations

from markx.core.errors import AppError


class SignInBusy(AppError):
    """It says nothing about any account, and what the request counted against a limit is given
    back (`turns.queue`)."""

    status_code = 503

    def __init__(self) -> None:
        super().__init__(
            "sign_in_busy",
            "Many people are signing in right now. Please press again.",
            details={"retry_after_seconds": 2},
        )
