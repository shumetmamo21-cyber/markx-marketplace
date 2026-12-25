"""One very large photo at a time (D-156).

A paper of a shop may arrive as a phone's own camera writes it, up to 65 MB. The framework
puts such a file into /tmp before any route sees it, and on a server /tmp is the container's
memory. So this process begins to read the next one only when the one before it is done; it
waits on nginx's disk meanwhile, and whoever sends it over a slow network keeps nobody else
waiting. Every other request passes by.
"""

from __future__ import annotations

import asyncio
import re
from typing import Final

from starlette.types import ASGIApp, Receive, Scope, Send

# Every other upload is smaller: nginx refuses more than 21 MB on their addresses.
LARGE_BYTES: Final = 21_000_000
AT_ONCE: Final = 1
WAIT_SECONDS = 40.0
_PAPERS = re.compile(r"/api/v1/seller/[^/]+/documents")


def is_large(scope: Scope) -> bool:
    """A paper above `LARGE_BYTES`, or one that does not say how large it is."""
    if scope["type"] != "http" or scope["method"] != "POST":
        return False
    if not _PAPERS.fullmatch(scope["path"]):
        return False
    said = dict(scope["headers"]).get(b"content-length", b"")
    return not said.isdigit() or int(said) > LARGE_BYTES


class LargeUploadsInTurn:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app
        self._turn: tuple[asyncio.AbstractEventLoop, asyncio.Semaphore] | None = None

    def _semaphore(self) -> asyncio.Semaphore:
        loop = asyncio.get_running_loop()
        if self._turn is None or self._turn[0] is not loop:
            self._turn = (loop, asyncio.Semaphore(AT_ONCE))
        return self._turn[1]

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if not is_large(scope):
            await self.app(scope, receive, send)
            return
        turn = self._semaphore()
        try:
            await asyncio.wait_for(turn.acquire(), WAIT_SECONDS)
        except TimeoutError:
            from markx.core.http import json_error  # which installs this

            # The words of `core.images`, for a file that waited too long for its turn.
            busy = json_error(
                503,
                "pictures_busy",
                "Many photos are being sent right now. Please send yours again in a moment.",
            )
            await busy(scope, receive, send)
            return
        try:
            await self.app(scope, receive, send)
        finally:
            turn.release()
