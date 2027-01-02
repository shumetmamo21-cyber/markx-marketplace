"""`python -m play --week`, `--month`, or a quarter of its orders, `--month 1/4` to `4/4`: exit 1 when the book and MarkX do not say the same."""

from __future__ import annotations

import argparse
import os
import sys
import traceback

from play.calendar import MONTH, PIECES, WEEK


def main() -> int:
    parser = argparse.ArgumentParser(prog="python -m play", description=__doc__)
    how = parser.add_mutually_exclusive_group(required=True)
    how.add_argument("--week", action="store_true", help="the last week of the month, short")
    how.add_argument(
        "--month", nargs="?", const="all", choices=["all", *PIECES],
        help="the whole month; 1/4 to 4/4 are the pieces that GitHub plays at the same time",
    )  # fmt: skip
    chosen = parser.parse_args()

    from play.month import Play, finished

    def say(what: str) -> None:
        sys.stdout.write(what + "\n")
        sys.stdout.flush()

    play = Play(WEEK if chosen.week else PIECES.get(chosen.month, MONTH), say)
    try:
        play.play()
    finally:
        say(play.says())
        play.world.close()
    return 0 if finished(play) else 1


if __name__ == "__main__":
    code = 1
    try:
        code = main()
    except BaseException:
        traceback.print_exc()
    sys.stdout.flush()
    sys.stderr.flush()
    # The people's browsers share a thread that would wait for them for ever.
    os._exit(code)
