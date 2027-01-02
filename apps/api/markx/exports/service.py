"""Data exports for an accountant (blueprint C.4 "export data", D.21, H.2; D-068).

Five CSV files, for a period of whole days in Addis Ababa time:

* `fees`             every fee MarkX charged on a completed seller order: the
                     only revenue of Release 1 (G.10 rule 4), with the
                     seller's legal name and TIN for invoicing;
* `ledger`           every ledger entry posted, both sides of each
                     transaction, as the double-entry record (G.10);
* `seller-orders`    every seller order placed, with its money and outcome
                     and **no buyer data**: an accountant needs totals, not
                     names, phones or addresses (G.11, H.5);
* `bill-payments`    every payment of a shop for its bills that came to MarkX's
                     account, with the bill's number and the payment's reference,
                     so that each can be found in the account (D-175);
* `seller-balances`  what each seller owes MarkX in fees at the end of the
                     period, from the ledger, never recalculated (G.10 rule 5).

Amounts are written twice: exact birr with two decimals ("1110.00"), made
from whole santim with integer arithmetic, and the santim themselves. Text a
seller typed is defused against spreadsheet formula injection. Every export
is audit-logged (H.2), with its kind, period and row count.
"""

from __future__ import annotations

import csv
import io
from collections.abc import Callable, Generator, Sequence
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from typing import Any

from sqlalchemy import Row, Select, case, func, select
from sqlalchemy.orm import Session

from markx.audit.service import Actor, record_by
from markx.billing.models import BillPayment, SellerBill
from markx.catalog import units
from markx.core.brand import FILE
from markx.core.db import read_as_of_now
from markx.core.errors import ValidationFailed
from markx.orders.deadlines import ADDIS_ABABA
from markx.orders.models import Order, OrderItem, SellerOrder
from markx.payments.models import FeeCharge, LedgerAccount, LedgerEntry, LedgerTransaction
from markx.sellers.models import Seller, Store
from markx.trust.models import DisputeCase

KINDS = ("fees", "ledger", "seller-orders", "bill-payments", "seller-balances")
MAX_DAYS = 366
# A cell starting with one of these is a formula to a spreadsheet (OWASP
# "CSV injection"); a leading apostrophe makes it plain text again.
_FORMULA_START = ("=", "+", "-", "@", "\t", "\r")


@dataclass(frozen=True, slots=True)
class Period:
    first_day: date
    last_day: date

    @property
    def start(self) -> datetime:
        """Midnight at the start of the first day, Addis Ababa time."""
        return datetime.combine(self.first_day, time.min, ADDIS_ABABA)

    @property
    def end(self) -> datetime:
        """Midnight after the last day, Addis Ababa time (exclusive)."""
        return datetime.combine(self.last_day + timedelta(days=1), time.min, ADDIS_ABABA)


def period(first_day: date, last_day: date) -> Period:
    if last_day < first_day:
        raise ValidationFailed("period_invalid", "The last day comes before the first.")
    if (last_day - first_day).days + 1 > MAX_DAYS:
        raise ValidationFailed("period_too_long", f"Export at most {MAX_DAYS} days at a time.")
    return Period(first_day, last_day)


def birr(santim: int) -> str:
    """Exact birr with two decimals, from whole santim: never a float."""
    sign = "-" if santim < 0 else ""
    whole, part = divmod(abs(santim), 100)
    return f"{sign}{whole}.{part:02d}"


def local(moment: datetime | None) -> str:
    return moment.astimezone(ADDIS_ABABA).strftime("%Y-%m-%d %H:%M:%S") if moment else ""


def text_cell(value: str | None) -> str:
    """Seller-typed text, defused for spreadsheets."""
    if not value:
        return ""
    return f"'{value}" if value.startswith(_FORMULA_START) else value


@dataclass(frozen=True, slots=True)
class Table:
    """One export: its first line, what it reads, and how one row of that is written."""

    header: Sequence[str]
    query: Select[*tuple[Any, ...]]
    line: Callable[[Row[*tuple[Any, ...]]], tuple[Any, ...]]


