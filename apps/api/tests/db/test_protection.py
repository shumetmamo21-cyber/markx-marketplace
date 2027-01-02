"""Rules the database enforces by itself (blueprint F.3, G.8).

These tests bypass the application on purpose. They connect as each of the
three roles and try to break a rule with plain SQL, because a rule that only
application code enforces is not a rule.
"""

from __future__ import annotations

import re
import uuid

import pytest
from sqlalchemy import Engine, text
from sqlalchemy.exc import DBAPIError, IntegrityError, ProgrammingError
from sqlalchemy.orm import Session

from markx.audit import service as audit
from markx.core.db import get_engine
from markx.core.ids import uuid7

APPEND_ONLY = (
    "audit_log",
    "order_status_events",
    "offer_price_history",
    "inventory_movements",
    "tracking_events",
    "ledger_transactions",
    "ledger_entries",
    # What was published for everybody, and who accepted it (D-153).
    "rule_texts",
    "rule_acceptances",
    # What shops paid MarkX, and what was too much of it (D-175).
    "seller_bill_payments",
    "seller_bill_carried",
)


def _audit_row(db: Session) -> None:
    audit.record(
        db, actor_type="system", actor_user_id=None, action="test.event",
        target_type="thing", target_id="1", before={"a": 1}, after={"a": 2},
    )  # fmt: skip
    db.commit()


# ------------------------------------------------------------------ audit log


def test_the_application_role_can_add_audit_rows(db: Session) -> None:
    _audit_row(db)
    assert db.execute(text("select count(*) from audit_log")).scalar_one() == 1


@pytest.mark.parametrize(
    "statement",
    [
        "update audit_log set action = 'rewritten'",
        "delete from audit_log",
        "truncate audit_log",
    ],
)
def test_the_application_role_cannot_rewrite_the_audit_log(db: Session, statement: str) -> None:
    """Blueprint P2: the database refuses an update or delete of an audit row
    by the application role."""
    _audit_row(db)
    with get_engine().connect() as connection, pytest.raises(ProgrammingError) as excinfo:
        connection.execute(text(statement))
    assert "permission denied" in str(excinfo.value)
    assert db.execute(text("select action from audit_log")).scalar_one() == "test.event"


@pytest.mark.parametrize(
    "statement", ["update audit_log set action = 'x'", "delete from audit_log"]
)
def test_not_even_the_schema_owner_can_rewrite_the_audit_log(
    db: Session, migrator_engine: Engine, statement: str
) -> None:
    _audit_row(db)
    with migrator_engine.connect() as connection, pytest.raises(DBAPIError) as excinfo:
        connection.execute(text(statement))
    assert "append-only" in str(excinfo.value)
    assert db.execute(text("select action from audit_log")).scalar_one() == "test.event"


@pytest.mark.parametrize("table", APPEND_ONLY)
def test_history_tables_grant_no_update_or_delete_to_the_application(
    migrator_engine: Engine, table: str
) -> None:
    with migrator_engine.connect() as connection:
        privileges = set(
            connection.execute(
                text(
                    "select privilege_type from information_schema.role_table_grants "
                    "where grantee = 'markx_app' and table_name = :table"
                ),
                {"table": table},
            ).scalars()
        )
    assert privileges == {"SELECT", "INSERT"}


@pytest.mark.parametrize("table", APPEND_ONLY)
def test_every_history_table_has_the_append_only_trigger(
    migrator_engine: Engine, table: str
) -> None:
    with migrator_engine.connect() as connection:
        triggers = (
            connection.execute(
                text(
                    "select tgname from pg_trigger where tgrelid = cast(:table as regclass) "
                    "and not tgisinternal and tgname like '%append_only'"
                ),
                {"table": table},
            )
            .scalars()
            .all()
        )
    assert triggers == [f"trg_{table}_append_only"]


# --------------------------------------------------------------------- ledger


def _account(connection, code: str) -> uuid.UUID:  # type: ignore[no-untyped-def]
    account_id = uuid7()
    connection.execute(
        text(
            "insert into ledger_accounts (id, code, kind, name) values (:id, :code, 'asset', :code)"
        ),
        {"id": account_id, "code": code},
    )
    return account_id


