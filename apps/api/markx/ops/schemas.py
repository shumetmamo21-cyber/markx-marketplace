from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class AlertOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    key: str
    source: str
    severity: str
    summary: str
    details: dict[str, Any]
    first_seen_at: datetime
    last_seen_at: datetime
    occurrences: int
    resolved_at: datetime | None


class JobOut(BaseModel):
    name: str
    next_run_at: datetime
    last_started_at: datetime | None
    last_succeeded_at: datetime | None
    last_result: int | None
    consecutive_failures: int
    last_error: str | None


class OutboxCountOut(BaseModel):
    topic: str
    status: str
    count: int


class NewsByEmailOut(BaseModel):
    """News of orders by email in the last 24 hours (D-166), to people whom no message in
    Telegram reaches."""

    model_config = ConfigDict(from_attributes=True)

    sent: int
    limit: int = Field(description="How many may go out in 24 hours.")
    no_room: int = Field(
        description="Not sent, because that part of the emails was used up. They stand in MarkX."
    )
    new_orders: int = Field(
        description="Of `no_room` and `not_taken`, a shop's new orders: these shops are to be called."
    )
    not_taken: int = Field(
        description="Those the mail server did not take, or not before it was too late, or perhaps "
        "not."
    )


class OpsStatusOut(BaseModel):
    """Open alerts (critical first), every scheduled job, the outbox messages
    that are not done, by topic and status, what this server is set to
    do that staff must always see (D-111): `bot_check_off` while the "are
    you a person" check is switched off; and the news of orders by email, null
    while this server sends no email (D-166)."""

    open_alerts: list[AlertOut]
    jobs: list[JobOut]
    outbox: list[OutboxCountOut]
    notices: list[str]
    news_by_email: NewsByEmailOut | None = None
