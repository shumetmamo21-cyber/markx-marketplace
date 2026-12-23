"""Keys made in one process rise, whatever the clock does (D-137)."""

from __future__ import annotations

import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime

import pytest

from markx.core import ids


def test_keys_rise_also_within_a_millisecond_and_when_the_clock_goes_back(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    now = time.time_ns()
    ticks = iter([now, now, now, now + 100, now - 5_000_000, now])
    monkeypatch.setattr(ids.time, "time_ns", lambda: next(ticks, now))
    made = [ids.uuid7() for _ in range(6)]
    assert made == sorted(made)
    assert len(set(made)) == 6


def test_a_key_is_a_version_7_uuid_of_this_moment() -> None:
    before = datetime.now(UTC).timestamp()
    key = ids.uuid7()
    assert (key.version, key.variant) == (7, uuid.RFC_4122)
    assert before - 0.01 <= (key.int >> 80) / 1000 <= datetime.now(UTC).timestamp() + 0.01


def test_many_threads_never_make_the_same_key() -> None:
    with ThreadPoolExecutor(max_workers=8) as pool:
        made = [key for part in pool.map(lambda _: [ids.uuid7() for _ in range(2_000)], range(8))
                for key in part]  # fmt: skip
    assert len({key.int >> 64 for key in made}) == len(made)
