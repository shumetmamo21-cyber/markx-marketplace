"""The Help page's changeable facts (D-118): public, no personal data."""

from __future__ import annotations

from fastapi import APIRouter

from markx.core import settings_store
from markx.core.http import Db

from .schemas import HelpOut

router = APIRouter(tags=["help"])


@router.get("/help", response_model=HelpOut)
def read_help(db: Db) -> HelpOut:
    """How to reach MarkX for help, and the time a buyer has to report a problem (D-118)."""
    contact = settings_store.get_setting(db, "support.contact")
    return HelpOut(
        support_contact=contact.strip() if isinstance(contact, str) else "",
        problem_window_hours=settings_store.get_int(db, "orders.problem_window_hours"),
    )
