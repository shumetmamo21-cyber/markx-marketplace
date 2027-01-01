"""D-204: checkout and the account page have no room left, so each carries the words of those refusals
alone that it can meet (`apps/web/src/lib/checkout-errors.ts`, `account-words.ts`). This follows the calls from their routes through the code: each
refusal on the way has its words there."""

from __future__ import annotations

import ast
import importlib
import json
import re
from pathlib import Path
from types import FunctionType, ModuleType
from typing import Any

from markx.accounts import router as accounts
from markx.orders import router as orders

WEB = Path(__file__).resolve().parents[3] / "web"


def _reached(start: list[FunctionType]) -> set[FunctionType]:
    seen: set[FunctionType] = set()
    todo = list(start)
    while todo:
        one = todo.pop()
        if one in seen or not one.__module__.startswith("markx."):
            continue
        seen.add(one)
        names = importlib.import_module(one.__module__).__dict__
        for call in ast.walk(_tree(one)):
            called = call.func if isinstance(call, ast.Call) else None
            if isinstance(called, ast.Name):
                found = names.get(called.id)
            elif isinstance(called, ast.Attribute) and isinstance(called.value, ast.Name):
                module = names.get(called.value.id)
                found = (
                    getattr(module, called.attr, None) if isinstance(module, ModuleType) else None
                )
            else:
                continue
            if isinstance(found, FunctionType):
                todo.append(found)
    return seen


_trees: dict[str, dict[str, ast.AST]] = {}


def _tree(one: FunctionType) -> ast.AST:
    file = one.__code__.co_filename
    if file not in _trees:
        _trees[file] = {
            node.name: node
            for node in ast.walk(ast.parse(Path(file).read_text()))
            if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef)
        }
    return _trees[file].get(one.__name__, ast.Module(body=[], type_ignores=[]))


def _refused(routes: list[Any]) -> set[str]:
    """Every refusal with words of its own on the way from these routes, and from what they depend on."""

    def called(dependant: Any) -> list[Any]:
        return [dependant.call, *(one for each in dependant.dependencies for one in called(each))]

    words = json.loads((WEB / "messages/en.json").read_text())["apiErrors"]
    start = [one for route in routes for one in called(route.dependant)]
    return {
        node.args[0].value
        for one in _reached([one for one in start if isinstance(one, FunctionType)])
        # The hours of a shop were looked at when it wrote them; here they are only read.
        if one.__module__ != "markx.sellers.hours"
        for node in ast.walk(_tree(one))
        if isinstance(node, ast.Call) and node.args and isinstance(node.args[0], ast.Constant)
        and node.args[0].value in words
    }  # fmt: skip


def _there(file: str, name: str) -> set[str]:
    found = re.search(rf"{name} = \[(.*?)\]", (WEB / "src/lib" / file).read_text(), re.DOTALL)
    assert found is not None
    return set(re.findall(r'"([a-z_]+)"', found[1]))


def test_every_refusal_on_the_way_through_checkout_has_its_words_there() -> None:
    routes = [one for one in orders.router.routes if one.path.startswith("/checkout")]  # type: ignore[attr-defined]
    assert len(routes) >= 5
    refused = _refused(routes)
    assert {"price_changed", "out_of_stock", "digital_not_here", "account_going"} <= refused
    assert refused - _there("checkout-errors.ts", "CHECKOUT_ERRORS") == set()


def test_every_refusal_of_the_accounts_own_routes_has_its_words_on_the_account_page() -> None:
    """Without what has a page of its own: an invitation, the staff's keys, a problem with an order."""
    elsewhere = (
        "/me/team-invitation",
        "/me/staff-authenticator",
        "/me/orders",
        "/me/deletion",
        "/me/google",
    )
    routes = [
        one
        for one in accounts.router.routes
        if one.path.startswith("/me") and not one.path.startswith(elsewhere)  # type: ignore[attr-defined]
    ]
    assert len(routes) >= 20
    refused = _refused(routes)
    assert {"current_password_wrong", "email_in_use", "too_many_addresses"} <= refused
    assert refused - _there("account-words.ts", "ACCOUNT_ERRORS") == set()
