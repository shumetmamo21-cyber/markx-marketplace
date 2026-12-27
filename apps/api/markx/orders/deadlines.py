"""When a seller must answer by (blueprint D.11, C-09), for a shop that has not said its own hours.
Pure, no database.

The response window counts business hours only, in Addis Ababa time: an order
placed at night is due some minutes after the shops open, not at 3 a.m. A shop's own hours, its
days of rest and its absence are in `sellers/hours.py` (D-171), and so is the arithmetic.
"""

from __future__ import annotations

from datetime import datetime

from markx.sellers.hours import ADDIS_ABABA, Hours, everyday

__all__ = ["ADDIS_ABABA", "response_deadline"]


def response_deadline(
    placed_at: datetime, *, window_minutes: int, open_hour: int, close_hour: int
) -> datetime:
    """`window_minutes` of open time after `placed_at`. Returns UTC.

    If the opening hours are not a real span (closing not after opening), the
    business day is taken to be the whole day.
    """
    return Hours(everyday(open_hour, close_hour)).answer_by(placed_at, window_minutes)
