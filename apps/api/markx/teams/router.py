"""The invited person's side of an invitation to a team (F-37, D-127).

`/me/team-invitation/...`  who invites the signed-in person, to which team
                           and for which role; accept or decline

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
from markx.teams import service
from markx.teams.schemas import (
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


@router.post("/me/team-invitation/accept", response_model=TeamInvitationViewOut)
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
