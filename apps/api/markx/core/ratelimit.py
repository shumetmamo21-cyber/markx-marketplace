"""Fixed-window rate limits kept in PostgreSQL (blueprint F.3, H.2).

Each hit is counted in its own short transaction, on its own connection, so
the count survives even when the request it belongs to is rolled back.
"""

from __future__ import annotations

from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import UTC, datetime, timedelta

from sqlalchemy import text

from markx.core.db import get_side_engine
from markx.core.errors import RateLimited

_HIT = text(
    """
    insert into rate_limit_counters (bucket, window_start, count)
    values (:bucket, :window_start, 1)
    on conflict (bucket, window_start)
    do update set count = rate_limit_counters.count + 1
    returning count
    """
)
_PEEK = text(
    "select count from rate_limit_counters where bucket = :bucket and window_start = :window_start"
)
_GIVE_BACK = text(
    "update rate_limit_counters set count = count - 1"
    " where bucket = :bucket and window_start = :window_start and count > 0"
)

# What the request in hand has counted so far, where somebody may have to give it back.
Counted = list[tuple[str, datetime]]
_counted: ContextVar[Counted | None] = ContextVar("markx_counted", default=None)


@contextmanager
def remembered() -> Iterator[Counted]:
    """What is counted meanwhile, for `give_back`."""
    counted: Counted = []
    token = _counted.set(counted)
    try:
        yield counted
    finally:
        _counted.reset(token)


def give_back(counted: Iterable[tuple[str, datetime]]) -> None:
    """MarkX itself turned the request away before it had looked at anything (D-190): it was no
    try, and nobody comes nearer to a limit by it."""
    with get_side_engine().begin() as connection:
        for bucket, window_start in counted:
            connection.execute(_GIVE_BACK, {"bucket": bucket, "window_start": window_start})


# The longest window any limit may use. The retention job (F-08) deletes a
# counter only once this much time, and a margin, has passed since its window
# began, so it never deletes a count that is still being used.
LONGEST_WINDOW = timedelta(days=1)


def _window_start(now: datetime, window: timedelta) -> datetime:
    if window > LONGEST_WINDOW:
        raise ValueError(f"a rate-limit window may be at most {LONGEST_WINDOW}, not {window}")
    seconds = int(window.total_seconds())
    return datetime.fromtimestamp(int(now.timestamp()) // seconds * seconds, UTC)


def hit(bucket: str, limit: int, window: timedelta, *, now: datetime | None = None) -> int:
    """Count one event. Raises RateLimited once the limit is passed."""
    now = now or datetime.now(UTC)
    window_start = _window_start(now, window)
    with get_side_engine().begin() as connection:
        count = connection.execute(
            _HIT, {"bucket": bucket, "window_start": window_start}
        ).scalar_one()
    if (counted := _counted.get()) is not None:
        counted.append((bucket, window_start))
    if count > limit:
        retry_after = int((window_start + window - now).total_seconds()) + 1
        refused = RateLimited(
            "rate_limited",
            "Too many requests. Please wait and try again.",
            details={"retry_after_seconds": max(retry_after, 1)},
        )
        refused.bucket = bucket  # for the count of who was refused (D-208); never sent
        raise refused
    return int(count)


def seconds_left(window: timedelta, *, now: datetime | None = None) -> int:
    """Seconds until the current window ends, so a refusal can say how long to wait."""
    now = now or datetime.now(UTC)
    window_start = _window_start(now, window)
    return max(int((window_start + window - now).total_seconds()) + 1, 1)


def current(bucket: str, window: timedelta, *, now: datetime | None = None) -> int:
    now = now or datetime.now(UTC)
    with get_side_engine().connect() as connection:
        count = connection.execute(
            _PEEK, {"bucket": bucket, "window_start": _window_start(now, window)}
        ).scalar_one_or_none()
    return int(count or 0)