# So many rows are read, written and sent at a time.
ROWS_AT_ONCE = 1_000


# -- the five exports -------------------------------------------------------------------


def owed(fee: FeeCharge) -> int:
    """What the shop still owes of it: nothing once it was taken back."""
    return 0 if fee.reversed_at is not None else fee.amount_santim


def _fees(p: Period) -> Table:
    header = (
        "completed_at_addis", "order_code", "store", "seller_legal_name", "seller_tin",
        "item_value_etb", "fee_etb", "fee_santim", "cap_applied", "ledger_transaction_id",
        # A fee that was taken back is not owed (D-133).
        "taken_back_at_addis", "fee_owed_etb", "fee_owed_santim",
    )  # fmt: skip
    sold_at = func.coalesce(SellerOrder.completed_at, FeeCharge.created_at)
    query = (
        select(FeeCharge, SellerOrder, Order.code, Store.slug, Seller.legal_name, Seller.tin)
        .join(SellerOrder, SellerOrder.id == FeeCharge.seller_order_id)
        .join(Order, Order.id == SellerOrder.order_id)
        .join(Seller, Seller.id == SellerOrder.seller_id)
        .join(Store, Store.seller_id == Seller.id)
        .where(sold_at >= p.start, sold_at < p.end)
        .order_by(sold_at, SellerOrder.id)
    )

    def line(row: Row[*tuple[Any, ...]]) -> tuple[Any, ...]:
        fee, so, code, store, legal_name, tin = row
        return (
            # Of a sale that staff decided was delivered (D-134): that day.
            local(so.completed_at or fee.created_at),
            code,
            store,
            text_cell(legal_name),
            text_cell(tin),
            birr(fee.item_value_santim),
            birr(fee.amount_santim),
            fee.amount_santim,
            "yes" if fee.cap_applied else "no",
            fee.ledger_transaction_id or "",
            local(fee.reversed_at),
            birr(owed(fee)),
            owed(fee),
        )

    return Table(header, query, line)


def _ledger(p: Period) -> Table:
    header = (
        "posted_at_addis", "transaction_id", "kind", "reference_type", "reference_id",
        "description", "account_code", "account_name", "direction", "amount_etb",
        "amount_santim",
    )  # fmt: skip
    query = (
        select(LedgerTransaction, LedgerEntry, LedgerAccount)
        .join(LedgerEntry, LedgerEntry.transaction_id == LedgerTransaction.id)
        .join(LedgerAccount, LedgerAccount.id == LedgerEntry.account_id)
        .where(LedgerTransaction.created_at >= p.start, LedgerTransaction.created_at < p.end)
        .order_by(LedgerTransaction.created_at, LedgerTransaction.id, LedgerEntry.direction.desc())
    )

    def line(row: Row[*tuple[Any, ...]]) -> tuple[Any, ...]:
        txn, entry, account = row
        return (
            local(txn.created_at),
            txn.id,
            txn.kind,
            txn.reference_type,
            txn.reference_id,
            text_cell(txn.description),
            account.code,
            text_cell(account.name),
            entry.direction,
            birr(entry.amount_santim),
            entry.amount_santim,
        )

    return Table(header, query, line)


