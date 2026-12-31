"""Signing in on the website with Telegram (D-101, decision SI-1).

Everyone (buyers, sellers and staff) signs in with Telegram. On a phone the
button opens the Telegram app straight away; nothing is typed and no SMS is
paid for. The steps:

1. **The browser asks** (`start`). MarkX makes two random 256-bit values: a
   *token*, which goes into the link `https://t.me/<bot>?start=si-<token>`,
   and a *browser secret*, which goes into an HttpOnly cookie only that
   browser holds. Only keyed hashes of both are stored, with an expiry
   (`auth.telegram_sign_in_minutes`, PROVISIONAL P-101-1).
2. **Telegram opens the link** and sends the bot `/start si-<token>` from
   the person's Telegram account; Telegram, not the person, says who sent
   it (`open_from_telegram`). The bot answers with Telegram's own "share my
   phone number" button.
3. **The person shares their number** (`contact_from_telegram`). Telegram
   sends the contact with the sender's own user id; a contact that is not
   the sender's own, or that was forwarded, is not accepted. The number must
   be an Ethiopian mobile number. The bot then shows a code of six digits
   (`telegram_codes`).
4. **The person types the code on the page where they began** (`enter_code`):
   only the browser holding the secret can use it, once, before the expiry,
   and after five wrong tries it starts again. Only now does MarkX look for
   the account and choose, make or connect one (the rules below), and give
   the browser its session (`check`).

So nothing pressed in Telegram signs anybody in, makes an account or connects
one (F-25, decided by the founder; D-130): the code has to come back to the
page the sign-in began on, and the bot says with every code to type it only
there and to give it to nobody. Until then the page is told nothing about
the person's account either. They are also told of a new sign-in
(`auth.new_sign_in`).

**Which account (PROVISIONAL P-101-6, D-101).** T is the Telegram account,
P the number Telegram confirmed. One number is one account; one Telegram
account is one account.

"The account with T" is the account T belongs to (`users.bound_telegram_id`):
the first Telegram account ever attached to it, remembered for ever, even
after "Disconnect Telegram", which only stops messages.

* An account already has both T and P: that account.
* Neither exists: MarkX asks first (F-35, decided by the founder; D-120).
  The sign-in waits in the state `choosing`, keeping P only until the
  choice, and nothing is made until the person chooses, on the page or with
  the bot's two buttons. Those stand under the message with the code, for
  someone whose Telegram account no MarkX account has: pressed before the
  code was typed they are only noted (`choice`), and do what they say once
  it is (D-130):
  - "Create a new account": a new account with P and T, under the rules
    here, checked again at that moment;
  - "Sign in with email and connect Telegram": the person signs in with the
    email address and password of their account (`connect_chosen`, with
    every limit of `passwords.sign_in`), and T is connected to that account
    under the rules of connecting Telegram (`telegram_link._attach`: one
    Telegram account per account and one account per Telegram account,
    rule 2a of D-101, the wait after a staff recovery code); the account
    then gets P if nobody else has it, as below; a number on another
    account refuses it (one number, one account).
  The setting `auth.telegram_ask_before_new_account` (on) is the founder's
  decision; off, the new account is made at once, as before D-120.
* An account has P and has never had any Telegram account (it was made by
  SMS, or by number for a shop's team member or a new member of staff): T
  is NOT connected to it (F-36, decided by the founder; D-121). A phone
  number never connects Telegram to an existing account, because numbers
  are recycled and a number is not a person. MarkX asks first, exactly as
  when neither exists, without saying that the number has an account;
  "Create a new account" is then refused (`phone_on_other_account`: one
  number, one account), and "Sign in with email and connect Telegram"
  connects T when the person signs in to that very account with its
  password. The only other way in is an invitation link made for the
  person by whoever added them (`markx.accounts.invitations`).
* An account has P but belongs to a DIFFERENT Telegram account, connected or
  disconnected: refused. A number is never moved from one Telegram account
  to another automatically, because Ethiopian numbers are recycled; the
  person asks MarkX support (F-24).
* The account with T was disconnected from Telegram: signing in with T
  connects it again (only T can).
* The account with T has another number, and P belongs to nobody: the
  account's number becomes P (Telegram confirmed it), recorded in the audit
  log and told to the person in the app.
* The account with T has no number yet (made with an email address, D-119,
  then connected to T), and P belongs to nobody: the account gets P, which
  Telegram confirmed, recorded in the audit log.
* The account with T has another number and P belongs to a second account:
  refused (one number, one account).

Everything is OFF unless the bot is configured (`telegram_link.linking_available`):
the same bot, webhook and secret as connecting Telegram (D-093).
"""

from __future__ import annotations

import logging
import re
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from enum import StrEnum
from typing import Any

from sqlalchemy import Text, func, literal, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session as DbSession

from markx.accounts import recovery_codes, telegram_codes, telegram_link
from markx.accounts.models import (
    LANGUAGES,
    TelegramLinkFailure,
    TelegramSignIn,
    TelegramSignInChoice,
    TelegramSignInFailure,
    TelegramSignInStatus,
    User,
    UserStatus,
)
from markx.audit import service as audit
from markx.audit.service import Actor
from markx.core import ratelimit
from markx.core import settings_store as settings
from markx.core.brand import BRAND, BRAND_AM, named
from markx.core.config import get_config
from markx.core.errors import AppError, RateLimited
from markx.core.ids import uuid7
from markx.core.phone import InvalidPhoneNumber, mask_phone, normalize_phone
from markx.core.security import keyed_hash, new_token
from markx.notifications import security
from markx.notifications import service as notifications
from markx.rules import service as rules

logger = logging.getLogger("markx.accounts.telegram_sign_in")

