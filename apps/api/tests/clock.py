"""Moments for tests of what MarkX does of its own accord."""

from __future__ import annotations

from datetime import datetime, timedelta

from markx.sellers.hours import ADDIS_ABABA


def noon_in_a_week() -> datetime:
    """The same day of next week in Addis Ababa, by day: the figures of a week go out by day alone
    (D-187)."""
    return (datetime.now(ADDIS_ABABA) + timedelta(days=7)).replace(hour=12)
