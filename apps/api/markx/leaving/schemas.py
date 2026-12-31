from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import Field

from markx.core.schemas import ApiModel


class LeavingIn(ApiModel):
    password: str | None = Field(default=None, max_length=200)


class OpenOrderOut(ApiModel):
    id: uuid.UUID
    code: str
    seller_id: uuid.UUID | None = Field(
        default=None, description="Of a closed shop of this person: the shop, and `id` is its part."
    )


class OpenBillOut(ApiModel):
    id: uuid.UUID | None = Field(description="Null: its fees come with the next bill.")
    seller_id: uuid.UUID


class OpenShopOut(ApiModel):
    id: uuid.UUID
    name: str


class LeavingOut(ApiModel):
    """Whether this account, or this order without an account, is about to be deleted (D-204)."""

    asked_at: datetime | None = None
    goes_at: datetime | None = Field(
        default=None, description="From then on it is deleted; until then it can be called back."
    )
    wait_days: int
    staff: bool = False
    orders: list[OpenOrderOut] = Field(default_factory=list)
    problems: list[OpenOrderOut] = Field(default_factory=list)
    bills: list[OpenBillOut] = Field(default_factory=list)
    shops: list[OpenShopOut] = Field(default_factory=list)
