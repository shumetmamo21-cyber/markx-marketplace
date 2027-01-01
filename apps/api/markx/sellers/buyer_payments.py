"""Where a shop's buyers pay it for a digital product (D-132, the founder's
request of 23 December 2026, part 3).

A digital order is paid before the item is released (D-115), and MarkX takes
no part in the payment. So the shop writes a telebirr number or a bank
account, and the name on it. Only the shop's owner reads or changes it here,
as with the payout account, and writing or changing it needs the account's
password or a sign-in of the last ten minutes (D-133). The owner is told of
every change in MarkX, in Telegram and by email. A buyer sees it on their own order only, once the shop
has accepted it (`orders.paying`). It is not the payout account, which stays
secret.
"""

from __future__ import annotations

import re
import unicodedata
import uuid
from collections.abc import Callable

from sqlalchemy import exists, select, update
from sqlalchemy.orm import Session

from markx.accounts.models import User
from markx.audit.service import Actor, record_by
from markx.core.errors import ValidationFailed
from markx.core.phone import InvalidPhoneNumber, normalize_phone
from markx.core.security import decrypt_text, encrypt_text
from markx.notifications import security
from markx.sellers.models import BuyerPaymentAccount, Seller, SellerStatus

NAME_MAX_CHARS = 100
_ACCOUNT_NUMBER = re.compile(r"[0-9]{6,30}")


def current(db: Session, seller: Seller) -> BuyerPaymentAccount | None:
    return db.scalar(
        select(BuyerPaymentAccount).where(
            BuyerPaymentAccount.seller_id == seller.id, BuyerPaymentAccount.status == "active"
        )
    )


def written(db: Session, seller_id: uuid.UUID) -> bool:
    return bool(
        db.scalar(
            select(
                exists().where(
                    BuyerPaymentAccount.seller_id == seller_id,
                    BuyerPaymentAccount.status == "active",
                )
            )
        )
    )


def number_of(account: BuyerPaymentAccount) -> str:
    return decrypt_text(account.account_number_encrypted)


def is_gone(account: BuyerPaymentAccount) -> bool:
    """The shop was closed and its owner deleted the account (D-204): whoever once bought there reads
    everything else of the order, and not where that person was paid."""
    return not account.account_number_encrypted


def _plain(character: str) -> bool:
    if character in " .,&()-'’/፡" or character in "0123456789":
        return True
    return unicodedata.category(character)[0] == "L" and unicodedata.name(character, "").startswith(
        ("LATIN ", "ETHIOPIC ")
    )


def _one_line(value: str | None, field: str) -> str:
    """A name a buyer reads and compares before paying: Latin or Ethiopic
    letters on one line. Nothing invisible, no letters of another script that
    look the same, and no long number that could pass for the one to pay to."""
    name = re.sub(r" +", " ", unicodedata.normalize("NFC", value or "")).strip()
    if (
        not 2 <= len(name) <= NAME_MAX_CHARS
        or not all(_plain(character) for character in name)
        or not any(character.isalpha() for character in name)
        or re.search(r"[0-9]{5}", "".join(filter(str.isalnum, name)))
    ):
        raise ValidationFailed(
            "payment_name_invalid",
            f"Write the name in one line: letters only, 2 to {NAME_MAX_CHARS} of them.",
            details={"field": field},
        )
    return name


def _number(kind: str, raw: str) -> str:
    if kind == "telebirr":
        try:
            return normalize_phone(raw)
        except InvalidPhoneNumber as exc:
            raise ValidationFailed(
                "telebirr_number_invalid", "Enter the Ethiopian mobile number telebirr is on."
            ) from exc
    number = re.sub(r"[\s-]", "", raw)
    if not _ACCOUNT_NUMBER.fullmatch(number):
        raise ValidationFailed("account_number_invalid", "An account number has 6 to 30 digits.")
    return number


def change(
    db: Session,
    actor: Actor,
    seller: Seller,
    owner: User,
    *,
    kind: str,
    bank_name: str | None,
    account_name: str,
    account_number: str,
    prove: Callable[[], None],
) -> BuyerPaymentAccount:
    """Write or change where buyers pay. It holds for the orders the shop
    accepts from now on; an accepted order keeps what its buyer was told.
    The same details again change nothing and tell nobody. `prove`: whoever
    holds a phone that is signed in is not always its owner
    (`deps.refuse_unproved`, D-133, D-190); the first time too, because buyers pay
    to it from then on."""
    # As the payout account's change: one at a time for a shop.
    seller = db.scalars(
        select(Seller)
        .where(Seller.id == seller.id)
        .with_for_update(key_share=True)
        .execution_options(populate_existing=True)
    ).one()
    if seller.status == SellerStatus.CLOSED:
        raise ValidationFailed("seller_closed", "This store is closed.")
    name = _one_line(account_name, "account_name")
    bank = _one_line(bank_name, "bank_name") if kind == "bank" else None
    number = _number(kind, account_number)
    before = current(db, seller)
    if before is not None and (
        before.kind,
        before.bank_name,
        before.account_name,
        number_of(before),
    ) == (kind, bank, name, number):
        return before
    prove()
    db.execute(
        update(BuyerPaymentAccount)
        .where(BuyerPaymentAccount.seller_id == seller.id, BuyerPaymentAccount.status == "active")
        .values(status="replaced")
    )
    account = BuyerPaymentAccount(
        seller_id=seller.id,
        kind=kind,
        bank_name=bank,
        account_name=name,
        account_number_encrypted=encrypt_text(number),
        account_last4=number[-4:],
        status="active",
        created_by_user_id=owner.id,
    )
    db.add(account)
    db.flush()
    # Never the number itself.
    record_by(
        db, actor, "seller_buyer_payment_account.set", "seller", seller.id,
        before=None if before is None else {
            "kind": before.kind, "bank_name": before.bank_name,
            "account_last4": before.account_last4,
        },
        after={
            "kind": kind, "bank_name": bank, "account_last4": account.account_last4,
            "name_changed": before is None or before.account_name != name,
        },
    )  # fmt: skip
    security.tell(db, owner, security.PAYMENT_DETAILS_CHANGED, {"seller_id": str(seller.id)})
    return account
