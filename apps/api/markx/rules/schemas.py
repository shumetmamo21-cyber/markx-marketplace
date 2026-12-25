"""What the pages about the rules of MarkX read and send (D-153)."""

from __future__ import annotations

from datetime import date, datetime
from typing import Annotated

from pydantic import Field, StringConstraints

from markx.core.schemas import ApiModel
from markx.rules.service import RuleState

# Four times the longest first draft.
RuleBody = Annotated[str, StringConstraints(max_length=60_000)]


class RuleVersionOut(ApiModel):
    kind: str
    version: int
    holds_from: date = Field(description="The day in Addis Ababa from which it holds.")
    published_at: datetime
    holds: bool = Field(description="Whether it is the version that holds today.")
    state: RuleState = Field(
        description="'holds'; 'coming': its day will come; 'held': it did until a newer one; "
        "'replaced': a newer one took its place before its day came, so that it never holds."
    )


class RuleTextOut(RuleVersionOut):
    body: str = Field(
        description="In the language that was asked for. Lines that begin with '# ' are headings, "
        "those with '- ' the points of a list, an empty line ends a paragraph, '**' makes bold."
    )
    versions: list[RuleVersionOut] = Field(description="Every published version, newest first.")


class RuleDraftOut(ApiModel):
    kind: str
    body_en: str
    body_am: str
    revision: int = Field(description="0: MarkX's first draft, which nobody has saved yet.")
    updated_at: datetime | None
    updated_by: str | None
    gaps_en: int = Field(description="Gaps for the lawyer that are still in the text.")
    gaps_am: int
    versions: list[RuleVersionOut]


class RuleDraftIn(ApiModel):
    body_en: RuleBody
    body_am: RuleBody
    revision: int = Field(ge=0, description="The one that was changed.")


class RulePublishIn(ApiModel):
    revision: int = Field(ge=1)
    holds_from: date


class RuleAskOut(ApiModel):
    """The terms for shops that a shop has not accepted yet."""

    version: int | None = Field(description="null: nothing is asked.")
    holds_from: date | None


class RuleAcceptIn(ApiModel):
    version: int = Field(ge=1)
