"""A way back for the only super administrator there is (D-151, D-158).

    python -m markx.teams.staff_authenticator [--lang am|en]

Somebody of the staff who lost the authenticator, forgot the staff password, or both, gets a
link from another super administrator, in the staff area. When there is only one, nobody can
make it there: whoever runs the server makes it here (`deploy.sh staff-authenticator`,
docs/runbooks/staff-authenticator.md). It shows whom the link is for, asks what was lost, asks
twice, writes the audit log, and gives the link either to that person's own Telegram account,
through MarkX's bot, or to this screen: it stands in no log and no file.

Every question is one line and is answered by one line, so the answers may also be typed into
a pipe, where there is no terminal. An answer that is missing is a no.

The link alone opens nothing (`staff_keys`): the person signs in with their own Telegram
account and gives what they have not lost. Exit 0 when a link was made, 1 when not.
"""

from __future__ import annotations

import argparse
import os
import sys
import uuid

from markx.accounts.models import User
from markx.audit.service import Actor, record_by
from markx.core.brand import BRAND
from markx.core.db import session_scope
from markx.notifications import texts
from markx.notifications.push import PushSendError, get_push_sender
from markx.teams import staff_keys

# What the link then does, for whoever makes it.
_FOR: dict[str, str] = {
    "authenticator": "sets up a new authenticator, with the staff password",
    "password": "chooses a new staff password, with a code from the authenticator",
    "both": "sets up a new authenticator and a new staff password",
}
TEMPLATE = "auth.staff_link_here"


def _say(words: str) -> None:
    sys.stdout.write(words + "\n")
    sys.stdout.flush()


def _ask(words: str) -> str:
    """A line of its own: through a pipe the other side reads whole lines."""
    _say(words)
    return sys.stdin.readline().strip()


def _send(telegram_id: int, language: str, link: staff_keys.Link) -> str | None:
    """The link behind a button, straight to Telegram: not through the outbox, which would
    keep it in the database. None when Telegram took it, or why not."""
    sender = get_push_sender()
    if sender is None:
        return "there is no bot here"
    words = texts.STAFF_LINK_BUTTON["en" if language == "en" else "am"]
    try:
        sender.send(
            telegram_id=telegram_id, template=TEMPLATE, params={}, language=language,
            idempotency_key=str(uuid.uuid4()),
            reply_markup={"inline_keyboard": [[{"text": words, "url": link.url}]]},
        )  # fmt: skip
    except PushSendError as problem:
        return str(problem.code)
    return None


def _give_up(who: uuid.UUID, link: staff_keys.Link) -> None:
    with session_scope() as db:
        staff_keys.withdraw_link(db, link)
        record_by(db, Actor.system(), "staff.authenticator_link_not_sent", "staff_member", who)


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
                 "page \"Staff accounts\".")  # fmt: skip
            return 1
        who, known = staff.id, staff_keys.known_by(db, staff)
        user = db.get_one(User, staff.user_id)
        reachable = user.telegram_id is not None and get_push_sender() is not None
    _say(f"The only super administrator: {known.name}, {known.by}.")

    said = _ask("What was lost? Type authenticator, password or both:")
    lost = next((one for one in staff_keys.LOST if one == said), None)
    if lost is None:
        _say("No link was made: that is none of the three.")
        return 1
    if lost == "both" and (
        _ask("Neither the password nor a code will show who it is. Have you spoken with this "
             "person, on a number that you knew before? Type spoken:") != "spoken"
    ):  # fmt: skip
        _say("No link was made. Speak with them first.")
        return 1
    if _ask(f"Make a link with which this person {_FOR[lost]}? Type yes:") != "yes":
        _say("No link was made.")
        return 1
    if _ask(f"Asked once more: type {known.ask}:") != known.answer:
        _say("No link was made: that is not what stands there.")
        return 1
    if reachable:
        way = _ask(f"Where to? Type telegram: {BRAND}'s bot sends it to this person's own Telegram "
                   "account, and it stands on no screen. Type screen: it is shown here:")  # fmt: skip
    else:
        way = _ask(f"{BRAND}'s bot cannot write to this person here. Type screen to see the link "
                   "here and pass it on yourself:")  # fmt: skip
    if way not in (("telegram", "screen") if reachable else ("screen",)):
        _say("No link was made.")
        return 1

    with session_scope() as db:
        staff = staff_keys.only_super_administrator(db)
        if staff is None or staff.id != who:
            _say("No link was made: the super administrators changed meanwhile.")
            return 1
        user = db.get_one(User, staff.user_id)
        telegram_id, language = user.telegram_id, user.language
        link = staff_keys.make_link(
            db, Actor.system(), staff, lost=lost, spoken=lost == "both",
            given="telegram" if way == "telegram" else "screen",
            # The page in the language of the message that leads there.
            language=language if way == "telegram" else args.lang,
        )  # fmt: skip
    until = f"The link works once, until {link.expires_at:%Y-%m-%d %H:%M} UTC."
    if way == "telegram":
        why = _send(telegram_id, language, link) if telegram_id is not None else "no account"
        if why is not None:
            # First of all: whatever arrived there opens nothing.
            _give_up(who, link)
            _say(f"Telegram did not take it, or did not say so ({why}). The link opens nothing any "
                 "more; if a message arrived all the same, its button is dead. Begin again, and "
                 "choose screen if Telegram still does not take it.")  # fmt: skip
            return 1
        try:
            _say(f"Sent to this person's own Telegram account. {until} It is shown nowhere else.")
        except BrokenPipeError:  # nobody reads any more, and the link was sent
            os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stdout.fileno())
        return 0
    _say(f"{until} Give it to this person only, and say it is from you. They were told in "
         "Telegram that it was made.")  # fmt: skip
    _say(link.url)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
