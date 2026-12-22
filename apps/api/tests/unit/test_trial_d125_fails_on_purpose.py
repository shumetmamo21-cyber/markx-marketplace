"""TRIAL, never merge (D-125, proof 1): a new test file with a test that fails.

Nobody lists this file anywhere. It must join a part by itself, that part
must fail, the guard must still pass (the test did run, once), and "CI
result" must fail.
"""

from __future__ import annotations


def test_that_fails_on_purpose_for_the_trial() -> None:
    assert sum([1, 1]) == 3, "the trial's failing test: its part and CI result must fail"