def _post(connection, entries: list[tuple[uuid.UUID, str, int]]) -> uuid.UUID:  # type: ignore[no-untyped-def]
    txn_id = uuid7()
    connection.execute(
        text(
            "insert into ledger_transactions (id, idempotency_key, kind, reference_type, reference_id) "
            "values (:id, :key, 'test', 'test', :id)"
        ),
        {"id": txn_id, "key": str(txn_id)},
    )
    for account_id, direction, amount in entries:
        connection.execute(
            text(
                "insert into ledger_entries (id, transaction_id, account_id, direction, amount_santim) "
                "values (:id, :txn, :account, :direction, :amount)"
            ),
            {
                "id": uuid7(),
                "txn": txn_id,
                "account": account_id,
                "direction": direction,
                "amount": amount,
            },
        )
    return txn_id


def test_a_balanced_ledger_transaction_commits() -> None:
    with get_engine().begin() as connection:
        a, b = _account(connection, "a"), _account(connection, "b")
        _post(connection, [(a, "debit", 265_000), (b, "credit", 265_000)])
    with get_engine().connect() as connection:
        assert connection.execute(text("select count(*) from ledger_entries")).scalar_one() == 2


def test_a_split_across_three_accounts_commits() -> None:
    # Blueprint G.10: goods 2,500 + delivery 150 at a 7% fee.
    with get_engine().begin() as connection:
        held = _account(connection, "buyer_funds_held")
        seller = _account(connection, "seller_payable")
        fee = _account(connection, "commission_income")
        delivery = _account(connection, "delivery_payable")
        _post(
            connection,
            [
                (held, "debit", 265_000),
                (seller, "credit", 232_500),
                (fee, "credit", 17_500),
                (delivery, "credit", 15_000),
            ],
        )


@pytest.mark.parametrize(
    "entries",
    [
        [("debit", 100), ("credit", 99)],  # one santim out
        [("debit", 100), ("debit", 100)],  # no credit side
        [("debit", 100)],  # a single entry
        [],  # no entries at all
    ],
)
def test_an_unbalanced_ledger_transaction_is_refused_at_commit(
    entries: list[tuple[str, int]],
) -> None:
    connection = get_engine().connect()
    transaction = connection.begin()
    a, b = _account(connection, "a"), _account(connection, "b")
    _post(
        connection,
        [((a, b)[i % 2], direction, amount) for i, (direction, amount) in enumerate(entries)],
    )
    with pytest.raises(IntegrityError) as excinfo:
        transaction.commit()
    assert "is not balanced" in str(excinfo.value)
    connection.close()
    with get_engine().connect() as check:
        assert check.execute(text("select count(*) from ledger_transactions")).scalar_one() == 0
        assert check.execute(text("select count(*) from ledger_entries")).scalar_one() == 0


def test_ledger_amounts_must_be_positive() -> None:
    with get_engine().connect() as connection:
        connection.begin()
        a, b = _account(connection, "a"), _account(connection, "b")
        with pytest.raises(IntegrityError) as excinfo:
            _post(connection, [(a, "debit", 0), (b, "credit", 0)])
        assert "amount_positive" in str(excinfo.value)


def test_a_ledger_entry_cannot_be_changed_after_it_is_written(migrator_engine: Engine) -> None:
    with get_engine().begin() as connection:
        a, b = _account(connection, "a"), _account(connection, "b")
        _post(connection, [(a, "debit", 500), (b, "credit", 500)])
    for engine, expected in ((get_engine(), "permission denied"), (migrator_engine, "append-only")):
        for statement in (
            "update ledger_entries set amount_santim = 1",
            "delete from ledger_entries",
        ):
            with engine.connect() as connection, pytest.raises(DBAPIError) as excinfo:
                connection.execute(text(statement))
            assert expected in str(excinfo.value)


