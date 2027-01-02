"""The numbers of the guide for shops and of the Help page are the rules' own (D-142).

Every test here fails on the code before D-142.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from sqlalchemy.orm import Session as DbSession

from markx.accounts.models import StaffRole
from markx.accounts.passwords import TELEGRAM_PROOF_MINUTES, WRONG_CHECKS_SHOWN
from markx.accounts.telegram_removal import WAIT
from markx.billing.payments import REST_WITHIN
from markx.core import settings_store
from markx.core.config import get_config
from markx.delivery.models import MAX_HANDOVER_ATTEMPTS
from markx.exports.service import MAX_DAYS
from markx.offers.service import MADE_TO_ORDER_MAX_DAYS
from markx.orders import settling
from markx.orders.deadlines import ADDIS_ABABA
from markx.orders.paying import ANSWER_AFTER_END, LOOK_AGAIN_AFTER
from markx.orders.received import ANSWER_WITHIN
from markx.sellers.service import DOCUMENT_LINK_SECONDS
from tests.conftest import ApiClient
from tests.factories import staff_client


def _help() -> dict[str, Any]:
    answer = ApiClient().get("/help")
    assert answer.status_code == 200
    return dict(answer.json())


# Written out here and not read from the router: which rule each number is.
SETTINGS = {
    "response_window_minutes": "orders.response_window_minutes",
    "response_reminder_minutes": "orders.response_reminder_minutes",
    "after_opening_minutes": "orders.after_opening_minutes",
    "business_open_hour": "orders.business_open_hour",
    "longest_wait_days": "orders.longest_wait_days",
    "away_days_at_most": "sellers.away_at_most_days",
    "delivery_at_most_santim": "delivery.max_fee_santim",
    "away_after_unanswered": "sellers.away_after_unanswered",
    "questions_a_day": "questions.per_person_a_day",
    "question_asker_days": "questions.asker_kept_days",
    "question_waits_hours": "questions.waits_after_hours",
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
    # Of somebody whose number nobody has confirmed (D-215).
    "guest_pieces_of_product": "orders.max_unconfirmed_units_per_offer",
    "guest_pieces_of_shop": "orders.max_unconfirmed_units_per_seller",
    "telegram_removal_wait_days": "auth.email_reset_telegram_block_days",
}
SWITCHES = {
    "individuals_may_sell": "sellers.individual_enabled",
    "sellers_by_invitation": "sellers.invite_only",
    "guests_may_order": "guest_checkout.enabled",
    "guests_may_collect": "guest_checkout.shop_collection",
}
OTHERS = {
    "support_contact", "handover_attempts", "received_answer_days", "telegram_removal_days",
    "price_warning_days", "guest_order_at_most_santim", "guest_open_orders", "fee_rate_bps",
    "confirmed_order_at_most_santim", "confirmed_open_orders",  # once it is confirmed (D-215)
    "fee_cap_santim", "free_months", "free_months_last_day", "emails_are_sent",
    # Older texts, which had their number written into them until D-145.
    "digital_answer_days", "digital_look_again_days", "made_to_order_days_at_most",
    "document_link_minutes", "export_days_at_most", "telegram_proof_minutes", "wrong_checks_days",
    "bill_rest_days", "problem_answer_hours", "problem_do_days", "problem_silent_days",
    "markx_delivery_prices",  # where staff have set one, in Addis Ababa (D-182)
}  # fmt: skip


def test_each_number_changes_with_its_own_setting_and_alone(db: DbSession) -> None:
    before = _help()
    assert set(before) == {*SETTINGS, *SWITCHES, *OTHERS}  # nothing else is public
    for field, key in SETTINGS.items():
        spec = settings_store.SETTINGS[key]
        assert before[field] == spec.default, field
        for other in (spec.minimum, spec.maximum):
            settings_store.set_setting(db, key, other)
            db.commit()
            now = _help()
            changed = {name for name in now if now[name] != before[name]}
            # How long a price may stand also says how often a shop is warned before.
            assert changed <= {field, *(["price_warning_days"] if "stale" in key else [])}, field
            assert now[field] == other, field
        settings_store.set_setting(db, key, spec.default)
        db.commit()
    for field, key in SWITCHES.items():
        settings_store.set_setting(db, key, not before[field])
        db.commit()
        assert _help() == {**before, field: not before[field]}
        settings_store.set_setting(db, key, before[field])
        db.commit()


def test_what_is_fixed_in_the_code_is_said_as_the_code_has_it(db: DbSession) -> None:
    said = _help()
    assert said["handover_attempts"] == MAX_HANDOVER_ATTEMPTS
    assert said["telegram_removal_days"] == WAIT.days
    assert said["received_answer_days"] == ANSWER_WITHIN.days
    assert said["bill_rest_days"] == REST_WITHIN.days
    assert timedelta(hours=said["problem_answer_hours"]) == settling.ANSWER_WITHIN
    assert said["problem_do_days"] == settling.DO_WITHIN.days
    assert said["problem_silent_days"] == settling.SILENT_AFTER.days
    assert said["digital_answer_days"] == ANSWER_AFTER_END.days
    assert said["digital_look_again_days"] == LOOK_AGAIN_AFTER.days
    assert said["made_to_order_days_at_most"] == MADE_TO_ORDER_MAX_DAYS
    assert said["document_link_minutes"] * 60 == DOCUMENT_LINK_SECONDS
    assert said["export_days_at_most"] == MAX_DAYS
    assert said["telegram_proof_minutes"] == TELEGRAM_PROOF_MINUTES
    assert said["wrong_checks_days"] == WRONG_CHECKS_SHOWN.days
    for days, warned in ((14, [3, 1]), (3, [1]), (2, [1])):
        settings_store.set_setting(db, "offers.stale_after_days", days)
        db.commit()
        assert _help()["price_warning_days"] == warned


def test_a_guest_is_held_to_the_smaller_limit(db: DbSession) -> None:
    pairs = (
        ("guest_open_orders", "risk.new_account_max_open_orders", "orders.max_open_direct_orders"),
        ("guest_order_at_most_santim", "risk.new_account_max_order_value_santim",
         "orders.max_order_value_santim"),
    )  # fmt: skip
    for field, new_buyer, everybody in pairs:
        low = settings_store.SETTINGS[new_buyer].minimum
        assert low is not None
        for one, two in ((low + 1, low + 2), (low + 2, low + 1)):
            settings_store.set_setting(db, new_buyer, one)
            settings_store.set_setting(db, everybody, two)
            db.commit()
            assert _help()[field] == low + 1, field


def test_a_link_by_email_is_named_only_where_emails_go_out(
    db: DbSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert _help()["emails_are_sent"] is False  # the tests' server has no mail server
    monkeypatch.setattr(type(get_config()), "email_on", property(lambda self: True))
    assert _help()["emails_are_sent"] is True
    settings_store.set_setting(db, "email.daily_total", 0)
    db.commit()
    assert _help()["emails_are_sent"] is False


def test_the_fee_is_the_rule_in_force(db: DbSession) -> None:
    def named() -> tuple[Any, Any]:
        said = _help()
        return said["fee_rate_bps"], said["fee_cap_santim"]

    assert named() == (None, None)  # the tests' database has no rule yet
    admin = staff_client(db, "0911990091", StaffRole.SUPER_ADMIN)
    for rate, cap in ((300, 150_000), (250, None)):
        rule = {"rate_bps": rate, "cap_santim": cap}
        assert admin.post("/admin/fees/rules", json=rule).status_code == 201
        assert named() == (rate, cap)


def test_free_months_are_named_while_a_shop_still_gets_them(db: DbSession) -> None:
    today = datetime.now(UTC).astimezone(ADDIS_ABABA).date()

    def named(last_day: Any, months: int = 3) -> tuple[Any, Any]:
        settings_store.set_setting(db, "billing.founding_period_ends", last_day.isoformat())
        settings_store.set_setting(db, "billing.founding_free_months", months)
        db.commit()
        said = _help()
        return said["free_months"], said["free_months_last_day"]

    assert named(today) == (3, today.isoformat())  # the last day counts
    assert named(today, 4) == (4, today.isoformat())
    assert named(today - timedelta(days=1)) == (None, None)
    assert named(today + timedelta(days=30), 0) == (None, None)
