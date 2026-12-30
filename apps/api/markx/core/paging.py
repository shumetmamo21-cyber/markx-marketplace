"""How long a list may get that goes on with "more" (D-193).

A page asks for all that stand on it and one more, which says whether others follow. So nothing is
missed when a row goes away between two presses. Staff and shops read such lists, and
everybody their own messages.
"""

from __future__ import annotations

from typing import Any

from fastapi import Query

MORE_AT_MOST = 20_000


def more() -> Any:
    """The bounds of such a list's `limit`."""
    return Query(ge=1, le=MORE_AT_MOST)