# The prefix that tells a sign-in link from a connection link (D-093), whose
# token is 43 characters with no prefix.
PAYLOAD_PREFIX = "si-"
PAYLOAD = re.compile(r"si-([A-Za-z0-9_-]{43})")
# `/start si-<token>` and shared numbers one Telegram account may send in an hour.
ATTEMPTS_PER_TELEGRAM_ACCOUNT_PER_HOUR = 20
# The first key of the advisory lock taken for one phone number. "MXPH".
_PHONE_LOCK_SPACE = 0x4D585048
# F-36, decided by the founder (D-121): a phone number NEVER connects
# Telegram to an existing account. Before D-121 the first Telegram account
# that shared an account's number was connected to it when the account had
# never had a Telegram account. That path is kept below for one reason only:
# the tests written before D-121 that rely on it (six to test other rules,
# three that tested the old rule itself) keep running exactly as they were written
# (`tests/conftest.py`). This switch is off, and nothing in MarkX turns it
# on: no setting, no environment variable, no route. A test says so
# (`test_no_setting_and_no_code_path_brings_the_old_rule_back`).
_NUMBER_CONNECTS_AS_BEFORE_D121 = False


class State(StrEnum):
    """What the browser is told about its sign-in. Never a number or an id."""

    NONE = "none"  # nothing started in this browser, or it was replaced
    WAITING = "waiting"  # the link was not opened in Telegram yet
    WAITING_FOR_PHONE = "waiting_for_phone"  # opened; the number was not shared yet
    # The bot showed a code; it is typed on this page (F-25, D-130)
    WAITING_FOR_CODE = "waiting_for_code"
    # No MarkX account has this Telegram account: new account, or email (F-35)
    CHOOSING = "choosing"
    SIGNED_IN = "signed_in"  # done: the session cookie came with this answer
    EXPIRED = "expired"
    REFUSED = "refused"


@dataclass(frozen=True, slots=True)
class Started:
    link: str
    browser_secret: str
    expires_at: datetime


@dataclass(frozen=True, slots=True)
class Checked:
    state: State
    expires_at: datetime | None = None
    reason: str | None = None
    user: User | None = None
    session_token: str | None = None
    is_new_account: bool = False
    # While the code is waited for: wrong tries it still allows (D-130).
    tries_left: int | None = None
    # What the person already chose in the bot (F-35; `TelegramSignInChoice`).
    choice: str | None = None


def _now() -> datetime:
    return datetime.now(UTC)


def available() -> bool:
    return telegram_link.linking_available()


def require_available() -> None:
    if not available():
        raise AppError(
            "telegram_sign_in_unavailable",
            "Signing in with Telegram is not available yet.",
            status_code=503,
        )


def token_hash(token: str) -> bytes:
    return keyed_hash("telegram-sign-in", token)


def browser_hash(secret: str) -> bytes:
    return keyed_hash("telegram-sign-in-browser", secret)


# -- 1. the browser asks ------------------------------------------------------------------


def start(db: DbSession, *, ip: str | None, language: str, previous_secret: str | None) -> Started:
    """A new one-time sign-in link and the secret only this browser keeps.
    A sign-in this browser started before and did not finish stops working."""
    require_available()
    ratelimit.hit(
        f"telegram:sign-in:ip:{ip or 'unknown'}",
        settings.get_int(db, "auth.telegram_sign_ins_per_ip_per_hour"),
        timedelta(hours=1),
    )
    now = _now()
    if previous_secret:
        _revoke(db, TelegramSignIn.browser_hash == browser_hash(previous_secret), now)
    token, secret = new_token(), new_token()
    expires_at = now + timedelta(minutes=settings.get_int(db, "auth.telegram_sign_in_minutes"))
    db.add(
        TelegramSignIn(
            id=uuid7(),
            token_hash=token_hash(token),
            browser_hash=browser_hash(secret),
            language=language if language in LANGUAGES else "am",
            created_at=now,
            expires_at=expires_at,
            ip=ip,
        )
    )
    db.flush()
    username = telegram_link.bot_username()
    return Started(
        link=f"https://t.me/{username}?start={PAYLOAD_PREFIX}{token}",
        browser_secret=secret,
        expires_at=expires_at,
    )


def _revoke(db: DbSession, condition: Any, now: datetime) -> None:
    db.execute(
        update(TelegramSignIn)
        .where(
            condition,
            TelegramSignIn.status.in_(
                (
                    TelegramSignInStatus.PENDING,
                    TelegramSignInStatus.OPENED,
                    TelegramSignInStatus.CODE_SHOWN,
                    TelegramSignInStatus.CHOOSING,
                )
            ),
        )
        .values(status=TelegramSignInStatus.REVOKED, finished_at=now, phone=None)
        .execution_options(synchronize_session=False)
    )


# -- 4. the browser collects its session --------------------------------------------------


def check(
    db: DbSession,
    *,
    browser_secret: str | None,
    start_session: Any,
) -> Checked:
    """Where this browser's sign-in stands; once Telegram confirmed it, the
    session (exactly once). `start_session(user, is_new_account) -> token`
    makes the session, so the caller decides its kind and transport."""
    if not browser_secret:
        return Checked(State.NONE)
    row = db.scalar(
        select(TelegramSignIn)
        .where(TelegramSignIn.browser_hash == browser_hash(browser_secret))
        .with_for_update()
    )
    if row is None or row.status in (TelegramSignInStatus.REVOKED, TelegramSignInStatus.CONSUMED):
        return Checked(State.NONE)
    now = _now()
    if row.status == TelegramSignInStatus.REFUSED:
        return Checked(State.REFUSED, reason=row.failure_reason)
    if row.expires_at <= now:
        return Checked(State.EXPIRED)
    if row.status == TelegramSignInStatus.PENDING:
        return Checked(State.WAITING, expires_at=row.expires_at)
    if row.status == TelegramSignInStatus.OPENED:
        return Checked(State.WAITING_FOR_PHONE, expires_at=row.expires_at)
    if row.status == TelegramSignInStatus.CODE_SHOWN:
        return Checked(
            State.WAITING_FOR_CODE, expires_at=row.expires_at,
            tries_left=telegram_codes.CODE_TRIES - row.code_attempts,
        )  # fmt: skip
    if row.code_typed_at is None:
        # Confirmed before MarkX asked for a code (D-130): starts again.
        return Checked(State.EXPIRED)
    if row.status == TelegramSignInStatus.CHOOSING:
        # Nothing was made: the person has not chosen yet (F-35, D-120).
        return Checked(State.CHOOSING, expires_at=row.expires_at, choice=row.choice)
    assert row.status == TelegramSignInStatus.CONFIRMED
    assert row.user_id is not None
    user = db.get(User, row.user_id)
    row.status = TelegramSignInStatus.CONSUMED
    row.finished_at = now
    if user is None or user.status != UserStatus.ACTIVE:
        db.flush()
        return Checked(State.REFUSED, reason=TelegramSignInFailure.ACCOUNT_INACTIVE.value)
    telegram_link._lock_user(db, user.id)  # so nothing begins meanwhile
    if recovery_codes.telegram_removal_waits(db, user.id):
        # Taken off for good between the code and this moment (D-135).
        db.flush()
        return Checked(State.REFUSED, reason=TelegramSignInFailure.TELEGRAM_BEING_REMOVED.value)
    # An account made after this sign-in began was made by it.
    is_new_account = user.created_at >= row.created_at
    token = start_session(user, is_new_account)
    audit.record_by(
        db, Actor(type="user", user_id=user.id), "auth.telegram_sign_in", "user", user.id,
        after={"sign_in_id": str(row.id)},
    )  # fmt: skip
    db.flush()
    return Checked(State.SIGNED_IN, user=user, session_token=token, is_new_account=is_new_account)