def test_a_ledger_idempotency_key_is_used_once() -> None:
    with get_engine().begin() as connection:
        a, b = _account(connection, "a"), _account(connection, "b")
        txn_id = _post(connection, [(a, "debit", 500), (b, "credit", 500)])
    with get_engine().connect() as connection:
        connection.begin()
        with pytest.raises(IntegrityError) as excinfo:
            connection.execute(
                text(
                    "insert into ledger_transactions (id, idempotency_key, kind, reference_type, reference_id) "
                    "values (:id, :key, 'test', 'test', :id)"
                ),
                {"id": uuid7(), "key": str(txn_id)},
            )
        assert "uq_ledger_transactions_idempotency_key" in str(excinfo.value)


# ---------------------------------------------------------------------- roles


def test_the_application_role_cannot_change_the_schema() -> None:
    for statement in (
        "create table sneaky (id int)",
        "drop table users",
        "alter table users add column backdoor text",
        "drop trigger trg_audit_log_append_only on audit_log",
        "alter table audit_log disable trigger all",
    ):
        with get_engine().connect() as connection, pytest.raises(ProgrammingError):
            connection.execute(text(statement))


def test_the_readonly_role_reads_business_data_but_writes_nothing(readonly_engine: Engine) -> None:
    with readonly_engine.connect() as connection:
        assert connection.execute(text("select count(*) from products")).scalar_one() == 0
        assert connection.execute(text("select count(*) from orders")).scalar_one() == 0
    for statement in (
        "insert into brands (id, slug, name) values (gen_random_uuid(), 'x', 'X')",
        "update users set name = 'x'",
        "delete from products",
    ):
        with readonly_engine.connect() as connection, pytest.raises(ProgrammingError) as excinfo:
            connection.execute(text(statement))
        assert "permission denied" in str(excinfo.value)


@pytest.mark.parametrize(
    "table", ["sessions", "otp_challenges", "otp_locks", "staff_members", "seller_payout_accounts"]
)
def test_the_readonly_role_cannot_read_credentials(readonly_engine: Engine, table: str) -> None:
    with readonly_engine.connect() as connection, pytest.raises(ProgrammingError) as excinfo:
        connection.execute(text(f"select * from {table} limit 1"))
    assert "permission denied" in str(excinfo.value)


# D-133: what the role for analysis reads, table by table. A new table is
# readable by it unless its migration says otherwise, so whoever adds one
# writes it here, in one list or the other, after thinking about it.
READ_FOR_FIGURES = frozenset(
    [
        "alembic_version",
        "analytics_events",
        "attribute_option_translations",
        "attribute_options",
        "attribute_translations",
        "attributes",
        "audit_log",
        "backup_minutes",
        "backup_runs",
        "brands",
        "cart_items",
        "carts",
        "categories",
        "category_attributes",
        "category_translations",
        "commission_rules",
        "delivery_areas",
        "delivery_rates",
        "delivery_zones",
        "dispute_cases",
        "dispute_items",
        "dispute_messages",
        "dispute_replaced_items",
        "fee_charges",
        "gate_photos",
        "inventory",
        "inventory_movements",
        "inventory_reservations",
        "ledger_accounts",
        "ledger_entries",
        "ledger_transactions",
        "notification_deliveries",
        "notifications",
        "offer_price_history",
        "offers",
        "ops_alerts",
        "order_items",
        "order_status_events",
        "orders",
        "payment_attempts",
        "payment_intents",
        "price_reminder_offers",
        "price_reminders",
        "problem_photos",
        "product_aliases",
        "product_images",
        "product_questions",
        "product_requests",
        "product_wishes",
        "product_translations",
        "product_variants",
        "products",
        "rate_limit_counters",
        "rating_summaries",
        "phone_confirmations",
        "received_questions",
        "regions",
        "kept_orders",
        "kept_order_news",
        "reports",
        "rest_day_news",
        "rest_days",
        "restricted_terms",
        "reviews",
        "scheduled_jobs",
        "search_documents",
        "search_queries",
        "search_shop_words",
        "search_synonyms",
        "search_words",
        "seller_bill_carried",
        "seller_bill_claims",
        "seller_bill_lines",
        "seller_bill_more_time",
        "seller_bill_payments",
        "seller_bills",
        "seller_documents",
        "seller_members",
        "seller_order_reminders",
        "seller_orders",
        "seller_weekly_reports",
        "sellers",
        "settings",
        "shipments",
        "shop_deliveries",  # where a shop sends, as every buyer reads it (D-180)
        "shop_delivery_prices",
        "shop_rest_days",
        "staff_events",  # which shop or order, and when: nothing about a person (D-146)
        "staff_notice_events",
        "staff_notices",
        "stores",
        "telegram_app_state",  # whether the bot is prepared: nothing about a person (D-202)
        "telegram_updates",
        "towns",
        "tracking_events",
    ]
)
HIDDEN_FROM_ANALYSIS = frozenset(
    [
        "account_invitations",
        "account_recovery_codes",
        "addresses",
        "amharic_reader_links",
        "amharic_readings",
        "data_request_answers",
        "data_requests",
        "digital_assets",
        "digital_payments",
        "email_links",
        "email_messages",
        "known_browsers",
        "launch_words",
        "order_email_refusals",
        "order_messages",
        "otp_challenges",
        "otp_locks",
        "outbox",
        "payment_claims",
        "account_deletions",  # who asked to be deleted (D-204)
        "google_sign_ins",  # whose Google account it is, while somebody signs in (D-205)
        # A shop's own posts on their way to becoming goods, with Telegram accounts and channels (D-210).
        "brought_channels",
        "brought_for",
        "brought_messages",
        "brought_photos",
        "brought_posts",
        "brought_terms",
        "number_proofs",  # a number that Telegram confirmed for an order (D-208)
        "hidden_shops",  # what one person does not want to see (D-216)
        "hidden_writers",
        "buyer_refusals",  # from whom a shop takes no orders
        "people_refused",  # who was turned away, as a hash of one day (D-208)
        "phones",  # where a browser is reached, and for whose account (D-203)
        "rider_links",
        "rule_acceptances",
        "rule_drafts",
        "rule_tellings",
        "rule_texts",
        "seller_buyer_payment_accounts",
        "seller_invitations",
        "seller_payout_accounts",
        "sessions",
        "sms_messages",
        "staff_key_setups",
        "staff_members",
        "team_invitations",
        "telegram_app_visits",  # whose Telegram a page is open in, and the number (D-202)
        "telegram_init_data_uses",
        "telegram_link_tokens",
        "telegram_removals",
        "telegram_sign_ins",
        "users",
    ]
)


