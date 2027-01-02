"""Posts that somebody of a shop passes on to the bot (D-210).

**While Telegram waits, a message is only written down.** An album is several messages with the same
`media_group_id`, its words stand under one of them, and Telegram says nowhere that it was the last one
(core.telegram.org/bots/api, `Message`). So the worker looks: once nobody has sent more for some seconds,
it puts each album together, reads it (`reading.py`) and gives one answer for all.

Whoever has no shop, or may not put up its goods, is told so at once, and not with each of a hundred
messages.
"""

from __future__ import annotations

import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from functools import partial
from typing import Any

from sqlalchemy import delete, false, func, or_, select, true
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from markx.accounts.models import User, UserStatus
from markx.accounts.permissions import SellerCapability, seller_can
from markx.catalog.models import Product, ProductStatus
from markx.core import ratelimit, settings_store
from markx.core.errors import RateLimited
from markx.core.security import keyed_hash
from markx.notifications import service as notifications
from markx.notifications.post_texts import BROUGHT
from markx.posts import channels
from markx.posts.models import (
    BroughtChannel,
    BroughtFor,
    BroughtMessage,
    BroughtPhoto,
    BroughtPost,
    ChannelState,
    PostState,
)
from markx.posts.reading import TEXT_MAX, Ask, Read, frame, read, words_ref
from markx.search import vocabulary
from markx.sellers.models import Seller, SellerMember, SellerStatus, Store

# PROVISIONAL (P-210-1): so long after the last message nothing more is coming. Telegram hands over a
# hundred messages within a few seconds.
QUIET = timedelta(seconds=8)
# Somebody who goes on and on gets an answer all the same.
AT_THE_LATEST = timedelta(minutes=5)
# PROVISIONAL (P-210-2): messages with a post that one Telegram account may send in an hour: two
# hundred posts with ten photos each.
MESSAGES_PER_HOUR = 2_000
# PROVISIONAL (P-210-3): drafts of one shop at the same time.
MOST_DRAFTS = 500
# For which shop somebody brings posts holds so long.
CHOICE_HOLDS = timedelta(hours=1)
# Whoever cannot bring posts is told so once in this time.
SAID_AGAIN_AFTER = timedelta(minutes=10)
# Messages that nobody said a shop for.
WAIT_AT_MOST = timedelta(days=1)


def is_post(message: dict[str, Any]) -> bool:
    """A photo, or anything that was posted or sent somewhere else before. Words that somebody types are
    no post."""
    if isinstance(message.get("reply_to_message"), dict):
        return False
    if _photo(message) is not None:
        return True
    return isinstance(message.get("forward_origin"), dict) and bool(
        _words(message) or _video(message)
    )


def _words(message: dict[str, Any]) -> str:
    words = message.get("text") or message.get("caption")
    return words[:TEXT_MAX] if isinstance(words, str) else ""


def _video(message: dict[str, Any]) -> bool:
    return any(isinstance(message.get(kind), dict) for kind in ("video", "animation"))


def _photo(message: dict[str, Any]) -> dict[str, Any] | None:
    """The largest size of the photo that the bot may fetch, or a picture that was sent as a file."""
    sizes = message.get("photo")
    if isinstance(sizes, list):
        fit = [
            one for one in sizes if isinstance(one, dict) and isinstance(one.get("file_id"), str)
        ]
        return max(fit, key=lambda one: int(one.get("width") or 0), default=None)
    file = message.get("document")
    if (
        isinstance(file, dict)
        and str(file.get("mime_type") or "") in ("image/jpeg", "image/png", "image/webp")
        and isinstance(file.get("file_id"), str)
    ):
        return file
    return None


def _number(value: Any) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def _where_posted(message: dict[str, Any]) -> dict[str, Any]:
    """The channel, as Telegram says it. Of a person whose message was passed on nothing is kept."""
    origin = message.get("forward_origin")
    chat = origin.get("chat") if isinstance(origin, dict) else None
    if (
        not isinstance(origin, dict)
        or origin.get("type") != "channel"
        or not isinstance(chat, dict)
    ):
        return {}
    name = chat.get("username")
    return {
        "channel_id": _number(chat.get("id")),
        "channel_title": str(chat.get("title") or "")[:255],
        "channel_name": name[:64] if isinstance(name, str) else None,
        "channel_message_id": _number(origin.get("message_id")),
    }


def may_bring(db: Session, user: User) -> tuple[list[Seller], bool]:
    """The shops whose goods this person may put up, and whether there is any shop at all."""
    rows = db.execute(
        select(SellerMember.role, Seller)
        .join(Seller, Seller.id == SellerMember.seller_id)
        .where(
            SellerMember.user_id == user.id, SellerMember.is_active,
            Seller.status != SellerStatus.CLOSED,
        )
        .order_by(Seller.id)
    ).all()  # fmt: skip
    return [
        seller for role, seller in rows if seller_can(role, SellerCapability.MANAGE_OFFERS)
    ], bool(rows)


