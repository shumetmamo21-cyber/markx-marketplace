"""Routes for reading all the Amharic (D-157).

`/reading/open`            the token of a link for a cookie                  whoever has it
`/reading/...`             the chapters, one of them, a word about a text    the link's cookie
`/admin/amharic/...`       the same                                          any staff
                           links, corrections and decisions   manage_staff_and_settings

The two ways never meet: a link's cookie is read here alone, and only under `/reading`.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Path, Request, Response

from markx.accounts.deps import AnyStaff, Principal, require_staff
from markx.accounts.permissions import StaffCapability
from markx.amharic import service
from markx.amharic.models import AmharicReaderLink, AmharicReading
from markx.amharic.schemas import (
    CorrectionDecideIn,
    CorrectionOut,
    CorrectionsOut,
    ReaderLinkIn,
    ReaderLinkMadeOut,
    ReaderLinkOut,
    ReadingChapterOut,
    ReadingChapterTextsOut,
    ReadingOpenIn,
    ReadingOut,
    ReadingSayIn,
    ReadingTextOut,
)
from markx.amharic.service import Progress, Reader
from markx.amharic.texts import AmharicText, Chapter
from markx.core.config import get_config
from markx.core.errors import NotFound
from markx.core.http import Db, client_ip
from markx.core.schemas import Ok

router = APIRouter(prefix="/reading", tags=["reading"])
admin_router = APIRouter(prefix="/admin/amharic", tags=["admin"])

SuperAdmin = Annotated[Principal, Depends(require_staff(StaffCapability.MANAGE_STAFF_AND_SETTINGS))]
TextHash = Annotated[str, Path(pattern=r"^[0-9a-f]{32}$")]


def _by_link(request: Request, db: Db) -> AmharicReaderLink:
    return service.by_token(db, request.cookies.get(service.COOKIE))


ByLink = Annotated[AmharicReaderLink, Depends(_by_link)]


def _chapter(progress: Progress, one: Chapter) -> ReadingChapterOut:
    return ReadingChapterOut(
        number=one.number, part=one.part, minutes=one.minutes, texts=len(one.texts),
        read=progress.read(one),
    )  # fmt: skip


def _overview(db: Db, link: AmharicReaderLink | None = None) -> ReadingOut:
    progress = service.progress(db)
    chapters = [_chapter(progress, one) for one in progress.chapters]
    return ReadingOut(
        texts=sum(one.texts for one in chapters), read=sum(one.read for one in chapters),
        chapters=chapters, name=link.name if link else None,
        expires_at=link.expires_at if link else None,
    )  # fmt: skip


def _text(one: AmharicText, said: AmharicReading | None) -> ReadingTextOut:
    return ReadingTextOut(
        hash=one.hash, am=one.am, en=one.en, where_am=one.where_am, where_en=one.where_en,
        verdict=said.verdict if said else None,
        better=said.better if said else None,
    )  # fmt: skip


def _texts(db: Db, number: int) -> ReadingChapterTextsOut:
    progress = service.progress(db)
    one = next((chapter for chapter in progress.chapters if chapter.number == number), None)
    if one is None:
        raise NotFound("reading_chapter_not_found", "This chapter was not found.")
    return ReadingChapterTextsOut(
        **_chapter(progress, one).model_dump(),
        items=[_text(text, progress.said.get(text.hash)) for text in one.texts],
    )


# -- with a link ---------------------------------------------------------------------------


@router.post("/open", response_model=Ok)
def open_link(body: ReadingOpenIn, request: Request, response: Response, db: Db) -> Ok:
    """From here on this browser reads with the link; nothing else of MarkX opens with it."""
    link = service.open_link(db, body.token, client_ip(request))
    response.set_cookie(
        service.COOKIE, body.token,
        max_age=max(1, int((link.expires_at - datetime.now(UTC)).total_seconds())),
        path=service.COOKIE_PATH, secure=get_config().cookie_secure, httponly=True,
        samesite="strict",
    )  # fmt: skip
    return Ok()


@router.get("", response_model=ReadingOut)
def read_with_link(link: ByLink, db: Db) -> ReadingOut:
    return _overview(db, link)


@router.get("/chapters/{number}", response_model=ReadingChapterTextsOut)
def read_chapter_with_link(number: int, link: ByLink, db: Db) -> ReadingChapterTextsOut:
    return _texts(db, number)


@router.put("/texts/{text_hash}", response_model=ReadingSayIn)
def say_with_link(text_hash: TextHash, body: ReadingSayIn, link: ByLink, db: Db) -> ReadingSayIn:
    """What was kept: a correction without the spaces around it."""
    said = service.say(
        db, Reader(link=link), text_hash, verdict=body.verdict, better=body.better
    )  # fmt: skip
    return ReadingSayIn(verdict=body.verdict, better=said.better)


# -- in the staff area ---------------------------------------------------------------------


@admin_router.get("", response_model=ReadingOut)
def read_as_staff(_staff: AnyStaff, db: Db) -> ReadingOut:
    return _overview(db)


@admin_router.get("/chapters/{number}", response_model=ReadingChapterTextsOut)
def read_chapter_as_staff(number: int, _staff: AnyStaff, db: Db) -> ReadingChapterTextsOut:
    return _texts(db, number)


@admin_router.put("/texts/{text_hash}", response_model=ReadingSayIn)
def say_as_staff(text_hash: TextHash, body: ReadingSayIn, staff: AnyStaff, db: Db) -> ReadingSayIn:
    said = service.say(
        db, Reader(user=staff.user), text_hash, verdict=body.verdict, better=body.better
    )
    return ReadingSayIn(verdict=body.verdict, better=said.better)


def _link(one: AmharicReaderLink) -> ReaderLinkOut:
    return ReaderLinkOut(
        id=one.id, name=one.name, created_at=one.created_at, expires_at=one.expires_at,
        last_opened_at=one.last_opened_at, works=service.works(one),
    )  # fmt: skip


@admin_router.get("/links", response_model=list[ReaderLinkOut])
def read_links(_staff: SuperAdmin, db: Db) -> list[ReaderLinkOut]:
    return [_link(one) for one in service.links(db)]


@admin_router.post("/links", response_model=ReaderLinkMadeOut, status_code=201)
def make_link(body: ReaderLinkIn, staff: SuperAdmin, request: Request, db: Db) -> ReaderLinkMadeOut:
    made, address = service.make_link(
        db, staff.actor(request), name=body.name, language=body.language
    )
    return ReaderLinkMadeOut(made=_link(made), link=address)


@admin_router.delete("/links/{link_id}", response_model=Ok)
def end_link(link_id: uuid.UUID, staff: SuperAdmin, request: Request, db: Db) -> Ok:
    """It opens nothing from now on. What was said with it stays."""
    service.end_link(db, staff.actor(request), link_id)
    return Ok()


@admin_router.get("/corrections", response_model=CorrectionsOut)
def read_corrections(
    _staff: SuperAdmin, db: Db, state: Literal["waiting", "taken", "left"] = "waiting"
) -> CorrectionsOut:
    waiting = service.corrections(db, "waiting")
    asked = waiting if state == "waiting" else service.corrections(db, state)
    return CorrectionsOut(
        waiting=len(waiting),
        items=[
            CorrectionOut(
                id=one.reading.id, am=one.text.am, en=one.text.en, where_am=one.text.where_am,
                where_en=one.text.where_en, better=one.reading.better or "", who=one.who,
                created_at=one.reading.created_at,
                decision=one.reading.decision,
            )
            for one in asked
        ],
    )  # fmt: skip


@admin_router.post("/corrections/{reading_id}", response_model=Ok)
def decide(
    reading_id: uuid.UUID, body: CorrectionDecideIn, staff: SuperAdmin, request: Request, db: Db
) -> Ok:
    """Nothing on MarkX changes by it: what is taken comes with a later version."""
    service.decide(db, staff.actor(request), reading_id, body.decision)
    return Ok()
