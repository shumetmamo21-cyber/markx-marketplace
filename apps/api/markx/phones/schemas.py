from __future__ import annotations

from typing import Literal

from pydantic import Field

from markx.core.schemas import ApiModel
from markx.phones.service import Given


class PhoneGivenIn(ApiModel):
    """What the browser gives when its owner says yes to news (Web Push)."""

    endpoint: str = Field(min_length=10, max_length=1024)
    point: str = Field(min_length=80, max_length=100, description="Its public key, base64url.")
    secret: str = Field(min_length=20, max_length=32, description="Its secret, base64url.")

    def given(self) -> Given:
        return Given(self.endpoint, self.point, self.secret)


class PhoneYesIn(PhoneGivenIn):
    language: Literal["am", "en"]


class PhoneMovedIn(PhoneGivenIn):
    before: str = Field(min_length=10, max_length=1024, description="Its address until now.")


class PhoneHereIn(ApiModel):
    endpoint: str = Field(min_length=10, max_length=1024)


class PhoneOut(ApiModel):
    key: str | None = Field(
        description="What a browser needs to say yes. Null: news on phones are switched off."
    )
    on: bool = Field(default=False, description="News of this account come to this browser.")
    first: Literal["telegram", "phone", "email", "none"] = Field(
        default="none", description="Where the news of this account go now."
    )
