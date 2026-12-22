"""TRIAL, never merge (D-125, proof 3): a test that never ends.

Its part must run into the job's limit of 30 minutes and be stopped by
GitHub, as the one job was in CI run 233. The other parts must finish, the
guard must say which part did not run to its end, and "CI result" must fail.
"""

from __future__ import annotations

import time


def test_that_never_ends_for_the_trial() -> None:
    time.sleep(2 * 60 * 60)
