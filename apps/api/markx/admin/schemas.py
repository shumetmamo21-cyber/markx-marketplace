from __future__ import annotations

import uuid
from datetime import date, datetime
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from markx.accounts.models import StaffRole
from markx.teams.schemas import OwnName


class AuditEntryOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    occurred_at: datetime
    actor_type: str
    actor_user_id: uuid.UUID | None
    action: str
    target_type: str
    target_id: str
    before: Any | None
    after: Any | None
    request_id: str | None


class SettingOut(BaseModel):
    key: str
    kind: str
    description: str
    # The same description in Amharic (D-078).
    description_am: str
    default: bool | int | str
    value: bool | int | str
    is_overridden: bool
    may_change: bool


class SettingIn(BaseModel):
    value: bool | int | str


class StaffAccountOut(BaseModel):
    id: uuid.UUID
    user_id: uuid.UUID
    name: str | None
    phone_last4: str
    role: str
    is_active: bool
    locked_until: datetime | None
    created_at: datetime
    can_invite: bool = Field(
        default=False,
        description="This staff account was made by phone number and nobody has ever signed "
        "in to it: an invitation link can be made for the person (F-36, D-121). False for "
        "anyone who signs in already.",
    )


class StaffInvitationIn(BaseModel):
    """A new invitation link to MarkX's staff (F-37, D-127). No phone number
    and no password of the person: whoever opens the link signs in to their
    own account and chooses their own password and authenticator."""

    role: StaffRole
    name: OwnName | None = Field(
        default=None,
        description="The caller's own name, which the invited person sees. Needed when the "
        "caller's account has none yet (`name_required`); one that has a name keeps it.",
    )


class StaffRoleIn(BaseModel):
    role: StaffRole


class StaffActiveIn(BaseModel):
    active: bool
    reason: str = Field(min_length=3, max_length=500)


class DispatchRowOut(BaseModel):
    seller_order_id: uuid.UUID
    order_code: str
    store_slug: str
    zone_code: str
    mode: str
    status: str
    waiting_since: datetime
    promised_by: datetime | None
    late: bool


class FunnelOut(BaseModel):
    searches: int
    zero_result_searches: int
    carts_filled: int
    orders: int


class WaitingOut(BaseModel):
    """One staff list with something in it (D-148), as the daily message says it (D-146)."""

    key: str
    # Its page under `/admin`.
    path: str
    count: int
    # The day in Addis Ababa since which the oldest waits; null when nobody can say.
    since: date | None
    # How many of these are the reader's own: another member of staff decides (D-098).
    own: int


class GoalMarkOut(BaseModel):
    have: int
    of: int


class FirstGoalOut(BaseModel):
    """The first goal (the blueprint, 7.1, marks 11 and 12): three numbers."""

    shops: GoalMarkOut
    products: GoalMarkOut
    orders: GoalMarkOut


class LaunchFactOut(BaseModel):
    """What MarkX reads itself (D-162). `yes` is null when it cannot tell."""

    key: str
    yes: bool | None
    have: int | None
    of: int | None
    day: date | None
    missing: list[str]


class LaunchSaidOut(BaseModel):
    """What only the founder can say, with the note, the name and the moment, or nothing yet."""

    key: str
    note: str | None
    by: str | None
    at: datetime | None


class LaunchMarkOut(BaseModel):
    number: int
    state: Literal["done", "not_done", "not_known"]
    facts: list[LaunchFactOut]
    said: list[LaunchSaidOut]
    # What is missing first, by the key of a fact or of something to say; null when it is done.
    next: str | None


class LaunchMarksOut(BaseModel):
    """The twelve marks of the gate before real customers (the blueprint, 7.1)."""

    done: int
    marks: list[LaunchMarkOut]


class LaunchSayIn(BaseModel):
    note: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=300)]


class EarningsOut(BaseModel):
    """What MarkX earns in one month (D-206). Money in santim."""

    month: date
    sales: int
    sales_santim: int
    fee_santim: int
    free_santim: int
    billed_santim: int
    paid_santim: int


class RefusedOut(BaseModel):
    rule: str
    # What the rule is called, as in the message about it.
    name_en: str
    name_am: str
    people: int
    # A count that strangers share: nobody should meet it.
    of_strangers: bool


class RefusedLatelyOut(BaseModel):
    """People who were turned away in the last 24 hours, and by which rule (D-208)."""

    people: int
    because_of_strangers: int
    rules: list[RefusedOut]


class TodayOut(BaseModel):
    """The staff area's first page (D-148)."""

    # The most urgent first; only lists the reader may open.
    waiting: list[WaitingOut]
    # For the super administrator alone; null for every other role.
    goal: FirstGoalOut | None
    # This month and the one before; for the super administrator alone (D-206).
    earnings: list[EarningsOut] | None = None
    # For the super administrator alone (D-208).
    refused: RefusedLatelyOut | None = None
    # Problems that shop and buyer are settling themselves, for who decides about problems (D-212).
    being_settled: int = 0
    # Since when the program that sends messages and ends orders has done nothing, when that is longer
    # than some minutes; for the super administrator alone (D-212).
    worker_quiet_since: datetime | None = None


class BusinessDashboardOut(BaseModel):
    """AD-14. Money in santim; shares between 0 and 1, or null with nothing
    to divide."""

    days: int
    from_time: datetime
    to_time: datetime
    orders: int
    seller_orders: int
    seller_orders_by_status: dict[str, int]
    completed_value_santim: int
    fees_santim: int
    median_minutes_to_confirm: float | None
    answered_share: float | None
    delivery_success_share: float | None
    problems_opened: int
    problems_open: int
    # People who asked about their data and are not answered or closed (D-134).
    data_requests_open: int
    live_offers: int
    products_with_offers: int
    offers_per_product: float | None
    fresh_price_share: float | None
    funnel: FunnelOut