# -- 2. and 3. what Telegram tells the bot ----------------------------------------------------

REPLIES: dict[str, str] = named(
    {
        "share_phone": telegram_codes.both(
            am="ወደ [[brand:am]] ለመግባት ከታች ያለውን «📱 ስልክ ቁጥሬን አጋራ» ቁልፍ ይጫኑ። ይህን የሚያደርጉት እርስዎ ራስዎ አሁን ወደ "
            "[[brand:am]] ለመግባት ከጀመሩ ብቻ ነው፤ ሌላ ሰው ሊንኩን ከላከልዎ አይቀጥሉ።",
            en="To sign in to [[brand]], press “📱 Share my phone number” below. Only continue if you "
            "started signing in to [[brand]] yourself just now; if someone sent you this link, stop.",
        ),
        # With the code on a line of its own above it (`telegram_codes.message`).
        "code": telegram_codes.both(
            am=f"ይህ ወደ [[brand:am]] የሚገቡበት ኮድዎ ነው። {telegram_codes.NEVER_GIVE['am']} እርስዎ ራስዎ ካልጀመሩ ምንም "
            "አያድርጉ፤ ኮዱ ሳይጻፍ ማንም አይገባም።",
            en=f"This is your code to sign in to [[brand]]. {telegram_codes.NEVER_GIVE['en']} If you did "
            "not start this yourself, do nothing: nobody is signed in without the code.",
        ),
        "invalid": telegram_codes.both(
            am="ይህ የመግቢያ ሊንክ አይሠራም ወይም ጊዜው አልፏል። በ[[brand:am]] ገጹ ላይ እንደገና «በቴሌግራም ቀጥል»ን ይጫኑ።",
            en="This sign-in link is not valid or has expired. Press “Continue with Telegram” on the "
            "[[brand]] page again.",
        ),
        "own_number_only": telegram_codes.both(
            am="እባክዎ ከታች ያለውን ቁልፍ ተጠቅመው የራስዎን ቁጥር ያጋሩ።",
            en="Please share your own number with the button below.",
        ),
        "nothing_waiting": telegram_codes.both(
            am="በመጠባበቅ ላይ ያለ የመግቢያ ጥያቄ የለም። በ[[brand:am]] ገጹ ላይ «በቴሌግራም ቀጥል»ን ይጫኑ።",
            en="No sign-in is waiting. Press “Continue with Telegram” on the [[brand]] page.",
        ),
        "not_ethiopian": telegram_codes.both(
            am="[[brand:am]] የኢትዮጵያ ሞባይል ቁጥር (+2519… ወይም +2517…) ያስፈልገዋል። ይህ የቴሌግራም መለያ ሌላ ቁጥር አለው።",
            en="[[brand]] needs an Ethiopian mobile number (+2519… or +2517…). This Telegram account "
            "has another number.",
        ),
        "refused": telegram_codes.both(
            am="በዚህ የቴሌግራም መለያ መግባት አልተቻለም። ለምን እንደሆነ በ[[brand:am]] ገጹ ላይ ያያሉ።",
            en="Signing in with this Telegram account was not possible. The [[brand]] page says why.",
        ),
        "press_again": telegram_codes.both(
            am="ትንሽ ቆይተው ቁልፉን እንደገና ይጫኑ።",
            en="Please press the button again in a moment.",
        ),
        # F-35 (D-120): no MarkX account has this Telegram account yet. With the
        # code above it, as "code" (D-130).
        "choose": telegram_codes.both(
            am=f"ይህ የ[[brand:am]] ኮድዎ ነው። {telegram_codes.NEVER_GIVE['am']} እርስዎ ራስዎ ካልጀመሩ ምንም አያድርጉ።\n"
            "ይህን የቴሌግራም መለያ የሚጠቀም የ[[brand:am]] መለያ እስካሁን የለም። አዲስ መለያ ይፍጠሩ፤ ወይም በኢሜይል አድራሻ የተከፈተ "
            "የ[[brand:am]] መለያ ካለዎት ሁለተኛ መለያ እንዳይኖርዎ በኢሜይል ይግቡና ቴሌግራምን ያገናኙ። ከታች ወይም በ[[brand:am]] ገጹ ላይ "
            "ይምረጡ። ኮዱን በገጹ ላይ እስኪጽፉ ድረስ ምንም አይፈጠርም፣ ምንም አይገናኝም።",
            en=f"This is your [[brand]] code. {telegram_codes.NEVER_GIVE['en']} If you did not start "
            "this yourself, do nothing.\n"
            "No [[brand]] account uses this Telegram account yet. Create a new account, or, if you "
            "already have [[a brand]] account with an email address, sign in with email and connect "
            "Telegram, so you do not get a second account. Choose below or on the [[brand]] page. "
            "Nothing is made or connected until you type the code on that page.",
        ),
        "create_after_code": telegram_codes.both(
            am=f"እሺ፦ አዲስ መለያ። የሚፈጠረው ኮዱን ሲጽፉ ነው። {telegram_codes.NEVER_GIVE['am']}",
            en="All right: a new account. It is made when you type the code. "
            f"{telegram_codes.NEVER_GIVE['en']}",
        ),
        "email_after_code": telegram_codes.both(
            am="እሺ፦ በኢሜይል። መጀመሪያ ኮዱን ይጻፉ፣ ከዚያ እዚያው ገጽ ላይ በመለያዎ ኢሜይል አድራሻና የይለፍ ቃል ይግቡ፤ ያኔ ይህ የቴሌግራም "
            f"መለያ ከዚያ መለያ ጋር ይገናኛል። አዲስ መለያ አይፈጠርም። {telegram_codes.NEVER_GIVE['am']}",
            en="All right: with email. First type the code, then sign in on that page with your "
            "account's email address and password; this Telegram account is connected to that "
            f"account then. No new account is made. {telegram_codes.NEVER_GIVE['en']}",
        ),
        # Pressed once the code was typed on the page.
        "created": telegram_codes.both(
            am="✅ አዲሱ የ[[brand:am]] መለያዎ ተፈጥሯል። አሁን ወደ [[brand:am]] ገጹ ይመለሱ።",
            en="✅ Your new [[brand]] account is made. Go back to the [[brand]] page now.",
        ),
        "use_email": telegram_codes.both(
            am="ወደ [[brand:am]] ገጹ ይመለሱና በመለያዎ ኢሜይል አድራሻና የይለፍ ቃል ይግቡ። ከዚያ ይህ የቴሌግራም መለያ ከዚያ መለያ ጋር "
            "ይገናኛል። አዲስ መለያ አይፈጠርም።",
            en="Go back to the [[brand]] page and sign in there with your account's email address and "
            "password. This Telegram account is then connected to that account. No new account "
            "is made.",
        ),
    }
)