def _seller_orders(p: Period) -> Table:
    header = (
        "placed_at_addis", "order_code", "store", "status", "items_total_etb",
        "delivery_fee_etb", "total_etb", "fee_etb", "paid_method", "completed_at_addis",
        "closed_reason", "fee_owed_etb",
        # What the shop gave the buyer back, and how a problem ended (D-176).
        "given_back_etb", "problem", "problem_ended",
        # How much of everything: pieces, kilos and so on, each by themselves (D-215).
        "ordered",
    )  # fmt: skip
    # "12 kilo", "3 piece": what was ordered of each kind, in one cell.
    each = (
        select(
            OrderItem.seller_order_id, OrderItem.unit, func.sum(OrderItem.quantity).label("many")
        )
        .join(SellerOrder, SellerOrder.id == OrderItem.seller_order_id)
        .where(SellerOrder.created_at >= p.start, SellerOrder.created_at < p.end)
        .group_by(OrderItem.seller_order_id, OrderItem.unit)
        .subquery()
    )
    ordered = (
        select(
            each.c.seller_order_id,
            func.json_object_agg(each.c.unit, each.c.many).label("much"),
        )
        .group_by(each.c.seller_order_id)
        .subquery()
    )
    query = (
        select(SellerOrder, Order.code, Store.slug, FeeCharge, DisputeCase, ordered.c.much)
        .join(Order, Order.id == SellerOrder.order_id)
        .join(Store, Store.seller_id == SellerOrder.seller_id)
        .outerjoin(ordered, ordered.c.seller_order_id == SellerOrder.id)
        .outerjoin(FeeCharge, FeeCharge.seller_order_id == SellerOrder.id)
        .outerjoin(DisputeCase, DisputeCase.seller_order_id == SellerOrder.id)
        .where(SellerOrder.created_at >= p.start, SellerOrder.created_at < p.end)
        .order_by(SellerOrder.created_at, SellerOrder.id)
    )

    def line(row: Row[*tuple[Any, ...]]) -> tuple[Any, ...]:
        so, code, store, fee, problem, much = row
        return (
            local(so.created_at),
            code,
            store,
            so.status,
            birr(so.items_total_santim),
            birr(so.delivery_fee_santim),
            birr(so.total_santim),
            birr(fee.amount_santim) if fee is not None else "",
            so.paid_method or "",
            local(so.completed_at),
            text_cell(so.closed_reason),
            birr(owed(fee)) if fee is not None else "",
            birr(so.given_back_santim),
            problem.problem_type if problem is not None else "",
            (problem.decision or "open") if problem is not None else "",
            units.in_all([(int(many), unit) for unit, many in (much or {}).items()], "en"),
        )

    return Table(header, query, line)


def _bill_payments(p: Period) -> Table:
    header = (
        "recorded_at_addis", "bill_number", "bill_month", "store", "seller_legal_name",
        "seller_tin", "paid_on", "method", "reference", "amount_etb", "amount_santim",
        # Of it: what this bill needed, and what was too much and comes off another.
        "for_this_bill_etb", "too_much_etb", "bill_total_etb", "ledger_transaction_id",
    )  # fmt: skip
    query = (
        select(BillPayment, SellerBill, Store.slug, Seller.legal_name, Seller.tin)
        .join(SellerBill, SellerBill.id == BillPayment.bill_id)
        .join(Seller, Seller.id == SellerBill.seller_id)
        .join(Store, Store.seller_id == Seller.id)
        .where(BillPayment.created_at >= p.start, BillPayment.created_at < p.end)
        .order_by(BillPayment.created_at, BillPayment.id)
    )

    def line(row: Row[*tuple[Any, ...]]) -> tuple[Any, ...]:
        payment, bill, store, legal_name, tin = row
        return (
            local(payment.created_at),
            bill.number,
            f"{bill.month:%Y-%m}",
            store,
            text_cell(legal_name),
            text_cell(tin),
            payment.paid_on or "",
            payment.method,
            text_cell(payment.reference),
            birr(payment.amount_santim),
            payment.amount_santim,
            birr(payment.for_bill_santim),
            birr(payment.amount_santim - payment.for_bill_santim),
            birr(bill.total_santim),
            payment.ledger_transaction_id,
        )

    return Table(header, query, line)