# In those tables, what says who somebody is, how to reach them, where they live
# or what they wrote. A table with a column here is granted column by column, so
# a column added to it later is hidden until a migration grants it.
HIDDEN_COLUMNS = {
    "audit_log": {"before", "after", "ip"},
    "cart_items": {"note"},
    "carts": {"anon_token_hash"},
    "dispute_cases": {"description", "decision_reason", "way_reason", "shop_reason"},
    "dispute_messages": {"body"},
    "dispute_replaced_items": {"key_encrypted"},
    "fee_charges": {"reversal_note"},
    "gate_photos": {"file_key"},
    "notifications": {"params"},
    "order_items": {"buyer_note", "serial_number", "digital_key_encrypted"},
    "order_status_events": {"reason"},
    "orders": {
        "address_snapshot", "guest_phone", "guest_network_hash", "guest_browser_hash",
        "buyer_network_hash", "idempotency_key",
        "browser_hash", "confirmed_phone_hash", "number_confirmed",  # D-208
    },
    "payment_attempts": {"provider_reference", "raw_result"},
    "problem_photos": {"file_key"},
    # Who asked, what was written, and why staff took it down (D-172).
    "product_questions": {
        "asker_user_id", "body", "answer", "answered_by_user_id", "taken_down_by_user_id",
        "taken_down_reason", "idempotency_key", "answered_at", "wait_told_at",
    },
    "product_requests": {"contact_phone", "note", "answer_note", "asker_hash", "query"},
    "rate_limit_counters": {"bucket"},
    "kept_orders": {"telegram_id", "phone_id", "email", "email_ref", "address_refs"},
    # Whom staff reached, at which number, and who they were (D-183).
    "phone_confirmations": {"reached", "phone", "confirmed_by_user_id"},
    "received_questions": {"decision_reason", "decided_by_user_id"},
    "reports": {"note", "resolution_note"},
    "seller_bill_claims": {
        "said_by_user_id", "reference", "answered_by_user_id", "answer_words",
    },
    "seller_bill_more_time": {"words", "given_by_user_id"},
    "seller_bill_payments": {"reference", "recorded_by_user_id"},
    "seller_bills": {"paid_reference"},
    "seller_orders": {"closed_reason"},
    "seller_documents": {"file_key", "review_note"},
    "sellers": {
        "legal_name", "tin", "licence_number", "contact_phone", "shop_address", "shop_latitude",
        "shop_longitude", "review_note", "place_name",
    },
    "shipments": {"rider_name", "rider_phone", "courier_name", "courier_phone"},
    "shop_deliveries": {"said_by_user_id"},
    "tracking_events": {
        "note", "rider_name", "rider_phone", "courier_name", "courier_phone",
    },
}  # fmt: skip
# A column with such a name says something about a person, in every table.
ABOUT_A_PERSON = re.compile(
    r"phone|email|address|latitude|longitude|recipient|landmark|legal_name|rider_name"
    r"|_hash$|token|password|secret|encrypted|^ip$|^tin$|^before$|^after$|^params$|^body$"
)
SAYS_NOTHING = {
    # A review is public; an address's id is no address.
    ("reviews", "body"), ("offers", "warranty_note"),
}  # fmt: skip