SHARE_BUTTON = telegram_codes.both_on_a_button(am="📱 ስልክ ቁጥሬን አጋራ", en="Share my phone number")
_ASK_FOR_PHONE = {
    "keyboard": [[{"text": SHARE_BUTTON, "request_contact": True}]],
    "resize_keyboard": True,
    "one_time_keyboard": True,
}
_REMOVE_KEYBOARD = {"remove_keyboard": True}
# F-35 (D-120): the bot's two choices, under the message with the code.
CREATE_BUTTON = telegram_codes.both_on_a_button(am="🆕 አዲስ መለያ ፍጠር", en="Create a new account")
EMAIL_BUTTON = telegram_codes.both_on_a_button(
    am="✉️ በኢሜይል ግባና ቴሌግራምን አገናኝ", en="Sign in with email and connect Telegram"
)
CHOICES = {
    "si:create": TelegramSignInChoice.CREATE,
    "si:email": TelegramSignInChoice.EMAIL,
    # A keyboard from before D-130 sends the button's text.
    CREATE_BUTTON: TelegramSignInChoice.CREATE,
    EMAIL_BUTTON: TelegramSignInChoice.EMAIL,
}
_CHOICE_ROWS = [
    [{"text": CREATE_BUTTON, "callback_data": "si:create"}],
    [{"text": EMAIL_BUTTON, "callback_data": "si:email"}],
]
_AFTER_CODE = {
    TelegramSignInChoice.CREATE: "create_after_code",
    TelegramSignInChoice.EMAIL: "email_after_code",
}


def _reply(chat_id: int, key: str, markup: dict[str, Any] | None = None) -> dict[str, Any]:
    return telegram_link.WebhookReply.message(chat_id, REPLIES[key], reply_markup=markup)


def _telegram_ref(telegram_id: int) -> str:
    return keyed_hash("telegram-ref", str(telegram_id)).hex()[:32]


def _limited(telegram_id: int) -> bool:
    try:
        ratelimit.hit(
            f"telegram:sign-in:tg:{_telegram_ref(telegram_id)}",
            ATTEMPTS_PER_TELEGRAM_ACCOUNT_PER_HOUR,
            timedelta(hours=1),
        )
    except RateLimited:
        return True
    return False


def open_from_telegram(db: DbSession, token: str, telegram_id: int) -> dict[str, Any] | None:
    """`/start si-<token>` from `telegram_id`. Returns the bot's answer, or
    None when the account is past its hourly limit (nothing is answered)."""
    if _limited(telegram_id):
        return None
    now = _now()
    row = db.scalar(
        select(TelegramSignIn)
        .where(TelegramSignIn.token_hash == token_hash(token))
        .with_for_update()
    )
    if row is not None and row.expires_at > now and row.telegram_id == telegram_id:
        # Opened again by the same Telegram account, before the code was
        # typed: the bot's answer was lost on the way. Nothing changes.
        if row.status == TelegramSignInStatus.OPENED:
            return _reply(telegram_id, "share_phone", _ASK_FOR_PHONE)
        if row.status == TelegramSignInStatus.CODE_SHOWN:
            return _show_code(db, row)
    if row is None or row.status != TelegramSignInStatus.PENDING or row.expires_at <= now:
        logger.info("telegram sign-in link refused", extra={"outcome": "invalid"})
        return _reply(telegram_id, "invalid", _REMOVE_KEYBOARD)
    # One sign-in at a time per Telegram account: an earlier one that was
    # opened and not finished stops working.
    _revoke(
        db,
        (TelegramSignIn.telegram_id == telegram_id) & (TelegramSignIn.id != row.id),
        now,
    )
    row.status = TelegramSignInStatus.OPENED
    row.telegram_id = telegram_id
    row.opened_at = now
    db.flush()
    logger.info("telegram sign-in link opened", extra={"outcome": "opened"})
    return _reply(telegram_id, "share_phone", _ASK_FOR_PHONE)


