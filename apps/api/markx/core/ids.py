"""Time-ordered UUIDs (version 7, RFC 9562).

PostgreSQL gains a built-in uuidv7() only in version 18, so keys are generated
here. Time-ordered keys keep B-tree inserts local, which random UUIDs do not.

Within one process each key is greater than the one before it (RFC 9562, 6.2,
method 3; D-137): the 12 bits after the milliseconds hold the part of a
millisecond that has passed, and move on by one when two keys fall into the same
part. Until then two rows made in the same millisecond had no order, and what is
sorted by its key, such as messages that leave together, came in any.
"""

from __future__ import annotations

import os
import threading
import time
import uuid
from datetime import datetime

_lock = threading.Lock()
_last = 0  # the time part of the newest key: milliseconds, then 1/4096ths of one


def _next_moment() -> int:
    global _last
    with _lock:
        _last = max(_last + 1, (time.time_ns() << 12) // 1_000_000)
        return _last


def uuid7() -> uuid.UUID:
    moment = _next_moment()
    value = ((moment >> 12) & 0xFFFF_FFFF_FFFF) << 80
    value |= 0x7 << 76  # version 7
    value |= (moment & 0x0FFF) << 64
    value |= 0b10 << 62  # RFC 4122 variant
    value |= int.from_bytes(os.urandom(8), "big") & 0x3FFF_FFFF_FFFF_FFFF  # 62 random bits
    return uuid.UUID(int=value)


def first_uuid7_of(moment: datetime) -> uuid.UUID:
    """The smallest key of that millisecond: every key made before it is smaller, every
    later one is not (D-155)."""
    value = (int(moment.timestamp() * 1000) & 0xFFFF_FFFF_FFFF) << 80
    return uuid.UUID(int=value | 0x7 << 76 | 0b10 << 62)
