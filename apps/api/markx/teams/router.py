"""The invited person's side of an invitation to a team (F-37, D-127).

`/me/team-invitation/...`  who invites the signed-in person, to which team
                           and for which role; accept or decline

`/me/staff-authenticator/...`  a new authenticator or staff password by a link, for
                               somebody of MarkX's staff who lost theirs (D-151, D-158)

The inviter's side stands with the team it is for: `/seller/{seller_id}/
invitations` (`markx.sellers.router`) and `/admin/staff/invitations`
(`markx.admin.router`). The token travels in the body, never in an address,
so no server log keeps it.
"""

from __future__ import annotations

from fastapi import APIRouter, Request

from markx.accounts.deps import CurrentPrincipal
from markx.core.http import Db
from markx.core.schemas import Ok
from markx.core.turns.queue import InOwnTurn
from markx.teams import service, staff_keys
from markx.teams.schemas import (
    AuthenticatorLinkCodeIn,
    AuthenticatorLinkIn,
    AuthenticatorLinkPasswordIn,
    AuthenticatorLinkViewOut,
    NewAuthenticatorOut,
    NewPasswordWithLinkIn,
    StaffSetupOut,
    TeamInvitationAcceptIn,
    TeamInvitationTokenIn,
    TeamInvitationViewOut,
)

router = APIRouter(tags=["me"])


def _invitation_out(seen: service.View) -> TeamInvitationViewOut:
    row = seen.invitation
    return TeamInvitationViewOut.model_validate(
        {
            "kind": row.kind,
            "role": row.role,
            "shop_name": seen.shop_name,
            "seller_id": row.seller_id,
            "invited_by": seen.invited_by,
            "expires_at": row.expires_at,
            "state": seen.state,
            "cannot_accept": seen.cannot_accept,
        }
    )


@router.post("/me/team-invitation/view", response_model=TeamInvitationViewOut)
def see_team_invitation(
    body: TeamInvitationTokenIn, principal: CurrentPrincipal, db: Db
) -> TeamInvitationViewOut:
    """Who invites the signed-in person, to which team and for which role
    (F-37, D-127). Every link that no longer works, for whatever reason,
    gives one answer: `invitation_ended`."""
    return _invitation_out(service.view(db, principal.user, principal.session, body.token))


@router.post("/me/team-invitation/staff-setup", response_model=StaffSetupOut)
def set_up_staff_sign_in(
    body: TeamInvitationTokenIn, principal: CurrentPrincipal, db: Db
) -> StaffSetupOut:
    """A new authenticator secret for an invitation to MarkX's staff, before
    accepting it: shown to the invited person only, once. Asking again ends
    the one before. Accepting then needs a code from it."""
    secret, uri = service.staff_setup(db, principal.user, principal.session, body.token)
    return StaffSetupOut(totp_secret=secret, provisioning_uri=uri)


@router.post(
    "/me/team-invitation/accept", response_model=TeamInvitationViewOut, dependencies=[InOwnTurn]
)
def accept_team_invitation(
    body: TeamInvitationAcceptIn, request: Request, principal: CurrentPrincipal, db: Db
) -> TeamInvitationViewOut:
    """Accept the invitation. Nothing is added to the account yet: whoever
    made the link sees the person's name (and number, for a shop's team)
    and confirms. For MarkX's staff also `password` and `totp_code`."""
    return _invitation_out(
        service.accept(
            db, principal.actor(request), principal.user, principal.session, body.token,
            name=body.name, password=body.password, totp_code=body.totp_code,
        )
    )  # fmt: skip


@router.post("/me/team-invitation/decline", response_model=Ok)
def decline_team_invitation(
    body: TeamInvitationTokenIn, request: Request, principal: CurrentPrincipal, db: Db
) -> Ok:
    """Decline the invitation, or take an acceptance back while it waits.
    The link is used up either way, and nothing is added."""
    service.decline(db, principal.actor(request), principal.user, principal.session, body.token)
    return Ok()


# -- a new authenticator by a link, for somebody of the staff who lost it (D-151) -----------


@router.post("/me/staff-authenticator/view", response_model=AuthenticatorLinkViewOut)
def see_authenticator_link(
    body: AuthenticatorLinkIn, principal: CurrentPrincipal, db: Db
) -> AuthenticatorLinkViewOut:
    """Whether the link opens something for the signed-in person, and until when. Every link
    that does not, for whatever reason, gives one answer: `authenticator_link_ended`."""
    until, lost = staff_keys.look(db, principal.user, principal.session, body.token)
    return AuthenticatorLinkViewOut.model_validate({"expires_at": until, "lost": lost})


@router.post(
    "/me/staff-authenticator/begin", response_model=NewAuthenticatorOut, status_code=201, dependencies=[InOwnTurn])  # fmt: skip
def begin_authenticator_with_link(
    body: AuthenticatorLinkPasswordIn, request: Request, principal: CurrentPrincipal, db: Db
) -> NewAuthenticatorOut:
    """The staff password, and then the key of a new authenticator, shown only here. Who lost
    both gives none: the new one comes with the first code (`confirm`)."""
    key = staff_keys.begin_with_link(
        db, principal.actor(request), principal.user, principal.session, body.token,
        password=body.password,
    )  # fmt: skip
    return NewAuthenticatorOut.of(key)


@router.post("/me/staff-authenticator/confirm", response_model=Ok, dependencies=[InOwnTurn])
def confirm_authenticator_with_link(
    body: AuthenticatorLinkCodeIn, request: Request, principal: CurrentPrincipal, db: Db
) -> Ok:
    """A code from the new authenticator: it counts from now on, the link is used up, and
    every other sign-in of the person ends. They then sign in as staff do."""
    staff_keys.finish_with_link(
        db, principal.actor(request), principal.user, principal.session, body.token,
        totp_code=body.totp_code, new_password=body.new_password,
    )  # fmt: skip
    return Ok()


@router.post("/me/staff-authenticator/password", response_model=Ok, dependencies=[InOwnTurn])
def change_password_with_link(
    body: NewPasswordWithLinkIn, request: Request, principal: CurrentPrincipal, db: Db
) -> Ok:
    """For somebody who forgot the staff password (D-158): a code from their authenticator and
    a new password. The link is used up, and every other sign-in of the person ends."""
    staff_keys.change_password_with_link(
        db, principal.actor(request), principal.user, principal.session, body.token,
        totp_code=body.totp_code, new_password=body.new_password,
    )  # fmt: skip
    return Ok()
