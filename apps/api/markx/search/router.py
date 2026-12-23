"""Search routes (blueprint D.8, F.7, AD-07).

`/search`              products for a query, with filters and sorting
`/search/shelves`      the home page's rows: popular, newest, best prices (D-123)
`/search/suggest`      names as the buyer types
`/product-requests`    "can't find it? ask for it"
`/admin/search/...`    the zero-result report and the synonym tool
                       (`tune_search`)
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy import select

from markx.accounts.deps import OptionalPrincipal, Principal, require_staff
from markx.accounts.permissions import StaffCapability
from markx.core import ratelimit, settings_store
from markx.core.http import Db, client_ip
from markx.core.schemas import Ok
from markx.search import selectors, service
from markx.search.models import SearchSynonym
from markx.search.schemas import (
    ProductRequestIn,
    ProductRequestOut,
    SearchOut,
    ShelvesOut,
    SuggestionOut,
    SynonymIn,
    SynonymOut,
    ZeroResultOut,
)

router = APIRouter(tags=["search"])
admin_router = APIRouter(prefix="/admin/search", tags=["admin: search"])
SearchTuner = Annotated[Principal, Depends(require_staff(StaffCapability.TUNE_SEARCH))]

LangQuery = Annotated[str, Query(pattern="^(am|en)$")]
Slug = Annotated[str | None, Query(pattern=r"^[a-z0-9]+(-[a-z0-9]+)*$", max_length=60)]
PRODUCT_REQUESTS_PER_HOUR = 10
# More than anything costs, and less than the database can hold: whoever types a
# longer number finds the same as with this one (D-136).
MOST_SANTIM = 10**15


def _price(santim: int | None) -> int | None:
    return None if santim is None else min(santim, MOST_SANTIM)


def _throttle(db: Db, request: Request, kind: str, setting: str) -> None:
    """Throttle searching per network address (blueprint H.2; D-059). Every
    first page is logged (D.8), so this also bounds what one address can
    write to the query log and the zero-result report. Counted before the
    search runs, in its own transaction, so a refused search costs one
    counter update and nothing else."""
    ratelimit.hit(
        f"{kind}:ip:{client_ip(request) or 'unknown'}",
        settings_store.get_int(db, setting),
        timedelta(minutes=1),
    )


@router.get("/search", response_model=SearchOut)
def search_products(
    principal: OptionalPrincipal,
    db: Db,
    request: Request,
    q: Annotated[str, Query(max_length=200)] = "",
    category: Slug = None,
    brand: Slug = None,
    condition: Annotated[str | None, Query(pattern=r"^[a-z_]{2,30}$")] = None,
    min_price: Annotated[int | None, Query(ge=0)] = None,
    max_price: Annotated[int | None, Query(ge=0)] = None,
    min_level: Annotated[int | None, Query(ge=0, le=3)] = None,
    min_rating: Annotated[int | None, Query(ge=1, le=5)] = None,
    in_stock: bool = False,
    zone: Annotated[str | None, Query(pattern=r"^[a-z][a-z0-9_]*$", max_length=40)] = None,
    max_delivery_hours: Annotated[int | None, Query(ge=1, le=720)] = None,
    sort: Literal["relevance", "price", "freshness", "total", "newest"] = "relevance",
    limit: Annotated[int, Query(ge=1, le=50)] = 20,
    offset: Annotated[int, Query(ge=0, le=1000)] = 0,
    lang: LangQuery = "am",
) -> SearchOut:
    """Products, never listings (D.8). Prices in santim; the "from" price is
    the lowest in stock, with `condition` or `min_level` the lowest among the
    offers that have it. Every first page is logged with its result count.

    With `zone` (a delivery zone's code), `delivered` gives, for each result
    delivered there, the cheapest total to the door and the fastest promised
    delivery (C-03);
    `max_delivery_hours` keeps only products delivered there within that
    time, and `sort=total` orders by the total to the door. Both need
    `zone` (`zone_required` otherwise).

    `on_cards` gives, for each card, one offer's own price, shop and level,
    and the product's rating (D-123). That offer is the cheapest; with
    `zone`, the one that costs least brought to the door there, and
    `min_price`, `max_price` and `sort=price` go by its price. `sort=newest`
    puts first what a shop first offered last."""
    # Throttled per network address (`search.requests_per_ip_per_minute`).
    _throttle(db, request, "search", "search.requests_per_ip_per_minute")
    return SearchOut.model_validate(
        selectors.search(
            db, q, language=lang, category=category, brand=brand, condition=condition,
            min_price=_price(min_price), max_price=_price(max_price), min_level=min_level,
            min_rating=min_rating, in_stock_only=in_stock, zone=zone,
            max_delivery_hours=max_delivery_hours, sort=sort, limit=limit, offset=offset,
            user_id=principal.user.id if principal else None,
        )
    )  # fmt: skip


@router.get("/search/shelves", response_model=ShelvesOut)
def home_shelves(db: Db, request: Request, lang: LangQuery = "am") -> ShelvesOut:
    """The home page's rows of products that can be ordered now (D-123):
    popular (most sold), newly added (first offered last) and the best prices
    (the lowest that a shop confirmed lately), at most twelve each."""
    # One request of the searching limit, as the home page's one search was.
    _throttle(db, request, "search", "search.requests_per_ip_per_minute")
    return ShelvesOut.model_validate(selectors.shelves(db, lang))


@router.get("/search/suggest", response_model=list[SuggestionOut])
def suggest_products(
    db: Db,
    request: Request,
    q: Annotated[str, Query(max_length=200)] = "",
    lang: LangQuery = "am",
) -> list[SuggestionOut]:
    # Throttled per network address (`search.suggestions_per_ip_per_minute`).
    _throttle(db, request, "suggest", "search.suggestions_per_ip_per_minute")
    return [SuggestionOut.model_validate(row) for row in selectors.suggest(db, q, language=lang)]


@router.post("/product-requests", response_model=ProductRequestOut, status_code=201)
def request_a_product(
    body: ProductRequestIn, principal: OptionalPrincipal, request: Request, db: Db
) -> ProductRequestOut:
    ratelimit.hit(
        f"product_request:ip:{client_ip(request) or 'unknown'}",
        PRODUCT_REQUESTS_PER_HOUR,
        timedelta(hours=1),
    )
    created = service.request_product(
        db, query=body.query, note=body.note, contact_phone=body.contact_phone,
        user_id=principal.user.id if principal else None,
    )  # fmt: skip
    return ProductRequestOut.model_validate(created)


@admin_router.get("/zero-results", response_model=list[ZeroResultOut])
def zero_results(
    staff: SearchTuner,
    db: Db,
    days: Annotated[int, Query(ge=1, le=90)] = 7,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> list[ZeroResultOut]:
    """Searches that found nothing, most frequent first (AD-07)."""
    since = datetime.now(UTC) - timedelta(days=days)
    return [
        ZeroResultOut.model_validate(row)
        for row in selectors.zero_result_queries(db, since=since, limit=limit)
    ]


@admin_router.get("/synonyms", response_model=list[SynonymOut])
def list_synonyms(staff: SearchTuner, db: Db) -> list[SynonymOut]:
    return [
        SynonymOut.model_validate(row)
        for row in db.scalars(select(SearchSynonym).order_by(SearchSynonym.term_normalized))
    ]


@admin_router.post("/synonyms", response_model=SynonymOut, status_code=201)
def add_synonym(body: SynonymIn, staff: SearchTuner, request: Request, db: Db) -> SynonymOut:
    return SynonymOut.model_validate(
        service.add_synonym(db, staff.actor(request), term=body.term, expansion=body.expansion)
    )


@admin_router.delete("/synonyms/{synonym_id}", response_model=Ok)
def remove_synonym(synonym_id: uuid.UUID, staff: SearchTuner, request: Request, db: Db) -> Ok:
    service.remove_synonym(db, staff.actor(request), synonym_id)
    return Ok()