def too_many(sender_id: int) -> bool:
    ref = keyed_hash("telegram-ref", str(sender_id)).hex()[:32]
    try:
        ratelimit.hit(f"telegram:posts:tg:{ref}", MESSAGES_PER_HOUR, timedelta(hours=1))
    except RateLimited:
        return True
    return False


def say_once(sender_id: int, what: str) -> bool:
    """Whether it is time to say it: a hundred posts get one answer."""
    ref = keyed_hash("telegram-ref", str(sender_id)).hex()[:32]
    try:
        ratelimit.hit(f"telegram:posts:{what}:{ref}", 1, SAID_AGAIN_AFTER)
    except RateLimited:
        return False
    return True


def write_down(db: Session, message: dict[str, Any], sender_id: int) -> None:
    message_id = _number(message.get("message_id"))
    if message_id is None:
        return
    photo = _photo(message) or {}
    album = message.get("media_group_id")
    db.execute(
        insert(BroughtMessage)
        .values(
            telegram_id=sender_id, message_id=message_id,
            album=album[:64] if isinstance(album, str) else None,
            words=_words(message) or None,
            file_id=photo.get("file_id"), file_ref=photo.get("file_unique_id"),
            file_bytes=_number(photo.get("file_size")), **_where_posted(message),
        )
        .on_conflict_do_nothing(constraint="uq_brought_messages_message")
    )  # fmt: skip


def names_of(db: Session, ids: list[uuid.UUID]) -> list[tuple[uuid.UUID, str]]:
    return [
        (seller_id, name)
        for seller_id, name in db.execute(
            select(Store.seller_id, Store.name).where(Store.seller_id.in_(ids)).order_by(Store.name)
        )
    ]


# -- of several shops -------------------------------------------------------------------------------


def chosen(db: Session, user_id: uuid.UUID, now: datetime) -> tuple[uuid.UUID | None, bool]:
    """The shop that was named within the last hour; and whether the question has been put already."""
    row = db.get(BroughtFor, user_id)
    if row is None or row.at < now - CHOICE_HOLDS:
        return None, False
    return row.seller_id, True


def choose(db: Session, user_id: uuid.UUID, seller_id: uuid.UUID | None) -> None:
    values = {"seller_id": seller_id, "at": func.clock_timestamp()}
    db.execute(
        insert(BroughtFor)
        .values(user_id=user_id, **values)
        .on_conflict_do_update(index_elements=[BroughtFor.user_id], set_=values)
    )


# -- the worker puts them together --------------------------------------------------------------------


def sort_out(db: Session, now: datetime) -> int:
    """The scheduled `posts.sort_out` job: somebody who has sent nothing more for some seconds. One person
    at a time, each in a transaction of its own (`in_pieces`): no shop is held while the posts of another
    one are read. Returns how many people got their posts. Whoever has not said yet for which shop they
    are stands in nobody's way."""
    db.execute(delete(BroughtMessage).where(BroughtMessage.created_at < now - WAIT_AT_MOST))
    last, first = func.max(BroughtMessage.created_at), func.min(BroughtMessage.created_at)
    for telegram_id in db.scalars(
        select(BroughtMessage.telegram_id)
        .group_by(BroughtMessage.telegram_id)
        .having(or_(last < now - QUIET, first < now - AT_THE_LATEST))
        .order_by(first)
    ).all():
        if _sort_out_of(db, telegram_id, now):
            return 1
    return 0


def _sort_out_of(db: Session, telegram_id: int, now: datetime) -> int:
    user = db.scalar(select(User).where(User.telegram_id == telegram_id))
    of_them = BroughtMessage.telegram_id == telegram_id
    shops = may_bring(db, user)[0] if user and user.status == UserStatus.ACTIVE else []
    if user is None or not shops:
        db.execute(delete(BroughtMessage).where(of_them))
        return 1
    if len(shops) == 1:
        seller = shops[0]
    else:
        seller_id, _ = chosen(db, user.id, now)
        named = next((shop for shop in shops if shop.id == seller_id), None)
        if named is None:
            return 0  # the question is open
        seller = named
    rows = list(
        db.scalars(select(BroughtMessage).where(of_them).order_by(BroughtMessage.message_id))
    )
    counted = _as_posts(db, seller, user, rows)
    db.execute(delete(BroughtMessage).where(BroughtMessage.id.in_([row.id for row in rows])))
    # Whoever has several shops reads for which one they were taken: the choice holds for an hour.
    of_shop = {"shop": dict(names_of(db, [seller.id])).get(seller.id, "")} if len(shops) > 1 else {}
    notifications.notify(db, user.id, BROUGHT, {"seller_id": str(seller.id), **of_shop, **counted})
    return 1


