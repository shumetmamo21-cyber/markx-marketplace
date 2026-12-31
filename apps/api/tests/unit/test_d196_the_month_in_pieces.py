"""The played month runs in pieces at the same time and holds as much as before (D-196)."""

from __future__ import annotations

import json
import re
from dataclasses import replace
from pathlib import Path
from typing import Any

import yaml

from play.calendar import HALVES, MONTH

CI = Path(__file__).resolve().parents[4] / ".github" / "workflows" / "ci.yml"


def _jobs() -> dict[str, Any]:
    jobs: dict[str, Any] = yaml.safe_load(CI.read_text(encoding="utf-8"))["jobs"]
    return jobs


def test_the_pieces_together_are_at_least_the_month() -> None:
    assert sum(piece.each_way for piece in HALVES.values()) >= MONTH.each_way
    assert sum(piece.a_day for piece in HALVES.values()) >= MONTH.a_day
    assert len({piece.seed for piece in HALVES.values()}) == len(HALVES), (
        "each plays its own orders"
    )
    for piece in HALVES.values():
        # The same days, shops, goods and people: a whole market each.
        assert replace(piece, each_way=3, a_day=16, seed=170, goods_on=None) == MONTH
    # Each product on every day, in one of the two.
    assert {piece.goods_on for piece in HALVES.values()} == {0, 1}


def test_main_plays_every_piece_and_a_pull_request_the_week() -> None:
    play = _jobs()["play"]
    assert play["strategy"]["fail-fast"] is False
    lists = [
        json.loads(one) for one in re.findall(r"'(\[.*?\])'", play["strategy"]["matrix"]["piece"])
    ]
    assert lists == [["week"], list(HALVES)]
    assert play["strategy"]["matrix"]["piece"].startswith(
        "${{ fromJSON(github.event_name == 'pull_request' && "
    )
    (step,) = [one for one in play["steps"] if one.get("name") == "The play, and its book"]
    assert step["run"] == (
        "uv run python -m play --${{ matrix.piece == 'week' && 'week' || format('month {0}', matrix.piece) }}"
    )
    assert "continue-on-error" not in play


def test_the_play_asks_the_same_database_as_every_other_job() -> None:
    jobs = _jobs()
    image = jobs["api"]["services"]["postgres"]["image"]
    (start,) = [one for one in jobs["play"]["steps"] if one.get("name") == "Start PostgreSQL"]
    assert image in start["run"]
    assert jobs["api"]["services"]["postgres"]["env"]["POSTGRES_INITDB_ARGS"] in start["run"]
