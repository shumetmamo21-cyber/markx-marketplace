"""Whoever sends a password waits here, holding nothing (D-190).

Working out a password takes a processor and much memory for a moment, so one process does only a
few at a time (`core.security`). A request that waited for that inside its own work would keep a
thread and perhaps a connection to the database meanwhile, and a process has forty threads and
twenty connections for everything: with many people signing in in the same moment every other page
would stand still. So a route that may work out a password says so: the process takes a few of
these requests in hand, and the others wait before anything is looked at, without a thread and
without a connection. Whoever is in hand looks at the simple limits first, and only then waits for
a place.

**Two lines.** `InTurn` is for whoever is not signed in yet: signing in, a new account, a new
password by a link or a code. `InOwnTurn` is for routes that only somebody signed in can use, staff
included: a rush at the door never keeps them from their work.

**One address holds `OF_ONE_ADDRESS` requests of a line at once,** waiting or in hand, so that
nobody stands in front of everybody else with many. One more is answered at once.

That answer, and the one after `WAIT_SECONDS`, is one friendly sentence, `sign_in_busy`. It was no
try: nothing was counted yet, and what a request in hand had counted is given back.
"""

from __future__ import annotations

import asyncio
import ipaddress
from collections import Counter
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Final

from fastapi import Depends, Request
from fastapi.concurrency import run_in_threadpool

from markx.core import ratelimit, security
from markx.core.http import client_ip
from markx.core.turns.busy import SignInBusy

# PROVISIONAL (P-190-3): of the forty threads and twenty connections of a process, ten at most are
# ever used by requests with a password: six by people who sign in, four by people who are signed in.
AT_ONCE: Final = 6
AT_ONCE_SIGNED_IN: Final = 4
# PROVISIONAL (P-190-7): the people behind one mobile network share an address, and may sixty times
# in an hour try to sign in from it (P-119-5), so six of them in one second and a half is a lot; and
# six passwords are worked out in about that time, which is all that one address can make the others
# wait. The seventh reads "Please press again", and is not counted.
OF_ONE_ADDRESS: Final = 6


class _Line:
    """In one event loop: a server has one."""

    def __init__(self, at_once: int) -> None:
        self.at_once = at_once
        self.loop: asyncio.AbstractEventLoop | None = None
        self.hands = asyncio.Semaphore(at_once)
        self.held: Counter[str] = Counter()

    def here(self) -> tuple[asyncio.Semaphore, Counter[str]]:
        loop = asyncio.get_running_loop()
        if self.loop is not loop:
            self.loop, self.hands, self.held = loop, asyncio.Semaphore(self.at_once), Counter()
        return self.hands, self.held


_signing_in = _Line(AT_ONCE)
_signed_in = _Line(AT_ONCE_SIGNED_IN)


def _address(request: Request) -> str:
    """An IPv4 address, or the /64 of an IPv6 one, which one household or phone holds whole."""
    ip = client_ip(request)
    if ip is None:
        return "unknown"
    address = ipaddress.ip_address(ip)
    if isinstance(address, ipaddress.IPv6Address):
        if address.ipv4_mapped is not None:
            return str(address.ipv4_mapped)
        return str(ipaddress.ip_network(f"{address}/64", strict=False))
    return str(address)


@asynccontextmanager
async def _turn(line: _Line, who: str) -> AsyncIterator[None]:
    hands, held = line.here()
    if held[who] >= OF_ONE_ADDRESS:
        raise SignInBusy
    held[who] += 1
    try:
        try:
            await asyncio.wait_for(hands.acquire(), security.WAIT_SECONDS)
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
            hands.release()
    finally:
        held[who] -= 1
        if held[who] <= 0:
            del held[who]


async def in_turn(request: Request) -> AsyncIterator[None]:
    async with _turn(_signing_in, _address(request)):
        yield


async def in_own_turn(request: Request) -> AsyncIterator[None]:
    async with _turn(_signed_in, _address(request)):
        yield


# In the `dependencies` of a route, so that it comes before the session is looked up.
InTurn = Depends(in_turn, scope="function")
InOwnTurn = Depends(in_own_turn, scope="function")