def contact_from_telegram(
    db: DbSession, message: dict[str, Any], telegram_id: int
) -> dict[str, Any] | None:
    """A shared contact from `telegram_id` in its private chat with the bot.
    The bot shows the code; nothing is looked up for the page, made or
    connected (D-130)."""
    if _limited(telegram_id):
        return None
    now = _now()
    row = db.scalar(
        select(TelegramSignIn)
        .where(
            TelegramSignIn.telegram_id == telegram_id,
            # Shared once more while the code is waited for: it is shown again.
            TelegramSignIn.status.in_(
                (TelegramSignInStatus.OPENED, TelegramSignInStatus.CODE_SHOWN)
            ),
            TelegramSignIn.expires_at > now,
        )
        .order_by(TelegramSignIn.opened_at.desc())
        .limit(1)
        .with_for_update()
    )
    if row is None:
        return _reply(telegram_id, "nothing_waiting", _REMOVE_KEYBOARD)
    contact = message.get("contact")
    forwarded = any(key in message for key in ("forward_origin", "forward_from", "forward_date"))
    owner = contact.get("user_id") if isinstance(contact, dict) else None
    raw_phone = contact.get("phone_number") if isinstance(contact, dict) else None
    # Telegram fills `user_id` with the account a number belongs to; only the
    # sender's own number, shared (not forwarded), proves anything.
    if (
        forwarded
        or owner != telegram_id
        or isinstance(owner, bool)
        or not isinstance(raw_phone, str)
    ):
        return _reply(telegram_id, "own_number_only", _ASK_FOR_PHONE)
    try:
        phone = normalize_phone(raw_phone if raw_phone.startswith("+") else f"+{raw_phone}")
    except InvalidPhoneNumber:
        _refuse(db, row, TelegramSignInFailure.PHONE_NOT_ETHIOPIAN, now)
        return _reply(telegram_id, "not_ethiopian", _REMOVE_KEYBOARD)
    row.status = TelegramSignInStatus.CODE_SHOWN
    row.phone = phone
    db.flush()
    logger.info("telegram sign-in waits for its code", extra={"outcome": "code_shown"})
    return _show_code(db, row)


def code_again(db: DbSession, telegram_id: int) -> dict[str, Any] | None:
    """The code this Telegram account was shown and that is still waited for;
    None where there is none. For an answer that was lost on its way to
    Telegram (`telegram_link.handle_update`). Changes nothing."""
    row = db.scalar(
        select(TelegramSignIn)
        .where(
            TelegramSignIn.telegram_id == telegram_id,
            TelegramSignIn.status == TelegramSignInStatus.CODE_SHOWN,
            TelegramSignIn.expires_at > _now(),
        )
        .order_by(TelegramSignIn.opened_at.desc())
        .limit(1)
    )
    return _show_code(db, row) if row is not None else None


def _show_code(db: DbSession, row: TelegramSignIn) -> dict[str, Any]:
    """The bot's message with the code, and with F-35's two choices when it
    looks as if they will be needed. Only this Telegram account reads it."""
    assert row.telegram_id is not None
    assert row.phone is not None
    code = telegram_codes.code_for("sign-in", row.id, row.telegram_id)
    if row.choice is not None:
        text = REPLIES[_AFTER_CODE[TelegramSignInChoice(row.choice)]]
        return telegram_codes.message(row.telegram_id, code, text)
    if _will_be_asked(db, row.telegram_id, row.phone):
        text = REPLIES["choose"] + _rules_of_a_new_account(db)
        return telegram_codes.message(row.telegram_id, code, text, _CHOICE_ROWS)
    text = REPLIES["code"]
    if _may_create_at_once(db) and _ids(db, row.telegram_id, row.phone) == (None, None):
        text += _rules_of_a_new_account(db)  # the code itself makes the account
    return telegram_codes.message(row.telegram_id, code, text)


def _rules_of_a_new_account(db: DbSession) -> str:
    """What the page says beside "Create a new account" (D-153): the terms that somebody
    accepts and the privacy notice, with their addresses. Nothing while neither holds."""
    origin = get_config().public_origin.rstrip("/")
    names = {
        "buyers": ("አዲስ መለያ ሲፈጥሩ የገዢዎችን ደንብ ይቀበላሉ፦", "By making a new account you accept the terms for buyers:"),
        "privacy": (f"{BRAND_AM} የትኛውን መረጃ እንደሚይዝ፦", f"Which data {BRAND} keeps:"),
    }  # fmt: skip
    held = [kind for kind in names if rules.in_force(db, kind) is not None]
    return "".join(
        "\n\n" + "\n".join(f"{names[kind][i]} {origin}/{lang}/rules/{kind}" for kind in held)
        for i, lang in enumerate(("am", "en"))
        if held
    )


def _will_be_asked(db: DbSession, telegram_id: int, phone: str) -> bool:
    """Whether the question of F-35 will come once the code was typed, as it
    stands now. `_settle_account` decides then."""
    by_telegram, by_phone = _ids(db, telegram_id, phone)
    if by_telegram is not None or _may_create_at_once(db):
        return False
    holder = db.get(User, by_phone) if by_phone is not None else None
    return holder is None or (
        holder.bound_telegram_id is None and not _NUMBER_CONNECTS_AS_BEFORE_D121
    )


@dataclass(frozen=True, slots=True)
class CodeTyped:
    right: bool


def enter_code(db: DbSession, browser_secret: str | None, raw: str) -> CodeTyped | None:
    """The code from the bot, typed in the browser that began (F-25, D-130).
    A right one settles the account under the rules in the module's
    docstring; the browser then collects its session with `check`. A wrong
    one is counted. None: no code is waited for in this browser."""
    require_available()
    typed = telegram_codes.read_typed(raw)
    row = (
        db.scalar(
            select(TelegramSignIn)
            .where(TelegramSignIn.browser_hash == browser_hash(browser_secret))
            .with_for_update()
        )
        if browser_secret
        else None
    )
    now = _now()
    if row is None or row.status != TelegramSignInStatus.CODE_SHOWN or row.expires_at <= now:
        return None
    assert row.telegram_id is not None
    assert row.phone is not None
    if not telegram_codes.is_right(typed, "sign-in", row.id, row.telegram_id):
        row.code_attempts += 1
        logger.info("telegram sign-in code wrong", extra={"tries": row.code_attempts})
        if row.code_attempts >= telegram_codes.CODE_TRIES:
            _refuse(db, row, TelegramSignInFailure.WRONG_CODES, now)
        db.flush()
        return CodeTyped(right=False)
    create = _may_create_at_once(db) or row.choice == TelegramSignInChoice.CREATE
    try:
        failure = _settle_account(db, row, row.telegram_id, row.phone, now, create=create)
    except _Changed:
        # Another sign-in for the same number or Telegram account moved
        # something at this very moment. The code is not used up.
        raise _busy() from None
    if failure is not None:
        _refuse(db, row, failure, now)
    row.code_typed_at = now
    db.flush()
    return CodeTyped(right=True)


