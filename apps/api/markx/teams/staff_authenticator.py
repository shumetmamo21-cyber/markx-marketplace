"""A new authenticator for the only super administrator there is (D-151).

    python -m markx.teams.staff_authenticator [--lang am|en]

Somebody of the staff who lost the authenticator gets a link from another super
administrator, in the staff area. When there is only one, nobody can make it there: whoever
runs the server makes it here (`deploy.sh staff-authenticator`,
docs/runbooks/staff-authenticator.md). It shows whom the link is for, asks twice, writes the
audit log and prints the link, on this screen only: it stands in no log and no file.

The link alone opens nothing (`staff_keys`): the person signs in with their own Telegram
account and gives their staff password. Exit 0 when a link was made, 1 when not.
"""

from __future__ import annotations

import argparse
import sys

from markx.audit.service import Actor
from markx.core.db import session_scope
from markx.teams import staff_keys


def _say(words: str) -> None:
    sys.stdout.write(words + "\n")
    sys.stdout.flush()


def _ask(words: str) -> str:
    sys.stdout.write(words + " ")
    sys.stdout.flush()
    return sys.stdin.readline().strip()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m markx.teams.staff_authenticator",
                                     description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)  # fmt: skip
    parser.add_argument("--lang", choices=staff_keys.LANGUAGES, default="am",
                        help="the language of the page the link opens")  # fmt: skip
    args = parser.parse_args(argv)
    # Asked outside of a transaction: nobody waits for a lock while somebody thinks.
    with session_scope() as db:
        staff = staff_keys.only_super_administrator(db)
        if staff is None:
            _say("No link was made: this is only for the one super administrator there is. "
                 "When there are more, another one makes the link in the staff area, on the "
                 "page \"Staff\".")  # fmt: skip
            return 1
        who, (name, last4) = staff.id, staff_keys.name_and_end(db, staff)
    _say(f"The only super administrator: {name}, the number that ends in {last4}.")
    if _ask("Make a link with which this person sets up a new authenticator? Type yes:") != "yes":
        _say("No link was made.")
        return 1
    if _ask("Asked once more: type the last four digits of that number:") != last4:
        _say("No link was made: those are not the digits.")
        return 1
    with session_scope() as db:
        staff = staff_keys.only_super_administrator(db)
        if staff is None or staff.id != who:
            _say("No link was made: the super administrators changed meanwhile.")
            return 1
        link = staff_keys.make_link(db, Actor.system(), staff, language=args.lang)
    _say("The link works once, until "
         f"{link.expires_at:%Y-%m-%d %H:%M} UTC. Give it to this person only, and say it is from "
         "you. They were told in Telegram that it was made.")  # fmt: skip
    _say(link.url)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
