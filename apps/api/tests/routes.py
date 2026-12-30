"""Every route that MarkX serves, for tests that hold a rule for all of them."""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

from fastapi.dependencies.models import Dependant
from fastapi.routing import APIRoute

from markx.main import app

READS = {"GET", "HEAD", "OPTIONS"}


def writing_routes() -> Iterator[tuple[str, Dependant]]:
    """ "POST /seller/{seller_id}/close" and what the route depends on."""
    for route in app.routes:
        # FastAPI keeps what an included router serves in the router itself.
        inside: Any = getattr(route, "effective_route_contexts", None)
        for one in inside() if inside is not None else [route]:
            if isinstance(one, APIRoute) or inside is not None:
                for method in set(one.methods or ()) - READS:
                    yield f"{method} {one.path.removeprefix('/api/v1')}", one.dependant


def depends_on(dependant: Dependant) -> Iterator[Any]:
    """Every function that is asked before the route, also by another one."""
    for one in dependant.dependencies:
        yield one.call
        yield from depends_on(one)
