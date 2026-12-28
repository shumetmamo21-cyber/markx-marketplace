"""D-177: a bill's number and the code for a door both have six digits. When they are the same, the
guard of the play (D-170) knows whose each of them is, and still notes whoever gets neither."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any, cast

from play.bills import Bill, Bills
from play.guard import Guard

NUMBER = "506931"


def _a_bill(guard: Guard) -> None:
    shop = SimpleNamespace(name="Shop 03", people=[SimpleNamespace(name="Owner of Shop 03")])
    bills = SimpleNamespace(guard=guard, staff=("Founder", "Helper"))
    Bills._whose(cast(Bills, bills), cast(Bill, SimpleNamespace(number=NUMBER, shop=shop)))


def _read(guard: Guard, *who: str) -> None:
    page: dict[str, Any] = {"bills": [{"number": NUMBER}]}
    for one in who:
        guard.saw(one, "GET /bills", page)


def test_a_bill_with_the_digits_of_a_door_code_is_no_leak() -> None:
    guard = Guard()
    guard.belongs(NUMBER, "the code of MX-3JKDHP", ["Buyer 007"])
    # The list is read before anybody can know the numbers in it.
    _read(guard, "Founder")
    assert len(guard.leaks) == 1
    _a_bill(guard)
    _read(guard, "Founder", "Helper", "Owner of Shop 03", "Buyer 007")
    assert guard.leaks == []


def test_the_code_comes_after_the_bill_as_well() -> None:
    guard = Guard()
    _a_bill(guard)
    guard.belongs(NUMBER, "the code of MX-3JKDHP", ["Buyer 007"])
    _read(guard, "Founder", "Owner of Shop 03", "Buyer 007")
    assert guard.leaks == []


def test_whoever_gets_neither_is_noted() -> None:
    guard = Guard()
    _a_bill(guard)
    _read(guard, "Owner of Shop 04", "Buyer 008")
    assert [(who, what) for who, what, _ in guard.leaks] == [
        ("Owner of Shop 04", NUMBER), ("Buyer 008", NUMBER),
    ]  # fmt: skip