def test_it_is_decided_for_every_table_whether_the_readonly_role_reads_it(
    readonly_engine: Engine,
) -> None:
    with readonly_engine.connect() as connection:
        rows = connection.execute(
            text(
                "select relname, has_any_column_privilege(oid, 'select') from pg_class "
                "where relnamespace = 'public'::regnamespace and relkind = 'r'"
            )
        ).all()
        assert {name for name, reads in rows if reads} == READ_FOR_FIGURES | {"users"}
        assert {name for name, reads in rows if not reads} == HIDDEN_FROM_ANALYSIS - {"users"}
        # Of an account: how many and since when, and never who.
        connection.execute(text("select id, language, status, created_at from users"))
    for column in ("phone", "email", "password_hash", "name", "telegram_id", "new_email"):
        with readonly_engine.connect() as connection, pytest.raises(ProgrammingError):
            connection.execute(text(f"select {column} from users"))


def test_the_readonly_role_reads_nothing_about_a_person_in_any_table(
    readonly_engine: Engine,
) -> None:
    with readonly_engine.connect() as connection:
        columns = connection.execute(
            text(
                "select c.relname, a.attname, has_column_privilege(c.oid, a.attnum, 'select') "
                "from pg_class c join pg_attribute a on a.attrelid = c.oid "
                "where c.relnamespace = 'public'::regnamespace and c.relkind = 'r' "
                "and a.attnum > 0 and not a.attisdropped"
            )
        ).all()
        hidden: dict[str, set[str]] = {}
        for table, column, reads in columns:
            if table in READ_FOR_FIGURES and not reads:
                hidden.setdefault(table, set()).add(column)
        assert hidden == HIDDEN_COLUMNS
        assert (
            not {
                (table, column)
                for table, column, reads in columns
                if reads and ABOUT_A_PERSON.search(column) and not column.endswith("_id")
            }
            - SAYS_NOTHING
        )
        # What figures need is still there.
        connection.execute(text("select id, code, channel, created_at from orders"))
        connection.execute(text("select action, target_type, occurred_at from audit_log"))
    for statement in (
        "select * from orders", "select address_snapshot from orders",
        "select guest_phone from orders", "select contact_phone from sellers",
        "select rider_phone from shipments", "select after from audit_log",
    ):  # fmt: skip
        with readonly_engine.connect() as connection, pytest.raises(ProgrammingError):
            connection.execute(text(statement))


def test_no_role_is_a_superuser_or_can_create_databases(migrator_engine: Engine) -> None:
    with migrator_engine.connect() as connection:
        rows = connection.execute(
            text(
                "select rolname, rolsuper, rolcreatedb, rolcreaterole from pg_roles where rolname like 'markx_%'"
            )
        ).all()
    assert len(rows) == 3
    assert all(
        not (superuser or createdb or createrole) for _, superuser, createdb, createrole in rows
    )


# ------------------------------------------------- column and table constraints


