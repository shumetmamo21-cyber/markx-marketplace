from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel, Field, model_validator

SLUG = r"^[a-z0-9]+(-[a-z0-9]+)*$"


class HideShopIn(BaseModel):
    store_slug: str = Field(pattern=SLUG, max_length=60)


class HideWriterIn(BaseModel):
    """Whoever wrote this review, or asked this question."""

    review_id: uuid.UUID | None = None
    question_id: uuid.UUID | None = None

    @model_validator(mode="after")
    def _one(self) -> HideWriterIn:
        if (self.review_id is None) == (self.question_id is None):
            raise ValueError("name one review or one question")
        return self


class HiddenShopOut(BaseModel):
    id: uuid.UUID
    store_slug: str
    store_name: str
    hidden_at: datetime


class HiddenPersonOut(BaseModel):
    """Nobody learns who it is: only under which product they wrote."""

    id: uuid.UUID
    product_name: str
    hidden_at: datetime


class HiddenOut(BaseModel):
    shops: list[HiddenShopOut]
    people: list[HiddenPersonOut]


class ShopHiddenOut(BaseModel):
    out_of_the_cart: int = Field(description="So many lines of this shop went out of the cart.")


class RefuseBuyerIn(BaseModel):
    """Whoever placed this order, or asked this question."""

    seller_order_id: uuid.UUID | None = None
    question_id: uuid.UUID | None = None

    @model_validator(mode="after")
    def _one(self) -> RefuseBuyerIn:
        if (self.seller_order_id is None) == (self.question_id is None):
            raise ValueError("name one order or one question")
        return self


class RefusedBuyerOut(BaseModel):
    id: uuid.UUID
    seller_order_id: uuid.UUID | None
    order_code: str | None
    name: str | None = Field(description="While the shop may see it (blueprint C.5).")
    question: str | None = Field(
        description="None as well once it is forgotten who asked it: then neither order nor question is named."
    )
    refused_at: datetime
    until: datetime | None = Field(
        description="Of somebody without an account the number is refused, for some time (P-216-8)."
    )


class WhomOut(BaseModel):
    """Whoever placed an order, or asked a question, as the shop knows them."""

    order_code: str | None
    name: str | None = Field(description="While the shop may see it: after it accepted the order.")
    question: str | None
    known: bool = Field(description="MarkX still knows who it is.")
    refused: bool = Field(description="The shop takes no orders from them already.")


class SayingNoOut(BaseModel):
    """From whom the shop takes no orders, and when it wants a confirmed number."""

    buyers: list[RefusedBuyerOut]
    confirmed_number_from_santim: int | None
    can_confirm_numbers: bool = Field(
        description="MarkX can confirm phone numbers in Telegram now."
    )


class ConfirmedNumbersIn(BaseModel):
    from_santim: int | None = Field(
        ge=0, le=100_000_000_00, description="0: every order; null: no order needs one."
    )


class ShopNameOut(BaseModel):
    store_slug: str
    store_name: str


class BuyerToLookAtOut(BaseModel):
    shops: list[ShopNameOut]
    orders: list[str]
    phone: str | None = Field(description="Masked, where MarkX knows it.")
    last_at: datetime


class ShopToLookAtOut(ShopNameOut):
    seller_id: uuid.UUID
    buyers: int


class ToLookAtOut(BaseModel):
    by_shops: int
    of_buyers: int
    days: int
    buyers: list[BuyerToLookAtOut]
    shops: list[ShopToLookAtOut]
