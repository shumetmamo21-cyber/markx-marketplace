from __future__ import annotations

from datetime import date
from typing import Literal

from pydantic import Field

from markx.core.schemas import ApiModel


class HelpOut(ApiModel):
    """What the Help page and the guide for shops show that staff may change (D-118,
    D-142): the numbers of MarkX's rules, each from where the rule itself reads it."""

    support_contact: str = Field(
        description="How people reach MarkX for help (setting `support.contact`), as the founder "
        "wrote it. Empty until the founder fills it in."
    )
    problem_window_hours: int = Field(
        description="Hours after receiving an order in which its buyer may report a problem "
        "from the order page (setting `orders.problem_window_hours`)."
    )
    # How shop and buyer settle one (D-176).
    problem_answer_hours: int = Field(description="Hours in which the shop answers a problem.")
    problem_do_days: int = Field(description="Days in which the shop does what was agreed.")
    problem_silent_days: int = Field(
        description="Days after which a buyer who says nothing agrees that it is there."
    )
    # -- answering an order -----------------------------------------------------------
    response_window_minutes: int
    response_reminder_minutes: int
    after_opening_minutes: int = Field(
        description="Minutes that a shop has to be open after its next opening, to answer an order "
        "that came while it was closed or just before (D-184)."
    )
    # Whole hours in Addis Ababa between which those minutes count.
    # D-171: the hours that count for a shop that has not said its own, and those a new one
    # begins with.
    business_open_hour: int
    business_close_hour: int
    fulfilment_days: int = Field(description="Days after which an accepted order ends by itself.")
    handover_attempts: int = Field(description="Wrong codes after which the code is locked.")
    longest_wait_days: int = Field(description="Days an order may wait for its shop to open.")
    away_days_at_most: int
    delivery_at_most_santim: int = Field(
        description="The highest price that a shop may ask for a delivery (D-180)."
    )
    markx_delivery_prices: Literal["everywhere", "some", "none"] = Field(
        description="Where in Addis Ababa staff have set MarkX's own price for a delivery (D-182)."
    )
    # Questions to shops (D-172): how many in a day, and for how long MarkX knows who asked.
    questions_a_day: int
    question_asker_days: int
    question_waits_hours: int = Field(
        description="Hours, of the days on which the shop is open, after which it is called."
    )
    away_after_unanswered: int = Field(
        description="Orders in a row without an answer after which a shop is away. 0: never."
    )
    received_answer_days: int = Field(description='Days to answer "Did you get this order?".')
    digital_silence_hours: int
    cancellations_before_pause: int
    cancellation_pause_hours: int
    # -- prices and products ----------------------------------------------------------
    price_sinks_after_days: int
    price_hidden_after_days: int
    price_warning_days: list[int] = Field(
        description="How many days before it is hidden the shop is told; fewer times when a price may stand only for so long."
    )
    photos_at_most: int
    # -- who may sell, and who sees it ------------------------------------------------
    individuals_may_sell: bool
    sellers_by_invitation: bool
    level_to_be_seen: int
    # -- guests -----------------------------------------------------------------------
    guests_may_order: bool
    guests_may_collect: bool
    guest_order_at_most_santim: int
    guest_open_orders: int
    guest_pieces_of_product: int
    guest_pieces_of_shop: int
    # -- whoever is new and has confirmed the own number in Telegram (D-215) ------------
    confirmed_order_at_most_santim: int
    confirmed_open_orders: int
    # -- MarkX's fee ------------------------------------------------------------------
    fee_rate_bps: int | None = Field(description="Hundredths of one per cent; null: no rule.")
    fee_cap_santim: int | None
    bill_due_days: int
    bill_pause_after_days: int
    bill_rest_days: int = Field(
        description="How long a shop has for the rest of a bill, at least, once a part came."
    )
    free_months: int | None = Field(
        description="A shop approved until `free_months_last_day` pays no fee so long; null once "
        "that day has passed."
    )
    free_months_last_day: date | None
    # -- signing in -------------------------------------------------------------------
    telegram_sign_in_minutes: int
    telegram_removal_days: int
    telegram_removal_wait_days: int = Field(
        description="Days that a new password or a newly confirmed address has to stand first."
    )
    emails_are_sent: bool
    # -- older texts, which had their number written into them until D-145 --------------
    digital_answer_days: int = Field(
        description="Days in which both sides may answer staff who ended a digital order."
    )
    digital_look_again_days: int = Field(
        description="Days after which a report that staff looked at comes back to their list."
    )
    made_to_order_days_at_most: int
    document_link_minutes: int = Field(description="How long a link to a private file opens it.")
    export_days_at_most: int
    telegram_proof_minutes: int = Field(
        description="Minutes after a sign-in with Telegram in which a new password may be chosen."
    )
    wrong_checks_days: int = Field(
        description="Days in which staff see checks of an account that did not match."
    )
