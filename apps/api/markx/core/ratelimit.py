"""Fixed-window rate limits kept in PostgreSQL (blueprint F.3, H.2).

Each hit is counted in its own short transaction, on its own connection, so
the count survives even when the request it belongs to is rolled back.
"""

from __future__ import annotations

from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import UTC, datetime, timedelta

from sqlalchemy import Connection, text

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
_SINCE = text(
    "select window_start, count from rate_limit_counters"
    " where bucket = :bucket and window_start >= :since order by window_start"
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
        raise _limited(bucket, int((window_start + window - now).total_seconds()) + 1)
    return int(count)


def _limited(bucket: str, seconds: int) -> RateLimited:
    refused = RateLimited(
        "rate_limited",
        "Too many requests. Please wait and try again.",
        details={"retry_after_seconds": max(seconds, 1)},
    )
    refused.bucket = bucket  # for the count of who was refused (D-208); never sent
    return refused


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


_HOUR = timedelta(hours=1)


_ANY_DAY = timedelta(hours=25)  # an hour counts as long as a minute of it is within 24 hours


def _of_any_day(connection: Connection, bucket: str, now: datetime) -> list[tuple[datetime, int]]:
    """What was counted in the last 24 hours, by the hour, the oldest first."""
    since = _window_start(now, _HOUR) - timedelta(days=1)
    rows = connection.execute(_SINCE, {"bucket": bucket, "since": since})
    return [(began, int(count)) for began, count in rows]


def _room_again(hours: list[tuple[datetime, int]], limit: int, now: datetime) -> int:
    """Seconds until so much of it is a day old that one more fits."""
    left = sum(count for _, count in hours)
    for began, count in hours:
        left -= count
        if left < limit:
            return max(int((began + _ANY_DAY - now).total_seconds()) + 1, 1)
    return int(_ANY_DAY.total_seconds())


def in_any_day(bucket: str, *, now: datetime | None = None) -> int:
    """How often it was counted by the hour (`hit` with a window of one) in the last 24 hours."""
    with get_side_engine().connect() as connection:
        return sum(n for _, n in _of_any_day(connection, bucket, now or datetime.now(UTC)))


def hit_in_any_day(bucket: str, limit: int, *, now: datetime | None = None) -> None:
    """Count one event of at most `limit` in any 24 hours, not in those of one date: a limit that
    begins anew at midnight lets twice as many through around it (D-208). A refused one is not
    counted: else whoever goes on asking would keep everybody there out for good."""
    now = now or datetime.now(UTC)
    window_start = _window_start(now, _HOUR)
    with get_side_engine().begin() as connection:
        connection.execute(_HIT, {"bucket": bucket, "window_start": window_start})
        hours = _of_any_day(connection, bucket, now)
        refused = sum(count for _, count in hours) > limit
        if refused:
            connection.execute(_GIVE_BACK, {"bucket": bucket, "window_start": window_start})
            hours[-1] = (hours[-1][0], hours[-1][1] - 1)
    if refused:
        raise _limited(bucket, _room_again(hours, limit, now))
    if (counted := _counted.get()) is not None:
        counted.append((bucket, window_start))


def full_in_any_day(bucket: str, limit: int, *, now: datetime | None = None) -> int | None:
    """Seconds until one more would fit into `hit_in_any_day`; None: it fits now. It only looks."""
    now = now or datetime.now(UTC)
    with get_side_engine().connect() as connection:
        hours = _of_any_day(connection, bucket, now)
    return _room_again(hours, limit, now) if sum(count for _, count in hours) >= limit else None
