"""What the pages for reading the Amharic read and send (D-157)."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Annotated, Literal

from pydantic import Field, StringConstraints

from markx.core.schemas import ApiModel, Language

Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80)]


class ReadingOpenIn(ApiModel):
    token: Annotated[str, StringConstraints(min_length=1, max_length=100)]


class ReadingChapterOut(ApiModel):
    number: int
    part: int = Field(
        description="1: what a visitor and a buyer reads; 2: the messages; 3: the pages of a "
        "shop; 4: what MarkX says when something is not possible; 5: the staff area; 6: the words "
        "that the search knows."
    )
    minutes: int = Field(description="About how long it takes to read.")
    texts: int
    read: int


class ReadingOut(ApiModel):
    texts: int
    read: int
    chapters: list[ReadingChapterOut]
    name: str | None = Field(description="For a link: for whom it was made.")
    expires_at: datetime | None = Field(description="For a link: when it ends by itself.")


class ReadingTextOut(ApiModel):
    hash: str
    am: str
    en: str
    where_am: str
    where_en: str
    verdict: Literal["right", "better"] | None
    better: str | None


class ReadingChapterTextsOut(ReadingChapterOut):
    items: list[ReadingTextOut]


class ReadingSayIn(ApiModel):
    verdict: Literal["right", "better"]
    better: Annotated[str, StringConstraints(max_length=2000)] | None = None


class ReaderLinkIn(ApiModel):
    name: Name
    language: Language = "am"


class ReaderLinkOut(ApiModel):
    id: uuid.UUID
    name: str
    created_at: datetime
    expires_at: datetime
    last_opened_at: datetime | None
    works: bool


class ReaderLinkMadeOut(ApiModel):
    made: ReaderLinkOut
    link: str = Field(description="Said only in this answer.")


class CorrectionOut(ApiModel):
    id: uuid.UUID
    am: str
    en: str
    where_am: str
    where_en: str
    better: str
    who: str
    created_at: datetime
    decision: Literal["taken", "left"] | None


class CorrectionsOut(ApiModel):
    waiting: int = Field(description="How many wait for a decision, whichever were asked for.")
    items: list[CorrectionOut]


class CorrectionDecideIn(ApiModel):
    decision: Literal["taken", "left"]