def _may_create_at_once(db: DbSession) -> bool:
    """Whether a sign-in may make a new account without asking: only with
    `auth.telegram_ask_before_new_account` off (F-35, D-120)."""
    return not settings.get_bool(db, "auth.telegram_ask_before_new_account")


def _refuse(
    db: DbSession, row: TelegramSignIn, failure: TelegramSignInFailure, now: datetime
) -> None:
    row.status = TelegramSignInStatus.REFUSED
    row.failure_reason = failure.value
    row.finished_at = now
    row.phone = None
    db.flush()
    logger.info("telegram sign-in refused", extra={"outcome": failure.value})


def _reconnect(db: DbSession, user: User, telegram_id: int, now: datetime) -> None:
    """The account's own Telegram account signed in after "Disconnect
    Telegram": connect it again, as signing in with it always did."""
    assert user.bound_telegram_id in (None, telegram_id)
    if user.telegram_id is not None:
        return
    user.telegram_id = telegram_id
    user.bound_telegram_id = telegram_id
    user.telegram_linked_at = now
    user.telegram_unlinked_at = None
    user.telegram_refused_at = None
    db.flush()
    telegram_link._revoke_pending(db, user.id, now)
    audit.record_by(
        db, Actor(type="user", user_id=user.id), "telegram.linked", "user", user.id,
        after={"method": "telegram_sign_in"},
    )  # fmt: skip
    # Its messages go there again: the owner is told as of any connecting.
    security.tell(db, user, security.TELEGRAM_CONNECTED)


class _Changed(Exception):
    """The accounts involved changed between reading and locking them."""


def _lock_phone(db: DbSession, phone: str) -> None:
    db.execute(
        select(
            func.pg_advisory_xact_lock(_PHONE_LOCK_SPACE, func.hashtext(literal(phone, type_=Text)))
        )
    )


def _ids(db: DbSession, telegram_id: int, phone: str) -> tuple[uuid.UUID | None, uuid.UUID | None]:
    # The account T belongs to, connected or disconnected (P-101-6).
    by_telegram = db.scalar(
        select(User.id).where(
            (User.bound_telegram_id == telegram_id) | (User.telegram_id == telegram_id)
        )
    )
    by_phone = db.scalar(select(User.id).where(User.phone == phone))
    return by_telegram, by_phone


def _settle_account(
    db: DbSession,
    row: TelegramSignIn,
    telegram_id: int,
    phone: str,
    now: datetime,
    *,
    create: bool,
    rules_seen: dict[str, int] | None = None,
) -> TelegramSignInFailure | None:
    """Choose, connect or create the account (the rules in the module's
    docstring), and mark the sign-in confirmed. Where a new account would be
    made and `create` is false, nothing is made: the sign-in waits for the
    person's choice (`choosing`, F-35). Locks in the order used everywhere
    for Telegram (D-093): users' rows (ascending id), then the Telegram
    account's advisory lock; then the number's."""
    first = _ids(db, telegram_id, phone)
    for user_id in sorted({i for i in first if i is not None}):
        telegram_link._lock_user(db, user_id)
    telegram_link._lock_telegram_account(db, telegram_id)
    _lock_phone(db, phone)
    if _ids(db, telegram_id, phone) != first:
        raise _Changed
    by_telegram_id, by_phone_id = first
    by_telegram = db.get(User, by_telegram_id) if by_telegram_id else None
    by_phone = db.get(User, by_phone_id) if by_phone_id else None
    if by_telegram is not None and by_phone is not None:
        if by_telegram.id != by_phone.id:
            return TelegramSignInFailure.PHONE_IN_USE
        user = by_telegram
        if user.status != UserStatus.ACTIVE:
            return TelegramSignInFailure.ACCOUNT_INACTIVE
        if recovery_codes.telegram_removal_waits(db, user.id):
            return TelegramSignInFailure.TELEGRAM_BEING_REMOVED
        _reconnect(db, user, telegram_id, now)
    elif by_telegram is not None:
        # The same Telegram account, a new number Telegram confirmed, and
        # nobody else has it: the account's number follows (P-101-6).
        user = by_telegram
        if user.status != UserStatus.ACTIVE:
            return TelegramSignInFailure.ACCOUNT_INACTIVE
        if recovery_codes.telegram_removal_waits(db, user.id):
            return TelegramSignInFailure.TELEGRAM_BEING_REMOVED
        before = user.phone
        try:
            with db.begin_nested():
                user.phone = phone
                db.flush()
        except IntegrityError:
            db.refresh(user)
            return TelegramSignInFailure.PHONE_IN_USE
        _reconnect(db, user, telegram_id, now)
        if before is None:
            # An account made with an email address (D-119) gets its first
            # number: nothing changed that the person must be warned about.
            audit.record_by(
                db, Actor(type="user", user_id=user.id), "account.phone_added", "user", user.id,
                after={"phone": mask_phone(phone), "confirmed_by": "telegram"},
            )  # fmt: skip
        else:
            audit.record_by(
                db, Actor(type="user", user_id=user.id), "account.phone_changed", "user",
                user.id, before={"phone": mask_phone(before)},
                after={"phone": mask_phone(phone), "confirmed_by": "telegram"},
            )  # fmt: skip
            notifications.notify(db, user.id, "auth.phone_changed")
    elif by_phone is not None:
        user = by_phone
        if user.telegram_id is not None and user.telegram_id != telegram_id:
            # Never moved automatically (P-101-6): numbers are recycled.
            return TelegramSignInFailure.PHONE_ON_OTHER_TELEGRAM
        if user.bound_telegram_id is not None and user.bound_telegram_id != telegram_id:
            # The same, after "Disconnect Telegram": the account still belongs
            # to the Telegram account it had. A stranger given the old number
            # never takes it over (P-101-6); support decides (F-24).
            return TelegramSignInFailure.PHONE_ON_OTHER_TELEGRAM
        if not _NUMBER_CONNECTS_AS_BEFORE_D121:
            # F-36 (D-121): the account never had a Telegram account, and a
            # number alone never connects one to it. Ask first, as for anyone
            # whose Telegram account has no MarkX account (F-35); a new
            # account cannot have this number (one number, one account).
            if create:
                return TelegramSignInFailure.PHONE_ON_OTHER_ACCOUNT
            _wait_for_the_choice(db, row, phone)
            return None
        failure = _connect_by_number_as_before_d121(db, user, telegram_id, now)
        if failure is not None:
            return failure
    elif not create:
        # F-35 (D-120): ask first; nothing is made until they choose.
        _wait_for_the_choice(db, row, phone)
        return None
    else:
        user = User(
            id=uuid7(),
            phone=phone,
            language=row.language,
            telegram_id=telegram_id,
            bound_telegram_id=telegram_id,
            telegram_linked_at=now,
        )
        try:
            with db.begin_nested():
                db.add(user)
                db.flush()
        except IntegrityError:
            raise _Changed from None
        audit.record_by(
            db, Actor(type="user", user_id=user.id), "account.created", "user", user.id,
            after={"method": "telegram_sign_in"},
        )  # fmt: skip
        # What the page showed, or else what the bot did, above the code (`_show_code`).
        rules.registered(db, user, rules.for_a_person(db) if rules_seen is None else rules_seen)

    if user.status != UserStatus.ACTIVE:
        return TelegramSignInFailure.ACCOUNT_INACTIVE
    row.status = TelegramSignInStatus.CONFIRMED
    row.user_id = user.id
    row.confirmed_at = now
    row.phone = None
    db.flush()
    logger.info("telegram sign-in confirmed", extra={"outcome": "confirmed"})
    return None


