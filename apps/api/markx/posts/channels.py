"""Whose posts a shop brings (D-210).

Telegram says with each post in which channel it stood first, and nobody can write another name there. It
does not say whose channel that is. So when two shops bring posts of the same channel, one of them may
be using the other's goods and photos: staff look at both, and nothing more of that channel goes on sale
before they have decided about each.
"""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session, aliased

from markx.audit.service import Actor, record_by
from markx.catalog.models import Product
from markx.core.errors import NotFound
from markx.posts.models import BroughtChannel, BroughtPost, ChannelState, PostState
from markx.sellers.models import Seller, SellerStatus, Store


def _turn(db: Session, channel_id: int) -> None:
    """Two shops that bring the same channel at the same moment see each other."""
    db.execute(
        select(func.pg_advisory_xact_lock(func.hashtextextended(f"channel:{channel_id}", 210)))
    )


def brings(
    db: Session, seller_id: uuid.UUID, channel_id: int, title: str | None, name: str | None, *,
    hidden: bool = False,
) -> BroughtChannel:  # fmt: skip
    """`hidden`: Telegram did not say the channel, a photo did. Then the shop that brought it waits, and
    nobody else: it may be a picture that many shops have from the same supplier."""
    _turn(db, channel_id)
    rows = db.scalars(
        select(BroughtChannel)
        .join(Seller, Seller.id == BroughtChannel.seller_id)
        .where(BroughtChannel.channel_id == channel_id)
        .where((Seller.status != SellerStatus.CLOSED) | (BroughtChannel.seller_id == seller_id))
        .with_for_update(of=BroughtChannel)
    ).all()
    mine = next((row for row in rows if row.seller_id == seller_id), None)
    if mine is not None:
        mine.title, mine.name = title or mine.title, name or mine.name
        return mine
    before = next((row for row in rows if row.title or row.name), None)
    if before is not None:
        title, name = title or before.title, name or before.name
    mine = BroughtChannel(channel_id=channel_id, seller_id=seller_id, title=title or "", name=name)
    db.add(mine)
    if rows:
        for row in (mine, *(() if hidden else rows)):
            # What staff have decided about a shop holds; the new one is looked at, also where the one
            # before it was refused.
            if row.state not in (ChannelState.ALLOWED, ChannelState.REFUSED):
                row.state, row.held_at = ChannelState.HELD.value, func.now()
    db.flush()
    return mine


def stopped(db: Session, seller_id: uuid.UUID) -> dict[int, BroughtChannel]:
    """The channels of a shop from which nothing goes on sale now."""
    return {
        row.channel_id: row
        for row in db.scalars(
            select(BroughtChannel).where(
                BroughtChannel.seller_id == seller_id,
                BroughtChannel.state.in_([ChannelState.HELD, ChannelState.REFUSED]),
            )
        )
    }


def for_staff(db: Session) -> list[dict[str, Any]]:
    """Every channel with a shop that waits, and all shops that bring posts of it."""
    waiting = aliased(BroughtChannel)
    rows = db.execute(
        select(BroughtChannel, Store.name, Store.slug, Seller.created_at)
        .join(Seller, Seller.id == BroughtChannel.seller_id)
        .outerjoin(Store, Store.seller_id == Seller.id)
        .where(
            select(waiting.id)
            .where(
                waiting.channel_id == BroughtChannel.channel_id, waiting.state == ChannelState.HELD
            )
            .exists()
        )
        .order_by(BroughtChannel.channel_id, BroughtChannel.created_at)
    ).all()
    counts = {
        (seller_id, channel_id): (drafts, listed)
        for seller_id, channel_id, drafts, listed in db.execute(
            select(
                BroughtPost.seller_id, BroughtPost.channel_id,
                func.count().filter(BroughtPost.state != PostState.LISTED),
                func.count(Product.id),
            )
            .outerjoin(Product, Product.id == BroughtPost.product_id)
            .where(BroughtPost.channel_id.in_({row.channel_id for row, *_ in rows}))
            .group_by(BroughtPost.seller_id, BroughtPost.channel_id)
        )
    }  # fmt: skip
    found: dict[int, dict[str, Any]] = {}
    for row, shop, slug, since in rows:
        channel = found.setdefault(
            row.channel_id,
            {"channel_id": str(row.channel_id), "title": row.title, "name": row.name, "shops": []},
        )
        drafts, listed = counts.get((row.seller_id, row.channel_id), (0, 0))
        channel["shops"].append(
            {
                "seller_id": row.seller_id, "shop": shop or "", "slug": slug, "state": row.state,
                "shop_since": since, "brought_at": row.created_at, "drafts": drafts, "listed": listed,
            }
        )  # fmt: skip
    return list(found.values())


def decide(
    db: Session, actor: Actor, channel_id: int, seller_id: uuid.UUID, *, allow: bool, note: str
) -> None:
    _turn(db, channel_id)
    row = db.scalar(
        select(BroughtChannel)
        .where(BroughtChannel.channel_id == channel_id, BroughtChannel.seller_id == seller_id)
        .with_for_update()
    )
    if row is None:
        raise NotFound("channel_not_found", "That channel was not found.")
    was = row.state
    row.state = (ChannelState.ALLOWED if allow else ChannelState.REFUSED).value
    row.decided_at, row.decided_by = func.now(), actor.user_id
    # Its drafts waited for this, and the days that a draft is kept begin now (`drafts.prune`).
    db.execute(
        update(BroughtPost)
        .where(BroughtPost.seller_id == seller_id, BroughtPost.channel_id == channel_id)
        .values(touched_at=func.now())
    )
    db.flush()
    record_by(
        db, actor, "brought_channel.decide", "seller", seller_id,
        before={"state": was}, after={"state": row.state, "channel_id": str(channel_id), "note": note},
    )  # fmt: skip
