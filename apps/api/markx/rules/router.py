"""Routes for the rules of MarkX (D-153).

`/rules`                       the published texts, for the links            everybody
`/rules/{kind}`                one text in one language, any version         everybody
`/seller/{id}/rules`           what this shop is asked to accept             its owner
`/admin/rules/...`             the drafts                                    any staff
                               saving and publishing          manage_staff_and_settings
"""

from __future__ import annotations

from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query, Request

from markx.accounts.deps import AnyStaff, Principal, SellerContext, require_seller, require_staff
from markx.accounts.permissions import SellerCapability, StaffCapability
from markx.core.http import Db
from markx.core.schemas import Ok
from markx.rules import service
from markx.rules.models import KINDS, RuleKind, RuleText
from markx.rules.schemas import (
    RuleAcceptIn,
    RuleAskOut,
    RuleDraftIn,
    RuleDraftOut,
    RulePublishIn,
    RuleTextOut,
    RuleVersionOut,
)

router = APIRouter(tags=["rules"])
seller_router = APIRouter(prefix="/seller", tags=["seller"])
admin_router = APIRouter(prefix="/admin/rules", tags=["admin"])

Owner = Annotated[SellerContext, Depends(require_seller(SellerCapability.CHANGE_LEGAL_DETAILS))]
SuperAdmin = Annotated[Principal, Depends(require_staff(StaffCapability.MANAGE_STAFF_AND_SETTINGS))]


def _version(row: RuleText, holding: RuleText | None) -> RuleVersionOut:
    return RuleVersionOut(
        kind=row.kind, version=row.version, holds_from=row.holds_from, published_at=row.created_at,
        holds=holding is not None and row.version == holding.version,
    )  # fmt: skip


@router.get("/rules", response_model=list[RuleVersionOut])
def read_published(db: Db) -> list[RuleVersionOut]:
    """Which texts are published, for the links to them. Empty until the first one is."""
    today = service.today()
    return [
        _version(row, row if row.holds_from <= today else None) for row in service.published(db)
    ]


@router.get("/rules/{kind}", response_model=RuleTextOut)
def read_text(
    kind: RuleKind,
    db: Db,
    lang: Literal["am", "en"] = "am",
    version: Annotated[int | None, Query(ge=1, le=100_000)] = None,
) -> RuleTextOut:
    """The version that holds, or the one asked for: older ones stay readable."""
    reading = service.read(db, kind.value, version)
    text = reading.text
    return RuleTextOut(
        **_version(text, reading.holding).model_dump(),
        body=text.body_am if lang == "am" else text.body_en,
        versions=[_version(row, reading.holding) for row in reading.all_versions],
    )


# -- a shop that is there already ----------------------------------------------------------


@seller_router.get("/{seller_id}/rules", response_model=RuleAskOut)
def read_asked(context: Owner, db: Db) -> RuleAskOut:
    text = service.asked_of_shop(db, context.seller.id)
    return RuleAskOut(
        version=text.version if text else None, holds_from=text.holds_from if text else None
    )


@seller_router.post("/{seller_id}/rules/accept", response_model=Ok)
def accept(body: RuleAcceptIn, context: Owner, request: Request, db: Db) -> Ok:
    """The owner accepts the terms for shops that hold today. Sent twice, it counts once."""
    service.accept_for_shop(
        db, context.principal.actor(request), context.principal.user.id, context.seller.id,
        body.version,
    )  # fmt: skip
    return Ok()


# -- the staff area ------------------------------------------------------------------------


def _draft(db: Db, kind: str) -> RuleDraftOut:
    draft = service.draft(db, kind)
    every = service.versions(db, kind)
    today = service.today()
    holding = next((row for row in every if row.holds_from <= today), None)
    return RuleDraftOut(
        kind=kind, body_en=draft.body_en, body_am=draft.body_am, revision=draft.revision,
        updated_at=draft.updated_at, updated_by=draft.updated_by,
        gaps_en=service.gaps(draft.body_en), gaps_am=service.gaps(draft.body_am),
        versions=[_version(row, holding) for row in every],
    )  # fmt: skip


@admin_router.get("", response_model=list[RuleDraftOut])
def read_drafts(_staff: AnyStaff, db: Db) -> list[RuleDraftOut]:
    """The four texts as they are being written, each with its published versions."""
    return [_draft(db, kind) for kind in KINDS]


@admin_router.get("/{kind}", response_model=RuleDraftOut)
def read_draft(kind: RuleKind, _staff: AnyStaff, db: Db) -> RuleDraftOut:
    return _draft(db, kind.value)


@admin_router.put("/{kind}", response_model=RuleDraftOut)
def save_draft(
    kind: RuleKind, body: RuleDraftIn, staff: SuperAdmin, request: Request, db: Db
) -> RuleDraftOut:
    """Saves the text. Nobody but staff sees anything of it."""
    service.save_draft(
        db, staff.actor(request), kind.value,
        body_en=body.body_en, body_am=body.body_am, revision=body.revision,
    )  # fmt: skip
    return _draft(db, kind.value)


@admin_router.post("/{kind}/publish", response_model=RuleDraftOut)
def publish(
    kind: RuleKind, body: RulePublishIn, staff: SuperAdmin, request: Request, db: Db
) -> RuleDraftOut:
    """Publishes the text as it was saved, in both languages, from the given day on."""
    service.publish(
        db, staff.actor(request), kind.value, revision=body.revision, holds_from=body.holds_from
    )
    return _draft(db, kind.value)
