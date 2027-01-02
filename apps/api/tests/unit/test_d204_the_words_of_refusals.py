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

from fastapi import APIRouter

from markx.accounts import router as accounts
from markx.delivery import router as delivery
from markx.images import router as images
from markx.orders import problem_router as problems
from markx.orders import router as orders
from markx.sellers import router as sellers

WEB = Path(__file__).resolve().parents[3] / "web"


def _reached(start: list[FunctionType]) -> set[FunctionType]:
    """These functions, and each one that they call or hand on to be called."""
    seen: set[FunctionType] = set()
    todo = list(start)
    while todo:
        one = todo.pop()
        if one in seen or not one.__module__.startswith("markx."):
            continue
        seen.add(one)
        names = dict(importlib.import_module(one.__module__).__dict__)
        tree = _tree(one)
        for line in ast.walk(tree):  # what is imported only here
            if isinstance(line, ast.ImportFrom) and (line.module or "").startswith("markx"):
                home = importlib.import_module(line.module or "")
                for name in line.names:
                    found_there = getattr(home, name.name, None)
                    names[name.asname or name.name] = (
                        importlib.import_module(f"{line.module}.{name.name}")
                        if found_there is None
                        else found_there
                    )
        # A name that is given anew inside is no function of the module.
        own = {
            node.id
            for node in ast.walk(tree)
            if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store)
        }
        own |= {node.arg for node in ast.walk(tree) if isinstance(node, ast.arg)}
        for call in ast.walk(tree):
            if not isinstance(call, ast.Call):
                continue
            for part in (call.func, *call.args, *(word.value for word in call.keywords)):
                found: Any = None
                if isinstance(part, ast.Name) and part.id not in own:
                    found = names.get(part.id)
                elif isinstance(part, ast.Attribute) and isinstance(part.value, ast.Name):
                    module = names.get(part.value.id)
                    if isinstance(module, ModuleType):
                        found = getattr(module, part.attr, None)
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


def test_every_refusal_that_a_guest_can_meet_has_its_words_at_the_checkout_without_an_account() -> (
    None
):
    """D-213: that page leaves out what only somebody signed in, a shop or staff can meet. Followed from
    everything that it asks: its own routes, the number that is confirmed, the cart, and the places."""
    forms = ("/checkout/guest", "/checkout/number", "/cart", "/delivery/")
    routes = [
        one
        for module in (orders, delivery)
        for router in vars(module).values()
        if isinstance(router, APIRouter)
        for one in router.routes
        if one.path.startswith(forms)  # type: ignore[attr-defined]
    ]
    assert len(routes) >= 14
    refused = _refused(routes)
    assert {"price_changed", "out_of_stock", "phone_invalid", "digital_needs_account"} <= refused
    left_out = _there("checkout-errors.ts", "NOT_FOR_A_GUEST")
    assert len(left_out) > 40
    assert left_out <= _there("checkout-errors.ts", "CHECKOUT_ERRORS")
    assert refused & left_out == set()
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


def test_every_refusal_of_the_forms_on_a_shops_store_page_has_its_words_there() -> None:
    """D-205: this page carries nothing about offers and listings. Its forms: the store, its logo, the sign."""
    forms = ("/seller/{seller_id}/store", "/seller/{seller_id}/first-steps")
    routes = [
        one
        for module in (sellers, images)
        for router in vars(module).values()
        if isinstance(router, APIRouter)
        for one in router.routes
        if one.path.startswith(forms)  # type: ignore[attr-defined]
    ]
    assert len(routes) >= 4, routes
    refused = _refused(routes)
    assert {"store_name_taken", "image_not_a_photo"} <= refused
    # Staff are asked for their password in their own area (D-190).
    refused -= {"staff_password_required"}
    assert refused - _there("page-errors.ts", "STORE_ERRORS") == set()


def test_every_refusal_on_the_page_of_an_order_has_its_words_there() -> None:
    """D-205: the buyer's page, the shop's and a guest's carry nothing about placing an order or listing
    goods. Keeping the order, reviews and the phone have lists of their own beside it."""
    forms = (
        "/me/orders/",
        "/cart/",
        "/track/",
        "/seller/{seller_id}/orders/",
        "/seller/{seller_id}/problems",
    )
    routes = [
        one
        for module in (orders, problems, images)
        for router in vars(module).values()
        if isinstance(router, APIRouter)
        for one in router.routes
        if one.path.startswith(forms)  # type: ignore[attr-defined]
    ]
    assert len(routes) >= 30
    refused = _refused(routes)
    assert {"order_not_found", "problem_window_closed", "image_not_a_photo"} <= refused
    left_out = _there("page-errors.ts", "NOT_ON_AN_ORDER")
    assert len(left_out) > 30
    assert refused & left_out == set()
    there = (
        _there("checkout-errors.ts", "CHECKOUT_ERRORS")
        | _there("checkout-errors.ts", "AFTER_CHECKOUT_ERRORS")
        | _there("page-errors.ts", "AROUND_AN_ORDER")
        | _there("page-errors.ts", "KEEP_ERRORS")
        | _there("review-words.ts", "REVIEW_ERRORS")
    )
    # The password once more, and a phone that takes no news: on the parts that ask for them.
    beside = {"account_password_required", "recent_sign_in_required", "staff_password_required",
              "order_on_another_phone", "phone_cannot", "phone_off"}  # fmt: skip
    assert refused - there - beside == set()


def test_every_refusal_of_a_shops_page_of_photos_has_its_words_there() -> None:
    """D-216: this page carried the refusals of everything. Its forms: another photo, and taking one down."""
    forms = ("/seller/{seller_id}/products/{product_id}/photos", "/seller/{seller_id}/photos/")
    routes = [
        one
        for router in vars(images).values()
        if isinstance(router, APIRouter)
        for one in router.routes
        if one.path.startswith(forms)  # type: ignore[attr-defined]
    ]
    assert len(routes) >= 3, routes
    refused = _refused(routes)
    assert {"image_not_a_photo", "too_many_images"} <= refused
    refused -= {"staff_password_required"}
    assert refused - _there("page-errors.ts", "STORE_ERRORS") == set()
