from __future__ import annotations

from typing import Literal

from pydantic import Field

from markx.accounts.schemas import RulesSeen
from markx.core.schemas import ApiModel, Language


class TelegramAppOut(ApiModel):
    """What MarkX knows of the Telegram in which this page is open (D-202)."""

    standing: str = Field(
        description="none (not open inside Telegram, or for too long), connected, disconnected, "
        "new (no account has this Telegram account), being_removed or blocked."
    )
    first_name: str | None = Field(
        default=None, description="As Telegram says it, for the question before an account is made."
    )
    fresh: bool = Field(
        default=False,
        description="An account that is there can be entered from this page. Otherwise Telegram "
        "has to open the page anew.",
    )
    bot: str | None = Field(
        default=None,
        description="The bot whose links (`t.me/<bot>?startapp=`) open this site inside Telegram. "
        "Empty until it is prepared for it.",
    )
    chat: str | None = Field(
        default=None, description="The bot itself, whose chat has the buttons that open this site."
    )
    changed: bool = Field(
        default=False,
        description="Only right after opening: somebody was signed in or out by it, so a page that "
        "was made before says something else.",
    )
    signed_in: bool = Field(default=False, description="Somebody is signed in on this page.")
    ask_to_write: bool = Field(
        default=False,
        description="This is the person's first order and Telegram does not let the bot write to "
        "them yet: the page has Telegram ask them now, not before.",
    )
    ask_for_shop: bool = Field(
        default=False,
        description="Telegram does not let the bot write to this person yet: the page has Telegram "
        "ask them before a shop's application is sent, whose answer comes there.",
    )


class TelegramAppOpenIn(ApiModel):
    init_data: str = Field(min_length=1, max_length=8192)


class TelegramAppCreateIn(ApiModel):
    language: Literal["am", "en"] = "am"
    rules_seen: RulesSeen | None = Field(
        default=None, description="The versions of the rules that the page showed (D-153)."
    )


class TelegramAppPhoneOut(ApiModel):
    state: Literal["waiting", "here", "none"]
    phone: str | None = None
    of_another: bool = Field(
        default=False,
        description="Another account has this number, so the signed-in one did not get it.",
    )


class SendPriceListIn(ApiModel):
    list_lang: Language = "am"
    category: str | None = Field(default=None, max_length=80)
