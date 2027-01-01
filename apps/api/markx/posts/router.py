"""The page of a shop's own posts, the field for a pasted post, and the staff's look at two shops with
the same channel (D-210)."""

from __future__ import annotations

import uuid
from dataclasses import asdict
from datetime import timedelta
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query, Request, Response

from markx.accounts import telegram_link
from markx.accounts.deps import (
    CurrentPrincipal,
    Principal,
    SellerContext,
    require_seller,
    require_staff,
)
from markx.accounts.permissions import SellerCapability, StaffCapability
from markx.core import ratelimit
from markx.core.http import Db
from markx.core.schemas import Ok
from markx.posts import arriving, channels, drafts
from markx.posts.reading import read
from markx.posts.schemas import (
    ChannelDecisionIn,
    ChannelOut,
    DraftChangeIn,
    ForAllIn,
    ForAllOut,
    PastedIn,
    PastedOut,
    PostDraftOut,
    PostDraftsOut,
    PutUpIn,
    PutUpOut,
    ThrowAwayIn,
)
from markx.search import vocabulary

router = APIRouter(prefix="/seller/{seller_id}/posts", tags=["seller posts"])
photo_router = APIRouter(tags=["seller posts"])
admin_router = APIRouter(prefix="/admin/brought-channels", tags=["admin"])

Brings = Annotated[SellerContext, Depends(require_seller(SellerCapability.MANAGE_OFFERS))]
ListingModerator = Annotated[Principal, Depends(require_staff(StaffCapability.MODERATE_LISTINGS))]

# PROVISIONAL (P-210-7): texts that a shop may paste in an hour.
PASTED_PER_HOUR = 300


@router.get("", response_model=PostDraftsOut)
def list_drafts(
    context: Brings,
    db: Db,
    only: Annotated[Literal["need", "ready"] | None, Query()] = None,
    offset: Annotated[int, Query(ge=0, le=1000)] = 0,
) -> PostDraftsOut:
    found = drafts.page(db, context.seller.id, context.member.user_id, only=only, offset=offset)
    bot = telegram_link.bot_username() if telegram_link.linking_available() else None
    return PostDraftsOut.model_validate({**found, "bot": bot})


@router.put("/for-all", response_model=ForAllOut)
def say_for_all(body: ForAllIn, context: Brings, request: Request, db: Db) -> ForAllOut:
    """How many pieces, new or used, how they are brought; and once that the posts are the shop's own."""
    said = drafts.set_terms(
        db, context.principal.actor(request), context.seller.id, drafts.ForAll(**body.model_dump())
    )
    return ForAllOut.model_validate(asdict(said))


@router.post("/put-up", response_model=PutUpOut)
def put_up(body: PutUpIn, context: Brings, request: Request, db: Db) -> PutUpOut:
    return PutUpOut.model_validate(
        drafts.put_up(db, context.principal.actor(request), context.seller, body.ids)
    )


@router.post("/throw-away", response_model=Ok)
def throw_away(body: ThrowAwayIn, context: Brings, db: Db) -> Ok:
    drafts.throw_away(db, context.seller.id, body.ids)
    return Ok()


@router.post("/read", response_model=PastedOut)
def read_pasted(body: PastedIn, context: Brings, db: Db) -> PastedOut:
    """What MarkX can read in the text of a post, for the form. Nothing of it is kept."""
    ratelimit.hit(f"posts-read:{context.seller.id}", PASTED_PER_HOUR, timedelta(hours=1))
    said = arriving.as_json(read(body.text, vocabulary.current(db)))
    categories = drafts.category_ids(db)
    return PastedOut.model_validate(
        {
            **{key: value for key, value in said.items() if key != "category"},
            "category_id": categories.get(str(said["category"])),
            "categories": [categories[one] for one in said["categories"] if one in categories],
        }
    )


@router.patch("/{post_id}", response_model=PostDraftOut)
def change_draft(post_id: uuid.UUID, body: DraftChangeIn, context: Brings, db: Db) -> PostDraftOut:
    drafts.change(db, context.seller.id, post_id, body.model_dump(exclude_unset=True))
    return PostDraftOut.model_validate(
        drafts.one_draft(db, context.seller.id, context.member.user_id, post_id)
    )


@router.post("/{post_id}/photos/{photo_id}/again", response_model=PostDraftOut)
def fetch_photo_again(
    post_id: uuid.UUID, photo_id: uuid.UUID, context: Brings, db: Db
) -> PostDraftOut:
    drafts.photo_again(db, context.seller.id, post_id, photo_id)
    return PostDraftOut.model_validate(
        drafts.one_draft(db, context.seller.id, context.member.user_id, post_id)
    )


@router.delete("/{post_id}/photos/{photo_id}", response_model=PostDraftOut)
def leave_out_photo(
    post_id: uuid.UUID, photo_id: uuid.UUID, context: Brings, db: Db
) -> PostDraftOut:
    drafts.leave_out_photo(db, context.seller.id, post_id, photo_id)
    return PostDraftOut.model_validate(
        drafts.one_draft(db, context.seller.id, context.member.user_id, post_id)
    )


@photo_router.get("/brought-photos/{photo_id}")
def read_brought_photo(
    photo_id: uuid.UUID,
    principal: CurrentPrincipal,
    db: Db,
    expires: Annotated[int, Query(ge=0)],
    signature: Annotated[str, Query(min_length=20, max_length=64)],
) -> Response:
    """A photo of a draft, small. The link alone is not enough: the same person must be signed in, and
    still be of the shop."""
    data = drafts.open_photo(db, principal.user.id, photo_id, expires=expires, signature=signature)
    return Response(
        content=data, media_type="image/webp",
        headers={"Cache-Control": "private, max-age=3600", "X-Content-Type-Options": "nosniff"},
    )  # fmt: skip


@admin_router.get("", response_model=list[ChannelOut])
def list_channels(staff: ListingModerator, db: Db) -> list[ChannelOut]:
    """Channels whose posts two shops bring: whose goods and photos are they?"""
    return [ChannelOut.model_validate(one) for one in channels.for_staff(db)]


@admin_router.post("/{channel_id}/{seller_id}", response_model=list[ChannelOut])
def decide_channel(
    channel_id: int, seller_id: uuid.UUID, body: ChannelDecisionIn, staff: ListingModerator,
    request: Request, db: Db,
) -> list[ChannelOut]:  # fmt: skip
    channels.decide(
        db, staff.actor(request), channel_id, seller_id, allow=body.allow, note=body.note
    )
    return list_channels(staff, db)