def _wait_for_the_choice(db: DbSession, row: TelegramSignIn, phone: str) -> None:
    """Nothing is made or connected: the sign-in waits for the person's
    choice (F-35, D-120), keeping the number only until then."""
    row.status = TelegramSignInStatus.CHOOSING
    row.phone = phone
    db.flush()
    logger.info("telegram sign-in waits for a choice", extra={"outcome": "choosing"})


def _connect_by_number_as_before_d121(
    db: DbSession, user: User, telegram_id: int, now: datetime
) -> TelegramSignInFailure | None:
    """NOT how MarkX works since D-121 (see `_NUMBER_CONNECTS_AS_BEFORE_D121`,
    which is off): the old rule, kept only so that the tests written before
    D-121 run as they were written. It connected the Telegram account to the
    account that had its number and had never had a Telegram account."""
    if user.status != UserStatus.ACTIVE:
        return TelegramSignInFailure.ACCOUNT_INACTIVE
    if (
        user.bound_telegram_id is None
        and recovery_codes.telegram_blocked_until(db, user.id, now) is not None
    ):
        # Recovered with a staff code or a link by email a few days ago: no new
        # Telegram account takes the account yet (D-119, P-119-20; D-122, P-122-9).
        return TelegramSignInFailure.RECENTLY_RECOVERED
    try:
        with db.begin_nested():
            user.telegram_id = telegram_id
            user.bound_telegram_id = telegram_id
            user.telegram_linked_at = now
            user.telegram_unlinked_at = None
            user.telegram_refused_at = None
            db.flush()
    except IntegrityError:
        db.refresh(user)
        raise _Changed from None
    telegram_link._revoke_pending(db, user.id, now)
    audit.record_by(
        db, Actor(type="user", user_id=user.id), "telegram.linked", "user", user.id,
        after={"method": "telegram_sign_in"},
    )  # fmt: skip
    return None


# -- F-35 (D-120): the person's choice ------------------------------------------------------


def _waiting_choice(db: DbSession, condition: Any, now: datetime) -> TelegramSignIn | None:
    """The sign-in waiting for this person's choice, locked, if any."""
    return db.scalar(
        select(TelegramSignIn)
        .where(
            condition,
            TelegramSignIn.status == TelegramSignInStatus.CHOOSING,
            # Only once the code was typed in the browser that began (D-130).
            TelegramSignIn.code_typed_at.is_not(None),
            TelegramSignIn.expires_at > now,
        )
        .order_by(TelegramSignIn.opened_at.desc())
        .limit(1)
        .with_for_update()
    )


def _no_choice_waiting() -> AppError:
    return AppError(
        "telegram_choice_not_waiting",
        "No Telegram sign-in is waiting for your choice in this browser. Start again with "
        "“Continue with Telegram”.",
        status_code=409,
    )


def _busy() -> AppError:
    return AppError(
        "telegram_sign_in_busy",
        "Something changed at this very moment. Please try again.",
        status_code=409,
    )


def waiting_choice(db: DbSession, browser_secret: str | None) -> TelegramSignIn:
    """The sign-in this browser started that waits for the person's choice;
    refused when there is none (expired, finished, or another browser's)."""
    require_available()
    row = (
        _waiting_choice(db, TelegramSignIn.browser_hash == browser_hash(browser_secret), _now())
        if browser_secret
        else None
    )
    if row is None:
        raise _no_choice_waiting()
    return row


def _create_chosen(
    db: DbSession, row: TelegramSignIn, now: datetime, rules_seen: dict[str, int] | None = None
) -> TelegramSignInFailure | None:
    """ "Create a new account": settled under the usual rules, checked again
    now, so whatever changed while the person chose is respected."""
    assert row.telegram_id is not None
    assert row.phone is not None
    failure = _settle_account(
        db, row, row.telegram_id, row.phone, now, create=True, rules_seen=rules_seen
    )
    if failure is not None:
        _refuse(db, row, failure, now)
    return failure


