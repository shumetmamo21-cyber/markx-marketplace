"""Search routes (blueprint D.8, F.7, AD-07).

`/search`              products for a query, with filters and sorting
`/search/home`         the home page: its rows, then all the other products (D-179)
`/search/shelves`      the rows alone: popular, newest, best prices (D-123)
`/search/suggest`      names as the buyer types
`/product-requests`    "can't find it? ask for it"
`/admin/search/...`    the zero-result report and the synonym tool
`/admin/product-requests/...`  what people asked for, and staff's answers (D-140)
`/seller/{seller_id}/wishes`   what of it staff released to shops
                       (`tune_search`)
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Path, Query, Request
from sqlalchemy import select

from markx.accounts.deps import (
    CurrentPrincipal,
    OptionalPrincipal,
    Principal,
    SellerContext,
    require_seller,
    require_staff,
)
from markx.accounts.permissions import SellerCapability, StaffCapability, staff_can
from markx.core import ratelimit, settings_store
from markx.core.brand import BRAND
from markx.core.errors import PermissionDenied
from markx.core.http import Db, client_ip
from markx.core.paging import more
from markx.core.schemas import Ok
from markx.search import requests, selectors, service, word_list
from markx.search.models import SearchSynonym
from markx.search.schemas import (
    AskedAnsweredOut,
    AskedAnswerIn,
    AskedCalledIn,
    AskedListOut,
    AskedOpenedOut,
    HomeOut,
    MeaningIn,
    MeaningOut,
    MeaningsOut,
    MeaningSwitchIn,
    ProductRequestIn,
    ProductRequestOut,
    ReleaseIn,
    SearchOut,
    ShelvesOut,
    SuggestionOut,
    SynonymIn,
    SynonymOut,
    WishOut,
    ZeroResultOut,
)

router = APIRouter(tags=["search"])
admin_router = APIRouter(prefix="/admin/search", tags=["admin: search"])
requests_router = APIRouter(prefix="/admin/product-requests", tags=["admin: requests"])
seller_router = APIRouter(prefix="/seller/{seller_id}", tags=["seller: wishes"])
SearchTuner = Annotated[Principal, Depends(require_staff(StaffCapability.TUNE_SEARCH))]

LangQuery = Annotated[str, Query(pattern="^(am|en)$")]
Slug = Annotated[str | None, Query(pattern=r"^[a-z0-9]+(-[a-z0-9]+)*$", max_length=60)]
# The buyer's place: a part of Addis Ababa, or another town (D-180).
ZoneQuery = Annotated[str | None, Query(pattern=r"^[a-z][a-z0-9_]*$", max_length=60)]
# PROVISIONAL (P-208-7): of one network address, behind which there may be many phones.
PRODUCT_REQUESTS_PER_HOUR = 100
# More than anything costs, and less than the database can hold: whoever types a
# longer number finds the same as with this one (D-136).
MOST_SANTIM = 10**15
# So many of "all the others" the home page shows at most (PROVISIONAL P-179-1); whoever wants to
# see more has "All products", with its filters.
MOST_OTHERS = 480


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
    zone: ZoneQuery = None,
    max_delivery_hours: Annotated[int | None, Query(ge=1, le=720)] = None,
    sort: Literal["relevance", "price", "freshness", "total", "newest"] = "relevance",
    limit: Annotated[int, Query(ge=1, le=50)] = 20,
    offset: Annotated[int, Query(ge=0, le=1000)] = 0,
    lang: LangQuery = "am",
    store: Slug = None,
) -> SearchOut:
    """Products, never listings (D.8). Prices in santim; the "from" price is
    the lowest in stock, with `condition` or `min_level` the lowest among the
    offers that have it. Every first page is logged with its result count.

    With `zone` (the buyer's place: a part of Addis Ababa or another town), what comes there
    stands before what does not (D-180), and `delivered` gives, for each result
    delivered there, the cheapest total to the door and the fastest promised
    delivery (C-03);
    `max_delivery_hours` keeps only products delivered there within that
    time, and `sort=total` orders by the total to the door. Both need
    `zone` (`zone_required` otherwise).

    `on_cards` gives, for each card, one offer's own price, shop and level,
    and the product's rating (D-123). That offer is the cheapest; with
    `zone`, the one that costs least brought to the door there, and
    `min_price`, `max_price` and `sort=price` go by its price. `sort=newest`
    puts first what a shop first offered last.

    With `store` (the end of a shop's address), only what that shop offers, at its own prices
    (D-193)."""
    # Throttled per network address (`search.requests_per_ip_per_minute`).
    _throttle(db, request, "search", "search.requests_per_ip_per_minute")
    return SearchOut.model_validate(
        selectors.search(
            db, q, language=lang, category=category, brand=brand, condition=condition,
            min_price=_price(min_price), max_price=_price(max_price), min_level=min_level,
            min_rating=min_rating, in_stock_only=in_stock, zone=zone,
            max_delivery_hours=max_delivery_hours, sort=sort, limit=limit, offset=offset,
            user_id=principal.user.id if principal else None, store=store,
        )
    )  # fmt: skip


@router.get("/search/shelves", response_model=ShelvesOut)
def home_shelves(
    db: Db, request: Request, lang: LangQuery = "am", once: bool = False
) -> ShelvesOut:
    """The home page's rows of products that can be ordered now (D-123):
    popular (most sold), newly added (first offered last) and the best prices
    (the lowest that a shop confirmed lately), at most twelve each. With `once`, while there
    are fewer than 36 of them, each product stands in one row only (D-169)."""
    # One request of the searching limit, as the home page's one search was.
    _throttle(db, request, "search", "search.requests_per_ip_per_minute")
    return ShelvesOut.model_validate(selectors.shelves(db, lang, once=once))


@router.get("/search/home", response_model=HomeOut)
def home_page(
    db: Db,
    request: Request,
    lang: LangQuery = "am",
    others: Annotated[int, Query(ge=0, le=MOST_OTHERS)] = 24,
    zone: ZoneQuery = None,
) -> HomeOut:
    """The home page (D-179): popular, newly added and best prices, twelve products each, then
    `others`, the first so many of all the other products. No product stands there twice. While
    fewer than 36 products can be ordered now, there is one group with all of them, `others`.
    With `zone`, what comes to that place stands first in each group (D-180)."""
    # One request of the searching limit, as the page's rows were.
    _throttle(db, request, "search", "search.requests_per_ip_per_minute")
    return HomeOut.model_validate(selectors.home(db, lang, others=others, zone=zone))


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
        user_id=principal.user.id if principal else None, ip=client_ip(request),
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


# -- the words that mean the same (D-169) ---------------------------------------------------

Code = Annotated[str, Path(pattern=r"^[a-z0-9]+(-[a-z0-9]+)*$", max_length=60)]


@admin_router.get("/words", response_model=MeaningsOut)
def list_words(
    staff: SearchTuner,
    db: Db,
    q: Annotated[str, Query(max_length=100)] = "",
    only: Literal["all", "staff", "off"] = "all",
    limit: Annotated[int, Query(ge=1, le=100)] = 25,
    offset: Annotated[int, Query(ge=0, le=5000)] = 0,
) -> MeaningsOut:
    """The words that the search takes for the same, with what staff wrote over them."""
    return MeaningsOut.model_validate(
        word_list.listed(db, q=q, only=only, limit=limit, offset=offset)
    )


@admin_router.post("/words", response_model=MeaningOut, status_code=201)
def add_words(body: MeaningIn, staff: SearchTuner, request: Request, db: Db) -> MeaningOut:
    return MeaningOut.model_validate(
        word_list.save(db, staff.actor(request), None, **body.model_dump())
    )


@admin_router.put("/words/{code}", response_model=MeaningOut)
def correct_words(
    code: Code, body: MeaningIn, staff: SearchTuner, request: Request, db: Db
) -> MeaningOut:
    return MeaningOut.model_validate(
        word_list.save(db, staff.actor(request), code, **body.model_dump())
    )


@admin_router.post("/words/{code}/switch", response_model=MeaningOut)
def switch_words(
    code: Code, body: MeaningSwitchIn, staff: SearchTuner, request: Request, db: Db
) -> MeaningOut:
    return MeaningOut.model_validate(
        word_list.switch(db, staff.actor(request), code, is_active=body.is_active)
    )


@admin_router.delete("/words/{code}", response_model=Ok)
def take_words_back(code: Code, staff: SearchTuner, request: Request, db: Db) -> Ok:
    """What staff wrote about it goes; what came with MarkX holds again."""
    word_list.take_back(db, staff.actor(request), code)
    return Ok()


# -- who asks for a product gets an answer (D-140) -----------------------------------------


def _reads_requests(principal: CurrentPrincipal) -> Principal:
    """Whoever keeps the catalogue or handles cases. Only the latter see how to reach a
    buyer (P-133-5, PROVISIONAL P-140-1)."""
    if not principal.is_staff_session or principal.staff is None:
        raise PermissionDenied("staff_only", f"This area is for {BRAND} staff.")
    role = principal.staff.role
    if not (
        staff_can(role, StaffCapability.CURATE_CATALOGUE)
        or staff_can(role, StaffCapability.HANDLE_CASES)
    ):
        raise PermissionDenied("permission_denied", "Your role does not allow this.")
    return principal


RequestReader = Annotated[Principal, Depends(_reads_requests)]
Caller = Annotated[Principal, Depends(require_staff(StaffCapability.HANDLE_CASES))]


@requests_router.get("", response_model=AskedListOut)
def asked_for(
    staff: RequestReader, db: Db, status: Literal["open", "to_call", "answered"] = "open"
) -> AskedListOut:
    """What people asked for when a search found nothing, the same words together."""
    sees = staff_can(staff.staff.role if staff.staff else "", StaffCapability.HANDLE_CASES)
    return AskedListOut.model_validate(
        {
            "sees_numbers": sees,
            **requests.how_many(db),
            **requests.groups(db, which=status),
            "released": requests.wishes(db),
        }
    )


@requests_router.post("/answer", response_model=AskedAnsweredOut)
def answer_asked(
    body: AskedAnswerIn, staff: RequestReader, request: Request, db: Db
) -> AskedAnsweredOut:
    answered = requests.answer(
        db, staff.actor(request), body.request_id, seen_until=body.seen_until, kind=body.answer,
        product=body.product, note=body.note,
    )  # fmt: skip
    return AskedAnsweredOut(answered=answered)


@requests_router.post("/{request_id}/open", response_model=AskedOpenedOut)
def open_asked(request_id: uuid.UUID, staff: Caller, request: Request, db: Db) -> AskedOpenedOut:
    """The number somebody left, and their words as they are. Who opened it is written
    down (D-133)."""
    return AskedOpenedOut.model_validate(requests.open_one(db, staff.actor(request), request_id))


@requests_router.post("/{request_id}/called", response_model=Ok)
def asked_called(
    request_id: uuid.UUID, staff: Caller, request: Request, db: Db,
    body: AskedCalledIn | None = None,
) -> Ok:  # fmt: skip
    """`answer`: what the page said that they were to hear. When another answer has come
    since, the call told them the old one, and they are to be called again (D-150)."""
    if body is not None:
        requests.same_answer(db, request_id, body.answer)
    requests.called(db, staff.actor(request), request_id)
    return Ok()


@requests_router.post("/{request_id}/release", response_model=Ok)
def release_wish(
    request_id: uuid.UUID, body: ReleaseIn, staff: RequestReader, request: Request, db: Db
) -> Ok:
    """Shops read these words, and how many asked. Nothing else."""
    requests.release(db, staff.actor(request), request_id, words=body.words)
    return Ok()


@requests_router.post("/wishes/{wish_id}/withdraw", response_model=Ok)
def withdraw_wish(wish_id: uuid.UUID, staff: RequestReader, request: Request, db: Db) -> Ok:
    requests.withdraw(db, staff.actor(request), wish_id)
    return Ok()


@seller_router.get("/wishes", response_model=list[WishOut])
def what_buyers_look_for(
    context: Annotated[SellerContext, Depends(require_seller(SellerCapability.MANAGE_OFFERS))],
    db: Db,
    limit: Annotated[int, more()] = requests.WISHES_SHOWN,
) -> list[WishOut]:
    """The wishes that staff released, as words and a number (D-140)."""
    return [WishOut(words=row["words"], asked=row["asked"]) for row in requests.wishes(db, limit)]
