"""Whoever sends a password waits here, holding nothing (D-190).

Working out a password takes a processor and much memory for a moment, so one process does only a
few at a time (`core.security`). A request that waited for that inside its own work would keep a
thread and perhaps a connection to the database meanwhile, and a process has forty threads and
twenty connections for everything: with many people signing in in the same moment every other page
would stand still. So a route that may work out a password says so with `InTurn`: the process takes
`AT_ONCE` of these requests in hand, and the others wait before anything is looked at, without a
thread and without a connection. Whoever is in hand looks at the simple limits first, and only then
waits for a place.

After `WAIT_SECONDS` the answer is one friendly sentence, `sign_in_busy`. That was no try: nothing
was counted yet, and what a request in hand had counted is given back.
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from typing import Final

from fastapi import Depends
from fastapi.concurrency import run_in_threadpool

from markx.core import ratelimit, security
from markx.core.turns.busy import SignInBusy

# PROVISIONAL (P-190-3): of the forty threads and twenty connections of a process, so many at most
# are ever used by requests with a password.
AT_ONCE: Final = 8

_turn: tuple[asyncio.AbstractEventLoop, asyncio.Semaphore] | None = None


def _semaphore() -> asyncio.Semaphore:
    global _turn
    loop = asyncio.get_running_loop()
    if _turn is None or _turn[0] is not loop:
        _turn = (loop, asyncio.Semaphore(AT_ONCE))
    return _turn[1]


async def in_turn() -> AsyncIterator[None]:
    turn = _semaphore()
    try:
        await asyncio.wait_for(turn.acquire(), security.WAIT_SECONDS)
    except TimeoutError:
        raise SignInBusy from None
    try:
        with ratelimit.remembered() as counted:
            try:
                yield
            except SignInBusy:
                await run_in_threadpool(ratelimit.give_back, counted)
                raise
    finally:
        turn.release()


# In the `dependencies` of a route, so that it comes before the session is looked up.
InTurn = Depends(in_turn, scope="function")