def test_stock_can_never_go_negative_or_be_over_reserved(migrator_engine: Engine) -> None:
    """Blueprint G.8 rule 1 and G.9: the inventory row itself refuses bad numbers."""
    with migrator_engine.connect() as connection:
        constraints = set(
            connection.execute(
                text(
                    "select conname from pg_constraint where conrelid = 'inventory'::regclass and contype = 'c'"
                )
            ).scalars()
        )
    assert {
        "ck_inventory_on_hand_non_negative",
        "ck_inventory_reserved_non_negative",
        "ck_inventory_reserved_within_on_hand",
    } <= constraints


def test_a_phone_number_must_be_in_international_form(db: Session) -> None:
    for bad in ("0911234567", "+251811234567", "+25191123456", "911234567", "+14155550100"):
        with pytest.raises(IntegrityError) as excinfo:
            db.execute(
                text("insert into users (id, phone) values (:id, :phone)"),
                {"id": uuid7(), "phone": bad},
            )
        assert "phone_international_format" in str(excinfo.value)
        db.rollback()
    db.execute(text("insert into users (id, phone) values (:id, '+251911234567')"), {"id": uuid7()})
    db.commit()


def test_one_account_per_phone_number(db: Session) -> None:
    db.execute(text("insert into users (id, phone) values (:id, '+251911234567')"), {"id": uuid7()})
    with pytest.raises(IntegrityError) as excinfo:
        db.execute(
            text("insert into users (id, phone) values (:id, '+251911234567')"), {"id": uuid7()}
        )
    assert "uq_users_phone" in str(excinfo.value)


def test_status_columns_accept_only_their_allowed_values(db: Session) -> None:
    """Blueprint G.8 rule 7."""
    with pytest.raises(IntegrityError) as excinfo:
        db.execute(
            text("insert into users (id, phone, status) values (:id, '+251911234567', 'godmode')"),
            {"id": uuid7()},
        )
    assert "ck_users_status_allowed" in str(excinfo.value)


# -- sellers (migration 0004) ------------------------------------------------------

_SELLER_INSERT = """
    insert into sellers (id, kind, legal_name, trade_name, tin, contact_phone, shop_address,
                         status, review_state, verification_level)
    values (gen_random_uuid(), 'business', 'L', 'T', :tin, '+251911000001', 'Bole',
            :status, :review_state, :level)
"""


@pytest.mark.parametrize(
    ("status", "review_state", "level", "constraint"),
    [
        ("active", "pending", 0, "ck_sellers_trading_needs_approval"),
        ("active", "draft", 0, "ck_sellers_trading_needs_approval"),
        ("suspended", "rejected", 0, "ck_sellers_trading_needs_approval"),
        ("applied", "pending", 2, "ck_sellers_level_needs_approval"),
        ("applied", "draft", 1, "ck_sellers_level_needs_approval"),
        ("applied", "half_done", 0, "ck_sellers_review_state_allowed"),
    ],
)
def test_the_database_refuses_a_seller_that_trades_without_approval(
    db: Session, status: str, review_state: str, level: int, constraint: str
) -> None:
    with pytest.raises(IntegrityError, match=constraint):
        db.execute(
            text(_SELLER_INSERT),
            {"tin": "0000000009", "status": status, "review_state": review_state, "level": level},
        )
    db.rollback()


def test_the_database_accepts_an_approved_trading_seller(db: Session) -> None:
    db.execute(
        text(_SELLER_INSERT),
        {"tin": "0000000009", "status": "active", "review_state": "approved", "level": 2},
    )
    db.rollback()


def test_the_database_allows_one_open_invitation_per_phone(db: Session) -> None:
    db.execute(
        text(
            "insert into users (id, phone) values ('00000000-0000-7000-8000-000000000001', '+251911000200')"
        )
    )
    insert = text(
        "insert into seller_invitations (id, phone, invited_by_user_id, expires_at) values "
        "(gen_random_uuid(), '+251911000001', '00000000-0000-7000-8000-000000000001', now())"
    )
    db.execute(insert)
    with pytest.raises(IntegrityError, match="uq_seller_invitations_open_phone"):
        db.execute(insert)
    db.rollback()
