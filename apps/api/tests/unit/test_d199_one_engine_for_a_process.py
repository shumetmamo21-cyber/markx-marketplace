"""D-199: a process of the API has one pool of connections, also when many ask in its first moment. The
database is given as many connections as all pools together may want, and no more."""

from __future__ import annotations

import threading
import time
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace

import pytest

from markx.core import db


@pytest.mark.parametrize("which", ["get_engine", "get_side_engine"])
def test_all_who_ask_at_once_get_the_same_one(which: str, monkeypatch: pytest.MonkeyPatch) -> None:
    get = getattr(db, which)
    before = get()
    made: list[int] = []

    def slowly(*_: int) -> SimpleNamespace:
        time.sleep(0.05)
        made.append(threading.get_ident())
        return SimpleNamespace(number=len(made))

    monkeypatch.setattr(db, "_engine", slowly)
    get.cache_clear()
    try:
        together = threading.Barrier(20)

        def ask(_: int) -> int:
            together.wait()
            return id(get())

        with ThreadPoolExecutor(max_workers=20) as crowd:
            assert len(set(crowd.map(ask, range(20)))) == 1
        assert len(made) == 1
    finally:
        # Whatever the tests after this one use is the one from before.
        get.cache_clear()
        monkeypatch.setattr(db, "_engine", lambda *_: before)
        assert get() is before