def _as_posts(
    db: Session, seller: Seller, user: User, rows: list[BroughtMessage]
) -> dict[str, int]:
    db.execute(select(Seller.id).where(Seller.id == seller.id).with_for_update(key_share=True))
    albums: dict[str, list[BroughtMessage]] = {}
    for row in rows:
        albums.setdefault(row.album or f"-{row.message_id}", []).append(row)
    mine = BroughtPost.seller_id == seller.id
    there = db.scalar(select(func.count()).where(mine, BroughtPost.state != PostState.LISTED)) or 0
    before = db.scalars(
        select(BroughtPost.words)
        .where(mine, BroughtPost.words != "")
        .order_by(BroughtPost.created_at.desc())
        .limit(40)
    )
    texts = [_text_of(album) for album in albums.values()]
    words = vocabulary.current(db)
    own = frame([*texts, *before], words)
    most_photos = settings_store.get_int(db, "images.max_catalogue_per_product")
    counted = dict.fromkeys(("drafts", "ready", "need", "again", "no_goods", "left"), 0)
    for album, text in zip(albums.values(), texts, strict=True):
        reads = partial(read, text, words, own)
        if _is_a_late_piece(db, seller.id, album, text, reads, most_photos):
            counted["again"] += 1
            continue
        if _is_there_already(db, seller.id, album, text):
            counted["again"] += 1
            continue
        said = read(text, words, own)
        photos = {row.file_ref or row.file_id: row for row in album if row.file_id}
        if Ask.NO_GOODS in said.asks and (text or not photos):
            counted["no_goods"] += 1
            continue
        if there >= MOST_DRAFTS:
            counted["left"] += 1
            continue
        there += 1
        first = album[0]
        channel = _channel_of(db, seller.id, album)
        post = BroughtPost(
            seller_id=seller.id, user_id=user.id, channel_id=channel.channel_id if channel else None,
            album=first.album,
            # Of another channel than the one it is taken for they would say nothing.
            message_ids=[
                row.channel_message_id
                for row in album
                if row.channel_message_id and channel and row.channel_id == channel.channel_id
            ],
            file_refs=[row.file_ref for row in album if row.file_ref],
            words=text, read=as_json(said),
        )  # fmt: skip
        db.add(post)
        db.flush()
        for position, row in enumerate(list(photos.values())[:most_photos]):
            assert row.file_id is not None
            db.add(BroughtPhoto(post_id=post.id, position=position, file_id=row.file_id))
        if channel is not None:
            channels.brings(
                db, seller.id, channel.channel_id, channel.title, channel.name,
                hidden=channel.hidden,
            )  # fmt: skip
        counted["drafts"] += 1
        # A question that stops nothing is none of what the page calls missing (`drafts.as_draft`, D-212).
        needs = [one for one in said.asks if one is not Ask.COLOURS]
        counted["need" if needs or not photos else "ready"] += 1
    return counted


def _text_of(album: list[BroughtMessage]) -> str:
    return "\n".join(dict.fromkeys(row.words for row in album if row.words))[:TEXT_MAX]


def as_json(said: Read) -> dict[str, Any]:
    return {
        "title": said.title, "description": said.description, "price_santim": said.price_santim,
        "unit": said.unit,
        "prices": list(said.prices), "category": said.category, "categories": list(said.categories),
        "condition": said.condition, "sizes": list(said.sizes), "colours": list(said.comes_in),
        "left_out": list(said.left_out), "asks": [one.value for one in said.asks],
    }  # fmt: skip


def _is_a_late_piece(
    db: Session, seller_id: uuid.UUID, album: list[BroughtMessage], text: str,
    reads: Callable[[], Read], most_photos: int,
) -> bool:  # fmt: skip
    """A photo of an album whose draft is there already: Telegram delivers again what it could not deliver
    the first time, and that may be minutes later. It joins the draft. So do the words of a photo that was
    sent without them before."""
    refs = [row.file_ref for row in album if row.file_ref]
    its_words = (
        (BroughtPost.state == PostState.DRAFT)
        & (BroughtPost.words == "")
        & BroughtPost.file_refs.contains(refs)
        & BroughtPost.file_refs.contained_by(refs)
        if text and refs
        else false()
    )
    its_album = BroughtPost.album == album[0].album if album[0].album is not None else false()
    post = db.scalar(
        select(BroughtPost)
        .where(BroughtPost.seller_id == seller_id, or_(its_album, its_words))
        .order_by(BroughtPost.created_at)
        .limit(1)
        .with_for_update()
    )
    if post is None:
        return False
    if post.state == PostState.LISTED:
        return True  # it is on sale; a photo more is added there
    if text and not post.words:
        post.words, post.read = text, as_json(reads())
    there = db.scalar(select(func.count()).where(BroughtPhoto.post_id == post.id)) or 0
    for row in album:
        if (
            row.file_id
            and (row.file_ref or row.file_id) not in post.file_refs
            and there < most_photos
        ):
            db.add(BroughtPhoto(post_id=post.id, position=there, file_id=row.file_id))
            post.file_refs = [*post.file_refs, row.file_ref or row.file_id]
            there += 1
    post.message_ids = [
        *post.message_ids,
        *(row.channel_message_id for row in album if row.channel_message_id),
    ]
    db.flush()
    return True