def _seller_balances(p: Period) -> Table:
    """Per seller: fees charged in the period, and the balance of its
    receivable account at the end of the period (debits less credits)."""
    header = (
        "store", "seller_legal_name", "seller_tin", "charged_in_period_etb",
        "balance_at_end_etb", "balance_at_end_santim",
    )  # fmt: skip
    signed = case(
        (LedgerEntry.direction == "debit", LedgerEntry.amount_santim),
        else_=-LedgerEntry.amount_santim,
    )
    in_period = (LedgerTransaction.created_at >= p.start) & (LedgerTransaction.created_at < p.end)
    query = (
        select(
            Store.slug,
            Seller.legal_name,
            Seller.tin,
            func.coalesce(
                func.sum(
                    case(
                        (in_period & (LedgerEntry.direction == "debit"), LedgerEntry.amount_santim),
                        else_=0,
                    )
                ),
                0,
            ),
            func.coalesce(func.sum(signed), 0),
        )
        .select_from(LedgerAccount)
        .join(Seller, Seller.id == LedgerAccount.seller_id)
        .join(Store, Store.seller_id == Seller.id)
        .join(LedgerEntry, LedgerEntry.account_id == LedgerAccount.id)
        .join(LedgerTransaction, LedgerTransaction.id == LedgerEntry.transaction_id)
        .where(
            LedgerAccount.code.startswith("seller_receivable:"),
            LedgerTransaction.created_at < p.end,
        )
        .group_by(Store.slug, Seller.legal_name, Seller.tin)
        .order_by(Store.slug)
    )

    def line(row: Row[*tuple[Any, ...]]) -> tuple[Any, ...]:
        store, name, tin, charged, balance = row
        return (
            store,
            text_cell(name),
            text_cell(tin),
            birr(int(charged)),
            birr(int(balance)),
            int(balance),
        )

    return Table(header, query, line)


_BUILDERS = {
    "fees": _fees,
    "ledger": _ledger,
    "seller-orders": _seller_orders,
    "bill-payments": _bill_payments,
    "seller-balances": _seller_balances,
}


@dataclass(frozen=True, slots=True)
class Export:
    filename: str
    rows: int
    # The file, a few lines at a time. Whoever does not take all of it calls `close`.
    lines: Generator[bytes]


def export(db: Session, actor: Actor, kind: str, p: Period) -> Export:
    """Begin one export and record that it was taken (H.2).

    It is written line by line, as whoever downloads it takes it: a whole year of it was more than the
    memory of the server (D-193). The number of its lines and the lines themselves are read as of one
    moment. If something fails in between, the download breaks off, which a browser shows as a failure:
    nobody gets a file that lacks its end and looks whole."""
    table = _BUILDERS[kind](p)
    lines = _written(table)
    # Up to the first `yield`: the lines are counted, and nothing is written yet.
    count = next(lines)
    assert isinstance(count, int)
    try:
        record_by(
            db, actor, "data.export", "export", kind,
            after={"kind": kind, "from": p.first_day.isoformat(), "to": p.last_day.isoformat(),
                   "rows": count},
        )  # fmt: skip
    except BaseException:
        lines.close()
        raise
    return Export(
        filename=f"{FILE}-{kind}-{p.first_day.isoformat()}-to-{p.last_day.isoformat()}.csv",
        rows=count,
        lines=lines,  # type: ignore[arg-type]
    )


def _written(table: Table) -> Generator[int | bytes]:
    """First how many lines there are, below the header; then the file, in pieces."""
    with read_as_of_now() as db:
        counted = table.query.order_by(None).subquery()
        yield int(db.scalar(select(func.count()).select_from(counted)) or 0)
        out = io.StringIO()
        writer = csv.writer(out, lineterminator="\r\n")
        writer.writerow(table.header)
        # A byte-order mark, so spreadsheet programs read Amharic text as UTF-8.
        piece = b"\xef\xbb\xbf"
        with db.execute(table.query, execution_options={"yield_per": ROWS_AT_ONCE}) as found:
            for some in found.partitions():
                writer.writerows(table.line(row) for row in some)
                piece += out.getvalue().encode()
                out.seek(0)
                out.truncate()
                yield piece
                piece = b""
        if rest := piece + out.getvalue().encode():
            yield rest
