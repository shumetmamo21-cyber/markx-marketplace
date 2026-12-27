"""What the API says of a shop's hours (D-171)."""

from __future__ import annotations

import uuid
from datetime import date, datetime
from typing import Annotated, Literal

from pydantic import Field, StringConstraints

from markx.core.schemas import ApiModel

Clock = Annotated[str, StringConstraints(pattern=r"^(([01]\d|2[0-3]):[0-5]\d|24:00)$")]
RestDayName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80)]


class DayHours(ApiModel):
    """From when to when on one day, Addis Ababa time, with a break if there is one."""

    open: Clock
    close: Clock
    break_from: Clock | None = None
    break_to: Clock | None = None


# Seven days, Monday first; null for a day on which it is closed.
WeekHours = Annotated[list[DayHours | None], Field(min_length=7, max_length=7)]


class OpeningOut(ApiModel):
    """Whether a shop is open now, and what that means for an order. Null in its place for a shop
    that has not said its hours."""

    state: Literal["open", "closed", "away"]
    closes_at: datetime | None
    # When it opens, and answers then; null while it is open, and when nobody knows.
    opens_at: datetime | None
    # Away: the day on which it is back; null when no day was said.
    back_on: date | None
    takes_orders: bool
    # From when an order can be placed again; null when one can be now, and when nobody knows.
    orders_from: datetime | None
    # The day of rest for everybody that keeps it closed.
    rest_day_en: str | None
    rest_day_am: str | None


class RestDayOut(ApiModel):
    day: date
    name_en: str
    name_am: str


class RestDayIn(ApiModel):
    name_en: RestDayName
    name_am: RestDayName
    # Off: entered by mistake.
    is_active: bool = True


class ShopRestDayOut(RestDayOut):
    # The shop is open on it all the same.
    is_open: bool


class ShopRestDayIn(ApiModel):
    is_open: bool


class WaitingOrderOut(ApiModel):
    seller_order_id: uuid.UUID
    order_code: str


class ShopHoursOut(ApiModel):
    # Null: the shop has said nothing, and `usual` counts on all seven days.
    week: WeekHours | None
    # Whether the shop said these hours itself; false for those that a new shop begins with.
    said: bool
    usual: DayHours
    opening: OpeningOut | None
    away_since: datetime | None
    # "markx": because orders passed without an answer.
    away_by: Literal["shop", "markx"] | None
    back_on: date | None
    # It is back, and has not confirmed its prices since: one press does.
    came_back: bool
    # The last day that may be chosen for coming back.
    back_at_latest: date
    # Orders that wait for an answer: they come before going away.
    waiting: list[WaitingOrderOut]
    rest_days: list[ShopRestDayOut]


class ShopHoursIn(ApiModel):
    week: WeekHours


class AwayIn(ApiModel):
    # The day on which the shop is open again.
    back_on: date