def create_chosen(
    db: DbSession, browser_secret: str | None, rules_seen: dict[str, int] | None = None
) -> None:
    """The page's "Create a new account". The browser then collects its
    session with `check`, as after any Telegram sign-in. `rules_seen`: the
    versions of MarkX's rules that the page showed (D-153)."""
    row = waiting_choice(db, browser_secret)
    try:
        _create_chosen(db, row, _now(), rules_seen)
    except _Changed:
        raise _busy() from None


def choice_from_telegram(db: DbSession, pressed: str, telegram_id: int) -> dict[str, Any] | None:
    """One of the bot's two buttons (`CHOICES`) from `telegram_id`. Before the
    code was typed on the page it is only noted, and nothing is made or
    connected (D-130). Returns the bot's answer, or None past the hourly
    limit."""
    if _limited(telegram_id):
        return None
    now = _now()
    choice = CHOICES[pressed]
    before_code = db.scalar(
        select(TelegramSignIn)
        .where(
            TelegramSignIn.telegram_id == telegram_id,
            TelegramSignIn.status == TelegramSignInStatus.CODE_SHOWN,
            TelegramSignIn.expires_at > now,
        )
        .order_by(TelegramSignIn.opened_at.desc())
        .limit(1)
        .with_for_update()
    )
    if before_code is not None:
        before_code.choice = choice.value
        db.flush()
        return _show_code(db, before_code)
    row = _waiting_choice(db, TelegramSignIn.telegram_id == telegram_id, now)
    if row is None:
        return _reply(telegram_id, "nothing_waiting", _REMOVE_KEYBOARD)
    if choice is TelegramSignInChoice.EMAIL:
        # Signing in with email happens on the page, never in Telegram; the
        # sign-in keeps waiting there.
        return _reply(telegram_id, "use_email", _REMOVE_KEYBOARD)
    try:
        failure = _create_chosen(db, row, now)
    except _Changed:
        return _reply(telegram_id, "press_again")
    if failure is not None:
        return _reply(telegram_id, "refused", _REMOVE_KEYBOARD)
    return _reply(telegram_id, "created", _REMOVE_KEYBOARD)


# What connecting Telegram refuses, in the terms of a Telegram sign-in.
_LINK_REFUSALS = {
    TelegramLinkFailure.ALREADY_CONNECTED: (TelegramSignInFailure.ACCOUNT_HAS_OTHER_TELEGRAM),
    TelegramLinkFailure.TELEGRAM_IN_USE: TelegramSignInFailure.TELEGRAM_IN_USE,
    TelegramLinkFailure.RECENTLY_RECOVERED: TelegramSignInFailure.RECENTLY_RECOVERED,
    TelegramLinkFailure.ACCOUNT_INACTIVE: TelegramSignInFailure.ACCOUNT_INACTIVE,
}


def _connect(
    db: DbSession, row: TelegramSignIn, user: User, now: datetime
) -> TelegramSignInFailure | None:
    telegram_id, phone = row.telegram_id, row.phone
    assert telegram_id is not None
    assert phone is not None
    first = _ids(db, telegram_id, phone)
    # Locks in the order used everywhere for Telegram (D-093).
    locked = {
        i: telegram_link._lock_user(db, i) for i in sorted({user.id, *(i for i in first if i)})
    }
    telegram_link._lock_telegram_account(db, telegram_id)
    _lock_phone(db, phone)
    if _ids(db, telegram_id, phone) != first:
        raise _Changed
    by_telegram_id, by_phone_id = first
    user = locked[user.id]
    if by_telegram_id is not None and by_telegram_id != user.id:
        # Another account took this Telegram account while the person chose.
        return TelegramSignInFailure.TELEGRAM_IN_USE
    if by_phone_id is not None and by_phone_id != user.id:
        # The number is another account's: one number, one account. A
        # recycled number never reaches another person's account (D-101).
        return TelegramSignInFailure.PHONE_IN_USE
    actor = Actor(type="user", user_id=user.id)
    before = user.phone
    try:
        with db.begin_nested():
            refused = telegram_link._attach(
                db, user, telegram_id, now, actor, "telegram_sign_in_email"
            )
            if refused is not None:
                return _LINK_REFUSALS.get(refused, TelegramSignInFailure.ACCOUNT_INACTIVE)
            if before != phone:
                # Telegram confirmed the number and nobody else has it: the
                # account's number follows, as when the account signs in with
                # its own Telegram account (P-101-6).
                user.phone = phone
                db.flush()
    except IntegrityError:
        db.refresh(user)
        return TelegramSignInFailure.PHONE_IN_USE
    if before is None:
        audit.record_by(
            db, actor, "account.phone_added", "user", user.id,
            after={"phone": mask_phone(phone), "confirmed_by": "telegram"},
        )  # fmt: skip
    elif before != phone:
        audit.record_by(
            db, actor, "account.phone_changed", "user", user.id,
            before={"phone": mask_phone(before)},
            after={"phone": mask_phone(phone), "confirmed_by": "telegram"},
        )  # fmt: skip
        notifications.notify(db, user.id, "auth.phone_changed")
    return None


@dataclass(frozen=True, slots=True)
class Connected:
    """The email way's outcome: the person is signed in either way."""

    connected: bool
    reason: str | None = None


def connect_chosen(db: DbSession, row: TelegramSignIn, user: User) -> Connected:
    """ "Sign in with email and connect Telegram": `user` has just signed in
    with their email address and password (`passwords.sign_in`, every limit
    included) in the browser that started this sign-in. The Telegram account
    is connected to that account under the rules of connecting Telegram, or
    refused with a reason; no account is made either way."""
    now = _now()
    try:
        failure = _connect(db, row, user, now)
    except _Changed:
        raise _busy() from None
    if failure is not None:
        _refuse(db, row, failure, now)
        return Connected(connected=False, reason=failure.value)
    row.status = TelegramSignInStatus.CONSUMED
    row.user_id = user.id
    row.confirmed_at = now
    row.finished_at = now
    row.phone = None
    db.flush()
    logger.info("telegram sign-in connected to an email account", extra={"outcome": "connected"})
    return Connected(connected=True)
