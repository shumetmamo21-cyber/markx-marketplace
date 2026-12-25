"""What the API says of an invitation to a team (F-37, D-127)."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Annotated, Literal

from pydantic import Field, StringConstraints

from markx.accounts.schemas import OtpCode
from markx.core.schemas import ApiModel
from markx.teams.staff_keys import Lost, NewKey

# A person's own name, for whoever has to recognise them.
OwnName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]


class InvitedPersonOut(ApiModel):
    """The person who accepted an invitation to a team, as its maker sees
    them before confirming (D-127). They were told so before accepting."""

    name: str | None = Field(description="As the person wrote it on their own account.")
    phone: str | None = Field(
        description="The whole number, for a shop's team (as its team list shows it). Never "
        "for MarkX's staff."
    )
    phone_last4: str | None = Field(description="The last four digits of the number, if any.")
    email: str | None = Field(
        description="The address, only once its owner has confirmed it (D-122)."
    )


class TeamInvitationOut(ApiModel):
    """An open invitation to a team, for one role (F-37, D-127). Never the
    link: MarkX keeps only a keyed hash of it."""

    id: uuid.UUID
    role: str
    status: Literal["pending", "accepted"] = Field(
        description="`pending`: nobody has accepted yet. `accepted`: one person accepted and "
        "waits for the confirmation of whoever made the link."
    )
    created_at: datetime
    expires_at: datetime = Field(
        description="The link, an acceptance and the confirmation all end here."
    )
    invited_by: str | None = Field(description="The name of whoever made the link.")
    mine: bool = Field(description="The caller made this link: only they can confirm it.")
    accepted_at: datetime | None
    accepted_by: InvitedPersonOut | None = Field(
        description="Who accepted, for whoever made the link and nobody else (`mine`)."
    )


class TeamInvitationMadeOut(ApiModel):
    """A new invitation link to a team (F-37, D-127). The link exists only
    in this answer: MarkX keeps a keyed hash of it. The person opens it,
    signs in to their own account, and accepts or declines; nobody is added
    until whoever made the link confirms the person who accepted."""

    link: str = Field(description="The one-time link to give to the person.")
    invitation: TeamInvitationOut


class TeamInvitationTokenIn(ApiModel):
    token: Annotated[str, StringConstraints(strip_whitespace=True, pattern=r"^[0-9a-f]{64}$")] = (
        Field(description="What stands after the # in the invitation link.")
    )


class TeamInvitationAcceptIn(TeamInvitationTokenIn):
    """Accept an invitation. For MarkX's staff also the person's own new
    staff password, and a code from the authenticator app they set up with
    `/me/team-invitation/staff-setup`."""

    name: OwnName | None = Field(
        default=None,
        description="The person's own name, for whoever invited them. Needed when the "
        "account has none yet (`name_required`); an account that has a name keeps it.",
    )
    password: Annotated[str, Field(max_length=200)] | None = None
    totp_code: Annotated[str, Field(max_length=12)] | None = None


class TeamInvitationViewOut(ApiModel):
    """An invitation as the invited person sees it (D-127)."""

    kind: Literal["seller_member", "staff"]
    role: str
    shop_name: str | None = Field(description="The shop, for an invitation to a shop's team.")
    seller_id: uuid.UUID | None
    invited_by: str | None = Field(description="The name of whoever made the link.")
    expires_at: datetime
    state: Literal["open", "waiting", "joined", "made_by_you"] = Field(
        description="`open`: accept or decline. `waiting`: you accepted; whoever invited you "
        "has not confirmed yet, and nothing was added to your account. `joined`: confirmed. "
        "`made_by_you`: you made this link yourself."
    )
    cannot_accept: (
        Literal["already_member", "already_staff", "staff_telegram_required", "staff_sign_in_again"]
        | None
    ) = Field(description="Why accepting would be refused, so the page says it instead.")


class StaffSetupOut(ApiModel):
    """The authenticator secret of a future member of staff, shown to them
    once, before they accept (D-127). Whoever invited them never sees it."""

    totp_secret: str
    provisioning_uri: str


# -- staff's own keys (D-151) ---------------------------------------------------------------


class StaffPasswordIn(ApiModel):
    """A new staff password (D-151)."""

    password: str = Field(min_length=1, max_length=256)
    totp_code: OtpCode
    new_password: str = Field(min_length=1, max_length=200)


class StaffCodeIn(ApiModel):
    totp_code: OtpCode


class NewAuthenticatorOut(ApiModel):
    """The key of a new authenticator (D-151): given out here, once, and never again."""

    totp_secret: str
    provisioning_uri: str
    expires_at: datetime

    @classmethod
    def of(cls, key: NewKey) -> NewAuthenticatorOut:
        return cls(
            totp_secret=key.secret, provisioning_uri=key.provisioning_uri, expires_at=key.expires_at
        )


class StaffLostIn(ApiModel):
    """What somebody of the staff lost, as the super administrator was told (D-158)."""

    lost: Lost = "authenticator"
    spoken: bool = Field(
        default=False,
        description="For `both`: whoever makes the link says that they have spoken with the "
        "person.",
    )


class AuthenticatorLinkOut(ApiModel):
    """A link for somebody of the staff who lost the authenticator, the password or both."""

    link: str
    expires_at: datetime


class AuthenticatorLinkIn(ApiModel):
    token: Annotated[str, StringConstraints(strip_whitespace=True, pattern=r"^[0-9a-f]{64}$")] = (
        Field(description="What stands after the # in the link.")
    )


class AuthenticatorLinkPasswordIn(AuthenticatorLinkIn):
    password: str | None = Field(
        default=None, min_length=1, max_length=256,
        description="The staff password; nothing from somebody who lost both.",
    )  # fmt: skip


class AuthenticatorLinkCodeIn(AuthenticatorLinkIn):
    totp_code: OtpCode
    new_password: str | None = Field(
        default=None, min_length=1, max_length=200, description="From somebody who lost both."
    )


class NewPasswordWithLinkIn(AuthenticatorLinkIn):
    totp_code: OtpCode
    new_password: str = Field(min_length=1, max_length=200)


class AuthenticatorLinkViewOut(ApiModel):
    expires_at: datetime
    lost: Lost = Field(description="What the link is for.")
