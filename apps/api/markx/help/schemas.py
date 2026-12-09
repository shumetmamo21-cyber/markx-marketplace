from __future__ import annotations

from pydantic import Field

from markx.core.schemas import ApiModel


class HelpOut(ApiModel):
    """What the Help page shows that staff may change (D-118)."""

    support_contact: str = Field(
        description="How people reach MarkX for help (setting `support.contact`), as the founder "
        "wrote it. Empty until the founder fills it in."
    )
    problem_window_hours: int = Field(
        description="Hours after receiving an order in which a signed-in buyer may report a "
        "problem from the order page (setting `orders.problem_window_hours`)."
    )