@dataclass(frozen=True, slots=True)
class _Channel:
    channel_id: int
    title: str | None = None
    name: str | None = None
    # Nobody named it: its photos did.
    hidden: bool = False


def _channel_of(db: Session, seller_id: uuid.UUID, album: list[BroughtMessage]) -> _Channel | None:
    """In which channel it stood first, as Telegram says it. Whoever passes a post on can hide that ("Hide
    sender's name"), or pass it through a channel of their own; but the photo keeps its number at Telegram,
    and so the post of another shop's channel is known by it.

    Many shops here sell the same supplier's goods with the supplier's pictures. So a post that names its
    channel is a post of that channel, unless this shop waits for staff, or was refused, for the other one.
    And where nothing is named only the shop that brought it waits (`channels.brings`)."""
    first = album[0]
    named = first.channel_id is not None
    refs = [row.file_ref for row in album if row.file_ref]
    if refs:
        found = db.scalar(
            select(BroughtPost.channel_id)
            .where(
                BroughtPost.channel_id.is_not(None),
                BroughtPost.channel_id != (first.channel_id or 0),
                BroughtPost.file_refs.overlap(refs),
                or_(BroughtPost.file_refs.contains(refs), BroughtPost.file_refs.contained_by(refs)),
                BroughtPost.channel_id.in_(
                    select(BroughtChannel.channel_id).where(
                        BroughtChannel.seller_id == seller_id,
                        BroughtChannel.state.in_([ChannelState.HELD, ChannelState.REFUSED]),
                    )
                )
                if named
                else true(),
            )
            .order_by(BroughtPost.created_at)
            .limit(1)
        )
        if found is not None:
            return _Channel(found, hidden=True)
    if first.channel_id is None:
        return None
    return _Channel(first.channel_id, first.channel_title, first.channel_name)


def _is_there_already(
    db: Session, seller_id: uuid.UUID, album: list[BroughtMessage], text: str
) -> bool:
    """The same post a second time: a draft that is still there, or a product that is still there."""
    channel_id = album[0].channel_id
    ids = [row.channel_message_id for row in album if row.channel_message_id]
    refs = [row.file_ref for row in album if row.file_ref]
    # Two that do not both say their channel are told by their photos, all of them: two goods may share a
    # picture, such as the shop's table of sizes.
    hidden = func.cardinality(BroughtPost.message_ids) == 0 if channel_id is not None else true()
    # Of a product the words are gone, and only their reference is there.
    gone = BroughtPost.read.has_key("of")
    same_words = or_(
        BroughtPost.words == text if text else false(),
        BroughtPost.read["of"].astext == words_ref(text),
    )
    if refs:
        # One photo may show two goods, each with words of its own.
        all_the_same = BroughtPost.file_refs.contains(refs) & BroughtPost.file_refs.contained_by(
            refs
        )
        alike = BroughtPost.file_refs.overlap(refs) & or_(
            same_words if text else false(),
            all_the_same & (true() if not text else (BroughtPost.words == "") & ~gone),
        )
    else:
        alike = (BroughtPost.words == text) & (func.cardinality(BroughtPost.file_refs) == 0)
    same = hidden & alike
    if channel_id is not None and ids:
        same |= (BroughtPost.channel_id == channel_id) & BroughtPost.message_ids.overlap(ids)
    alive = or_(
        BroughtPost.product_id.is_(None),
        select(Product.id)
        .where(Product.id == BroughtPost.product_id, Product.status != ProductStatus.ARCHIVED)
        .exists(),
    )
    return (
        db.scalar(
            select(BroughtPost.id).where(BroughtPost.seller_id == seller_id, same, alive).limit(1)
        )
        is not None
    )


def forget_choice(db: Session, now: datetime) -> None:
    db.execute(delete(BroughtFor).where(BroughtFor.at < now - WAIT_AT_MOST))
