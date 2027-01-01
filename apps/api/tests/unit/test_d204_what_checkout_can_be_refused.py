"""D-204: checkout has no room left, so it carries the words of those refusals alone that it can meet
(`apps/web/src/lib/checkout-errors.ts`). This follows the calls from its routes through the code: each
refusal on the way has its words there."""

from __future__ import annotations

import ast
import importlib
import json
import re
from pathlib import Path
from types import FunctionType, ModuleType

from markx.orders import router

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


def test_every_refusal_on_the_way_through_checkout_has_its_words_there() -> None:
    routes = [
        route.endpoint  # type: ignore[attr-defined]
        for route in router.router.routes
        if str(getattr(route, "path", "")).startswith("/checkout")
    ]
    assert len(routes) >= 5
    reached = _reached(routes)
    names = {f"{one.__module__}.{one.__name__}" for one in reached}
    assert {"markx.orders.service.place_order", "markx.orders.service.place_guest_order"} <= names
    words = json.loads((WEB / "messages/en.json").read_text())["apiErrors"]
    refused = {
        node.args[0].value
        for one in reached
        # The hours of a shop were looked at when it wrote them; here they are only read.
        if one.__module__ != "markx.sellers.hours"
        for node in ast.walk(_tree(one))
        if isinstance(node, ast.Call) and node.args and isinstance(node.args[0], ast.Constant)
        and node.args[0].value in words
    }  # fmt: skip
    assert {"price_changed", "out_of_stock", "digital_not_here", "account_going"} <= refused
    source = (WEB / "src/lib/checkout-errors.ts").read_text()
    there = re.search(r"CHECKOUT_ERRORS = \[(.*?)\]", source, re.DOTALL)
    assert there is not None
    assert refused <= set(re.findall(r'"([a-z_]+)"', there[1])), "checkout has no words for these"
