"""What the Help page and the guide for shops say in numbers (D-118, D-142): public, no
personal data.

Every number in their sentences comes from here, and here from where the rule itself is
read: a setting, a fee rule, or the constant the code uses. So a sentence changes with
its rule and cannot fall behind it.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from fastapi import APIRouter

from markx.accounts import passwords, telegram_removal
from markx.billing import founding
from markx.billing import payments as bill_payments
from markx.billing import service as billing
from markx.core import settings_store
from markx.core.http import Db
from markx.delivery.models import MAX_HANDOVER_ATTEMPTS
from markx.delivery.ways import markx_parts
from markx.exports.service import MAX_DAYS as EXPORT_DAYS
from markx.offers.reminders import warn_days
from markx.offers.service import MADE_TO_ORDER_MAX_DAYS
from markx.orders import limits, settling
from markx.orders.paying import ANSWER_AFTER_END, LOOK_AGAIN_AFTER
from markx.orders.received import ANSWER_WITHIN
from markx.sellers.service import DOCUMENT_LINK_SECONDS

from .schemas import HelpOut

router = APIRouter(tags=["help"])

# The field of the answer, and the setting it is.
_SETTINGS = {
    "response_window_minutes": "orders.response_window_minutes",
    "response_reminder_minutes": "orders.response_reminder_minutes",
    "after_opening_minutes": "orders.after_opening_minutes",
    "business_open_hour": "orders.business_open_hour",
    "business_close_hour": "orders.business_close_hour",
    "fulfilment_days": "orders.fulfilment_hold_days",
    "problem_window_hours": "orders.problem_window_hours",
    "digital_silence_hours": "orders.digital_silence_hours",
    "cancellations_before_pause": "orders.cancellations_before_cooldown",
    "cancellation_pause_hours": "orders.cancellation_cooldown_hours",
    "price_hidden_after_days": "offers.stale_after_days",
    "price_sinks_after_days": "offers.sink_after_days",
    "photos_at_most": "images.max_catalogue_per_product",
    "level_to_be_seen": "sellers.min_level_to_publish",
    "bill_due_days": "billing.due_days",
    "bill_pause_after_days": "billing.pause_after_days",
    "telegram_sign_in_minutes": "auth.telegram_sign_in_minutes",
    "telegram_removal_wait_days": "auth.email_reset_telegram_block_days",
}
_SWITCHES = {
    "individuals_may_sell": "sellers.individual_enabled",
    "sellers_by_invitation": "sellers.invite_only",
    "guests_may_order": "guest_checkout.enabled",
    "guests_may_collect": "guest_checkout.shop_collection",
}


@router.get("/help", response_model=HelpOut)
def read_help(db: Db) -> HelpOut:
    """How to reach MarkX for help, and the numbers of its rules (D-118, D-142)."""
    contact = settings_store.get_setting(db, "support.contact")
    now = datetime.now(UTC)
    fee = billing.rule_in_force(db, now)
    free = founding.offered(db, now)
    parts = markx_parts(db)
    guest = limits.room(db, new=True, known=False, confirmed=False)
    return HelpOut(
        support_contact=contact.strip() if isinstance(contact, str) else "",
        **{field: settings_store.get_int(db, key) for field, key in _SETTINGS.items()},
        **{field: settings_store.get_bool(db, key) for field, key in _SWITCHES.items()},
        handover_attempts=MAX_HANDOVER_ATTEMPTS,
        problem_answer_hours=settling.ANSWER_WITHIN // timedelta(hours=1),
        problem_do_days=settling.DO_WITHIN.days,
        problem_silent_days=settling.SILENT_AFTER.days,
        price_warning_days=warn_days(settings_store.get_int(db, "offers.stale_after_days")),
        # A guest is held to the limits of somebody whose number nobody has confirmed (D-108, D-215).
        guest_order_at_most_santim=guest.at_most,
        guest_open_orders=guest.open_orders,
        guest_pieces_of_product=guest.of_product or 0,
        guest_pieces_of_shop=guest.of_shop or 0,
        confirmed_order_at_most_santim=guest.confirmed_at_most or guest.at_most,
        confirmed_open_orders=guest.confirmed_orders or guest.open_orders,
        emails_are_sent=passwords.email_goes_out(db),
        longest_wait_days=settings_store.get_int(db, "orders.longest_wait_days"),
        away_days_at_most=settings_store.get_int(db, "sellers.away_at_most_days"),
        markx_delivery_prices="none" if not any(parts) else "everywhere" if all(parts) else "some",
        delivery_at_most_santim=settings_store.get_int(db, "delivery.max_fee_santim"),
        questions_a_day=settings_store.get_int(db, "questions.per_person_a_day"),
        question_asker_days=settings_store.get_int(db, "questions.asker_kept_days"),
        question_waits_hours=settings_store.get_int(db, "questions.waits_after_hours"),
        away_after_unanswered=settings_store.get_int(db, "sellers.away_after_unanswered"),
        received_answer_days=ANSWER_WITHIN.days,
        telegram_removal_days=telegram_removal.WAIT.days,
        fee_rate_bps=fee.rate_bps if fee else None,
        fee_cap_santim=fee.cap_santim if fee else None,
        free_months=free[0] if free else None,
        free_months_last_day=free[1] if free else None,
        bill_rest_days=bill_payments.REST_WITHIN.days,
        digital_answer_days=ANSWER_AFTER_END.days,
        digital_look_again_days=LOOK_AGAIN_AFTER.days,
        made_to_order_days_at_most=MADE_TO_ORDER_MAX_DAYS,
        document_link_minutes=DOCUMENT_LINK_SECONDS // 60,
        export_days_at_most=EXPORT_DAYS,
        telegram_proof_minutes=passwords.TELEGRAM_PROOF_MINUTES,
        wrong_checks_days=passwords.WRONG_CHECKS_SHOWN.days,
    )
