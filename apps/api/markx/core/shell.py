"""Where the site is open: in a browser, inside Telegram, or in its own app (D-202, D-204).

Telegram and Google Play have rules of their own for digital goods: there they may be sold only for
Telegram's Stars and through Google's own payment. MarkX sells them on the site alone, so inside the
other two no list shows one, none goes into the cart and none is ordered or paid for.

A page says where it is open with a cookie (`apps/web/src/lib/shell.ts`), and where it asks without
cookies for something that is the same for everybody, with a header. Neither is a proof, and nothing
rests on it but this: whoever takes it away sees the site as every browser shows it.
"""

from __future__ import annotations

from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar

from sqlalchemy import ColumnElement, true
from starlette.types import ASGIApp, Receive, Scope, Send

from markx.core.cookies import name_of

HEADER = b"x-markx-shell"
_in_a_shell: ContextVar[bool] = ContextVar("in_a_shell", default=False)


def _says_so(headers: Iterable[tuple[bytes, bytes]]) -> bool:
    names = {f"{name_of('shell')}=".encode(), f"{name_of('in_tg')}=".encode()}
    for name, value in headers:
        if name == HEADER:
            return True
        if name == b"cookie":
            parts = [part.strip() for part in value.split(b";")]
            if any(part.startswith(tuple(names)) and not part.endswith(b"=") for part in parts):
                return True
    return False


class WhereItIsOpen:
    """Every request knows it, down to the last query."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        token = _in_a_shell.set(_says_so(scope["headers"]))
        try:
            await self.app(scope, receive, send)
        finally:
            _in_a_shell.reset(token)


@contextmanager
def as_in_telegram() -> Iterator[None]:
    """For what the server writes for Telegram, wherever it is asked for it (D-207)."""
    token = _in_a_shell.set(True)
    try:
        yield
    finally:
        _in_a_shell.reset(token)


def sells_digital() -> bool:
    return not _in_a_shell.get()


def only_sold_here(is_digital: ColumnElement[bool]) -> ColumnElement[bool]:
    """For a list that buyers see: everything on the site, nothing digital anywhere else."""
    return true() if sells_digital() else ~is_digital
