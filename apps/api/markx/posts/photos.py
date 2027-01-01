"""The photos of a shop's own posts (D-210): fetched from Telegram by the worker, never while Telegram
waits for an answer.

Telegram's own words (core.telegram.org/bots/api, read on 1 January 2027): `getFile` gives the path of a
file; "the maximum file size to download is 20 MB"; "it is guaranteed that the link will be valid for at
least 1 hour", and after that a new one is asked for with `getFile`. So MarkX keeps the file's name at
Telegram, asks for its path when it fetches it, and keeps no address.

Some photos at a time, for a few seconds: between two turns the worker sends the messages about orders.
"""

from __future__ import annotations

import json
import logging
import secrets
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable, Iterable
from datetime import datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from markx.core import settings_store
from markx.core.config import get_config
from markx.core.errors import AppError, ValidationFailed
from markx.core.ids import uuid7
from markx.core.storage import get_private_storage
from markx.images import service as images
from markx.notifications.push import TELEGRAM_API, dev_push_outbox_path
from markx.posts.models import BroughtPhoto, PhotoState

logger = logging.getLogger("markx.posts.photos")

# PROVISIONAL (P-210-4): one turn of the worker with photos takes no longer, and no more photos.
SECONDS_IN_A_TURN = 3.0
PHOTOS_IN_A_TURN = 6
# One question to Telegram.
TIMEOUT = 8.0
# PROVISIONAL (P-210-5): a photo that does not come is asked for again after 1, 2, 4 and 8 minutes; then
# the shop reads which one it is, and can ask for it again.
TRIES = 5
# Of Telegram.
MOST_BYTES = 20_000_000
LONGEST_SIDE, MAX_BYTES = 1_600, 900_000
SMALL_SIDE, SMALL_BYTES = 360, 60_000
LINK_SECONDS = 3_600


class NeverComes(Exception):
    """Telegram says so itself, or it is no photo: asking again changes nothing."""


class NotNow(Exception):
    """Telegram does not answer, or is busy."""


def _ask(url: str, most: int) -> bytes:
    """Only ever Telegram's own host; the address has the bot's token in it and stands in no message."""
    request = urllib.request.Request(url, headers={"User-Agent": "MarkX-Push/1"})  # noqa: S310
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT) as answer:  # noqa: S310
            data = bytes(answer.read(most + 1))
    except urllib.error.HTTPError as exc:
        # 400: wrong file, or too large for a bot; 404: gone. 429 and 5xx pass.
        if exc.code in (400, 403, 404):
            raise NeverComes(str(exc.code)) from None
        raise NotNow(str(exc.code)) from None
    except (OSError, ValueError) as exc:
        raise NotNow(type(exc).__name__) from None
    if len(data) > most:
        raise NeverComes("too_large")
    return data


_question: Callable[[str, int], bytes] = _ask  # the tests' stand-in


def _fetch(file_id: str) -> bytes | None:
    """The file, or None where no bot is set up that could fetch it."""
    config = get_config()
    if config.push_provider == "fake" and not config.is_real_environment:
        # A rehearsal lays the photos beside the messages that it reads.
        path = dev_push_outbox_path().parent / "telegram-files" / file_id
        if not file_id.replace("-", "").isalnum() or not path.is_file():
            raise NeverComes("404")
        return path.read_bytes()
    token = config.telegram_bot_token
    if config.push_provider != "bot_api" or not token:
        return None
    raw = _question(
        f"{TELEGRAM_API}/bot{token}/getFile?{urllib.parse.urlencode({'file_id': file_id})}", 100_000
    )
    try:
        path_there = json.loads(raw)["result"]["file_path"]
    except (ValueError, KeyError, TypeError) as exc:
        raise NotNow("unreadable") from exc
    if not isinstance(path_there, str) or ".." in path_there or "://" in path_there:
        raise NeverComes("path")
    return _question(f"{TELEGRAM_API}/file/bot{token}/{urllib.parse.quote(path_there)}", MOST_BYTES)


def _keep(db: Session, photo: BroughtPhoto, data: bytes) -> None:
    most = settings_store.get_int(db, "images.max_upload_bytes")
    if len(data) > most:
        raise NeverComes("too_large")
    try:
        large = images.private_photo(db, data, longest_side=LONGEST_SIDE, max_bytes=MAX_BYTES)
        small = images.private_photo(db, large.data, longest_side=SMALL_SIDE, max_bytes=SMALL_BYTES)
    except ValidationFailed as exc:
        raise NeverComes(exc.code) from exc
    key = f"brought/{photo.post_id}/{uuid7()}-{secrets.token_hex(16)}"
    store = get_private_storage()
    store.put(key, large.data, "image/webp")
    store.put(f"{key}-small", small.data, "image/webp")
    photo.file_key, photo.small_key = key, f"{key}-small"
    photo.width, photo.height = large.width, large.height
    photo.state = PhotoState.READY.value


def fetch(db: Session, now: datetime) -> int:
    """The scheduled `posts.fetch_photos` job. Returns how many were fetched: then it is due again at
    once, after the messages that wait."""
    until, done = time.monotonic() + SECONDS_IN_A_TURN, 0
    for _ in range(PHOTOS_IN_A_TURN):
        if time.monotonic() > until:
            break
        photo = db.scalar(
            select(BroughtPhoto)
            .where(BroughtPhoto.state == PhotoState.WAITING, BroughtPhoto.due_at <= now)
            .order_by(BroughtPhoto.due_at, BroughtPhoto.id)
            .limit(1)
            .with_for_update(skip_locked=True)
        )
        if photo is None:
            break
        try:
            data = _fetch(photo.file_id)
            if data is None:
                break
            _keep(db, photo, data)
            done += 1
        except NeverComes as exc:
            logger.warning("a photo of a post does not come", extra={"reason": str(exc)})
            photo.state = PhotoState.FAILED.value
        except (NotNow, AppError) as exc:
            photo.tries += 1
            photo.due_at = now + timedelta(minutes=2 ** (photo.tries - 1))
            if photo.tries >= TRIES:
                photo.state = PhotoState.FAILED.value
            logger.warning("a photo of a post waits", extra={"reason": type(exc).__name__})
            db.flush()
            break  # whoever is away now is away for the next one too
        db.flush()
    return done


def again(photo: BroughtPhoto, now: datetime) -> None:
    photo.state, photo.tries, photo.due_at = PhotoState.WAITING.value, 0, now


def forget_files(db: Session, keys: Iterable[str | None]) -> None:
    """Once the rows are gone for good, and never before: a file that was deleted for something that did
    not happen in the end does not come back. So the worker does it, after the commit."""
    from markx.leaving.service import TOPIC_FILES  # it deletes posts, too
    from markx.notifications import service as notifications

    gone = [key for key in keys if key is not None]
    for start in range(0, len(gone), 100):
        notifications.enqueue(db, TOPIC_FILES, {"keys": gone[start : start + 100]})
