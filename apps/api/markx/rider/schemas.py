"""What the rider's page and the pages that pass its link on read and send (D-161)."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Annotated, Literal

from pydantic import Field, StringConstraints

from markx.catalog.units import UnitCode
from markx.core.schemas import ApiModel


class RiderLinkOut(ApiModel):
    """The link for the rider of one delivery (D-161), as the shop passes it on."""

    state: Literal[
        "none", "open", "expired", "replaced", "withdrawn", "handed_over", "not_delivered", "over"
    ]
    url: str | None = Field(description="Only while it works. It names no buyer; it opens one.")
    words: str | None = Field(description="What goes with it, in Amharic and English.")
    expires_at: datetime | None
    opened_at: datetime | None = Field(description="When it was opened for the first time.")


RiderToken = Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{64}$")]


class RiderIn(ApiModel):
    """The token of the link, in the body: an address stands in logs, a body does not."""

    token: RiderToken


class RiderHandedOverIn(RiderIn):
    code: Annotated[str, StringConstraints(strip_whitespace=True, pattern=r"^[0-9]{6}$")]
    press: uuid.UUID = Field(
        description="The number of this press. Sent once more with the same number and code, a "
        "wrong code is not counted again."
    )


class RiderDidNotWorkIn(RiderIn):
    reason: Literal[
        "rider_nobody_there", "rider_wrong_address", "rider_not_wanted", "rider_something_else"
    ]


class RiderShopOut(ApiModel):
    name: str
    phone: str


class RiderBuyerOut(ApiModel):
    name: str | None
    phone: str | None
    phone2: str | None


class RiderItemOut(ApiModel):
    title: str
    variant_label: str
    quantity: int
    # Pieces, or kilos and so on (D-215).
    unit: UnitCode


class PlaceOnTheMap(ApiModel):
    latitude: float
    longitude: float


class RiderDeliveryOut(ApiModel):
    items: list[RiderItemOut]
    buyer: RiderBuyerOut
    area: str | None
    zone: str | None
    landmark: str | None
    notes: str | None
    has_gate_photo: bool
    place: PlaceOnTheMap | None = Field(
        description="Where the buyer was when they pressed the button for it, for the phone's own map."
    )
    paid: bool
    to_pay_santim: int
    payment_method: str | None
    payment_reference: str
    attempts_left: int


class RiderViewOut(ApiModel):
    """One delivery, as its rider sees it (S-15, D-161). `delivery` only while the parcel is on
    its way: afterwards nothing about the buyer is given out."""

    state: Literal["open", "handed_over", "not_delivered", "over"]
    order_code: str
    shop: RiderShopOut
    expires_at: datetime
    delivery: RiderDeliveryOut | None
