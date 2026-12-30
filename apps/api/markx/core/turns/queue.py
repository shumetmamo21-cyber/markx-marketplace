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

**Fair turns.** A phone company puts thousands of people behind one address, so an address is never
refused for being many. The next free place in hand goes round the addresses that wait, and inside
one address whoever came first is first. So a crowd at one address makes somebody from elsewhere
wait for a few passwords, not for all of theirs.

Whoever waited for `WAIT_SECONDS`, or for whom there is no room (`MOST_WAITING`), reads one friendly
sentence, `sign_in_busy`. It was no try: nothing was counted yet, and what a request in hand had
counted is given back.
"""

from __future__ import annotations

import asyncio
import ipaddress
from collections import OrderedDict, deque
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Final

from fastapi import Depends, Request
from fastapi.concurrency import run_in_threadpool

from markx.core import ratelimit, security
from markx.core.config import get_config
from markx.core.http import client_ip
from markx.core.turns.busy import SignInBusy

# PROVISIONAL (P-190-3): in each line one request more than passwords that are worked out at the same
# time. It has its limits looked at meanwhile, so that no place stands empty; with more in hand,
# whoever has the next turn would stand behind all of those again.
AT_ONCE: Final = get_config().password_places + 1
# PROVISIONAL (P-190-7): how many may wait in one line. A process with one place was measured to let
# about ten people in each second, so about 150 in `WAIT_SECONDS`; this is twice as many. Whoever
# comes beyond that would wait for nothing, and each keeps a connection and a request in memory.
MOST_WAITING: Final = 300


class _Turns:
    """A line in one event loop."""

    def __init__(self, at_once: int) -> None:
        self.free = at_once
        # Who waits, by address: the address whose turn is next comes first. With each its number
        # in the order in which all of them came.
        self.waiting: OrderedDict[str, deque[tuple[int, asyncio.Future[bool]]]] = OrderedDict()
        self.came = 0

    def how_many_wait(self) -> int:
        return sum(len(of_one) for of_one in self.waiting.values())

    async def take(self, who: str) -> None:
        if self.free:
            self.free -= 1
            return
        mine: asyncio.Future[bool] = asyncio.get_running_loop().create_future()
        self.came += 1
        self.waiting.setdefault(who, deque()).append((self.came, mine))
        if self.how_many_wait() > MOST_WAITING:
            self._send_one_away()
        try:
            async with asyncio.timeout(security.WAIT_SECONDS):
                my_turn = await mine
        except BaseException as why:
            if mine.done() and not mine.cancelled() and mine.result():
                self.give()  # it came in the very moment of leaving: the next one has it
            else:
                self._leave(who, mine)
            if isinstance(why, TimeoutError):
                raise SignInBusy from None
            raise
        if not my_turn:
            raise SignInBusy

    def give(self) -> None:
        """A place in hand is free: round the addresses, one of each."""
        while self.waiting:
            who, of_one = next(iter(self.waiting.items()))
            _, first = of_one.popleft()
            if of_one:
                self.waiting.move_to_end(who)
            else:
                del self.waiting[who]
            if not first.done():
                first.set_result(True)
                return
        self.free += 1

    def _send_one_away(self) -> None:
        """No room: the newest of the address that has the most waiting, so that nobody loses the
        place to a crowd. Where several have as many, it is whoever came last of all."""
        who = max(self.waiting, key=lambda one: (len(self.waiting[one]), self.waiting[one][-1][0]))
        _, newest = self.waiting[who][-1]
        self._leave(who, newest)
        if not newest.done():
            newest.set_result(False)

    def _leave(self, who: str, gone: asyncio.Future[bool]) -> None:
        left = deque(one for one in self.waiting.get(who, ()) if one[1] is not gone)
        if left:
            self.waiting[who] = left  # its turn stays where it was
        else:
            self.waiting.pop(who, None)


class _Line:
    """A server has one event loop, tests have many."""

    def __init__(self, at_once: int) -> None:
        self.at_once = at_once
        self.loop: asyncio.AbstractEventLoop | None = None
        self.turns = _Turns(at_once)

    def here(self) -> _Turns:
        loop = asyncio.get_running_loop()
        if self.loop is not loop:
            self.loop, self.turns = loop, _Turns(self.at_once)
        return self.turns


_signing_in = _Line(AT_ONCE)
_signed_in = _Line(AT_ONCE)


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
    turns = line.here()
    await turns.take(who)
    try:
        with ratelimit.remembered() as counted:
            try:
                yield
            except SignInBusy:
                await run_in_threadpool(ratelimit.give_back, counted)
                raise
    finally:
        turns.give()


async def in_turn(request: Request) -> AsyncIterator[None]:
    async with _turn(_signing_in, _address(request)):
        yield


async def in_own_turn(request: Request) -> AsyncIterator[None]:
    async with _turn(_signed_in, _address(request)):
        yield


# In the `dependencies` of a route, so that it comes before the session is looked up.
InTurn = Depends(in_turn, scope="function")
InOwnTurn = Depends(in_own_turn, scope="function")
