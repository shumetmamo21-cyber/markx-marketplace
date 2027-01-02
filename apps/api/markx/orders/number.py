"""A phone number that somebody confirms in Telegram for an order, with one press (D-208).

Phone companies let many phones share one network address. So the limit of a whole address stands
high, and whoever meets it is not sent away: confirming the own number is enough, and the order then
counts for that number and no longer for the address.

1. **The page asks** (`start`) for the number that stands in the order. MarkX makes a link to its bot
   that only this browser can use the answer of.
2. **The person opens it in Telegram** and presses Telegram's own button "share my phone number". Only
   the sender's own number counts, and only when it is the one of the order.
3. **The page sees it** (`standing`), and the order is sent again.

On a page inside Telegram the first two are one press (`confirmed_inside`).

It is no sign-in: no account is made, found or changed by it, and nothing is said about whether the
number has one (C-07, D-108). Somebody who types another person's number and sends them the link gains
nothing but an order with that number, and the bot says with its question to go on only when one is
ordering. So no code comes back to the page, as it does for signing in (D-130).
"""

from __future__ import annotations

import base64
import re
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import and_, delete, select, update
from sqlalchemy.orm import Session

from markx.accounts import service as accounts
from markx.accounts import telegram_codes, telegram_link, telegram_sign_in
from markx.accounts.models import TelegramSignIn, TelegramSignInStatus
from markx.core import ratelimit
from markx.core import settings_store as settings
from markx.core.brand import named
from markx.core.db import get_side_engine
from markx.core.errors import AppError, RateLimited
from markx.core.ids import uuid7
from markx.core.phone import InvalidPhoneNumber, mask_phone, normalize_phone
from markx.core.security import keyed_hash
from markx.orders.models import NumberProof, NumberState

PAYLOAD = re.compile(r"cn-([A-Za-z0-9_-]{43})")
# How long a link waits for its number.
LINK_LIVES = timedelta(minutes=30)
# PROVISIONAL (P-208-6): so long a number that was confirmed in a browser is not asked for again there.
HOLDS = timedelta(days=30)
STARTS_PER_BROWSER_PER_HOUR = 20
# A page that is loaded again, or a second one, gets the link that it has: to look at pages uses nothing up,
# and a link that is open in Telegram stays good (D-215).
SAME_LINK = timedelta(minutes=15)
# PROVISIONAL (P-215-7): of a number that was confirmed before it was typed the page learns the end. So many
# others may be typed there before the right one; then it is confirmed no longer. Whoever sent the link to
# somebody else would find out that person's number by trying.
MOST_WRONG = 5


def _now() -> datetime:
    return datetime.now(UTC)


def browser_ref(token: str | None) -> bytes | None:
    """The browser behind the cookie `browser` (D-119), as an order and a proof know it."""
    return keyed_hash("order-browser", token) if token else None


def number_ref(phone: str) -> bytes:
    return keyed_hash("order-number", phone)


def _token_hash(token: str) -> bytes:
    return keyed_hash("number-proof", token)


def available() -> bool:
    return telegram_link.linking_available()


# -- the page -----------------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Started:
    link: str
    expires_at: datetime


def _link(token: str) -> str:
    return f"https://t.me/{telegram_link.bot_username()}?start=cn-{token}"


def _its_token(proof_id: uuid.UUID, browser_token: str) -> str:
    """The secret word of a link, which only this browser can be given once more."""
    word = keyed_hash("number-proof-link", f"{proof_id}:{browser_token}")
    return base64.urlsafe_b64encode(word).rstrip(b"=").decode()


def start(
    db: Session, *, browser_token: str, raw_phone: str | None, ip: str | None, again: bool = False
) -> Started:
    """A link to the bot for the number of this order, or for the own number before one is typed (D-215).
    The one that this browser has, while it is young; else a new one, and the earlier ends. `again`: that
    one did not work."""
    if not available():
        raise AppError(
            "number_proof_unavailable", "Numbers cannot be confirmed just now.", status_code=503
        )
    phone = accounts.parse_phone(raw_phone) if raw_phone is not None else None
    here = browser_ref(browser_token)
    assert here is not None
    now = _now()
    waits = db.scalar(
        select(NumberProof)
        .where(
            NumberProof.browser_hash == here,
            NumberProof.phone.is_(None) if phone is None else NumberProof.phone == phone,
            NumberProof.state.in_((NumberState.ASKED.value, NumberState.OPENED.value)),
            NumberProof.created_at > now - SAME_LINK,
            NumberProof.expires_at > now,
        )
        .order_by(NumberProof.created_at.desc())
        .limit(1)
    )
    if waits is not None and not again:
        token = _its_token(waits.id, browser_token)
        if waits.token_hash == _token_hash(token):
            return Started(_link(token), waits.expires_at)
    hour = timedelta(hours=1)
    ratelimit.hit(f"number-proof:browser:{here.hex()[:32]}", STARTS_PER_BROWSER_PER_HOUR, hour)
    ratelimit.hit(
        f"number-proof:ip:{ip or 'unknown'}",
        settings.get_int(db, "guest_checkout.attempts_per_ip_per_hour"),
        hour,
    )
    db.execute(
        delete(NumberProof).where(
            NumberProof.browser_hash == here, NumberProof.state != NumberState.CONFIRMED.value
        )
    )
    proof_id = uuid7()
    token = _its_token(proof_id, browser_token)
    db.add(
        NumberProof(
            id=proof_id, browser_hash=here, token_hash=_token_hash(token), phone=phone,
            state=NumberState.ASKED.value, created_at=now, expires_at=now + LINK_LIVES,
            typed_at=now if phone is not None else None,
        )
    )  # fmt: skip
    db.flush()
    return Started(_link(token), now + LINK_LIVES)


def _holds(here: bytes, now: datetime) -> Any:
    """On `NumberProof`: confirmed in this browser, lately enough, and nobody has guessed at it too often."""
    return and_(
        NumberProof.browser_hash == here,
        NumberProof.state == NumberState.CONFIRMED.value,
        NumberProof.expires_at > now,
        NumberProof.wrong_numbers < MOST_WRONG,
    )


def is_confirmed(db: Session, here: bytes | None, phone: str, now: datetime) -> bool:
    """Whether this browser confirmed this number, and lately enough. Every answer to a number that was typed
    goes through here, so here they are counted."""
    if here is None:
        return False
    proof = db.execute(
        select(NumberProof.id, NumberProof.typed_at)
        .where(_holds(here, now), NumberProof.phone == phone)
        .limit(1)
    ).one_or_none()
    if proof is not None:
        if proof.typed_at is None:
            _write_down(NumberProof.id == proof.id, typed_at=now)
        return True
    if db.scalar(select(NumberProof.id).where(_holds(here, now), NumberProof.typed_at.is_(None)).limit(1)):  # fmt: skip
        this = keyed_hash("number-guess", phone)
        _write_down(
            _holds(here, now), NumberProof.typed_at.is_(None),
            NumberProof.wrong_last.is_distinct_from(this),
            wrong_numbers=NumberProof.wrong_numbers + 1, wrong_last=this,
        )  # fmt: skip
    return False


def _write_down(*which: Any, **values: Any) -> None:
    """At once, and beside the request: one that is refused must not forget it."""
    with get_side_engine().begin() as connection:
        connection.execute(update(NumberProof).where(*which).values(**values))


def confirmed_here(db: Session, here: bytes | None, now: datetime) -> str | None:
    """The number that was confirmed last in this browser, and lately enough (D-215)."""
    if here is None:
        return None
    return db.scalar(
        select(NumberProof.phone)
        .where(_holds(here, now))
        .order_by(NumberProof.confirmed_at.desc())
        .limit(1)
    )


def ending(phone: str) -> str:
    """All that a page is told of a number that was not typed there: whoever sent somebody else the link
    would learn it otherwise."""
    return phone[-4:]


def standing(db: Session, *, browser_token: str | None, raw_phone: str | None) -> str:
    """For the page that waits: `none`, `waiting`, `confirmed`, or `another_number`. Without a number: of
    any that Telegram gives (D-215)."""
    here, now = browser_ref(browser_token), _now()
    if raw_phone is None:
        waits = db.scalar(
            select(NumberProof.state)
            .where(
                NumberProof.browser_hash == here,
                NumberProof.phone.is_(None),
                NumberProof.expires_at > now,
            )
            .limit(1)
        )
        if waits == NumberState.ANOTHER:
            return "another_number"
        # One that waits is newer than one that was confirmed before.
        if waits is not None:
            return "waiting"
        return "confirmed" if confirmed_here(db, here, now) is not None else "none"
    try:
        phone = accounts.parse_phone(raw_phone)
    except AppError:
        return "none"
    if is_confirmed(db, here, phone, now):
        return "confirmed"
    state = db.scalar(
        select(NumberProof.state)
        .where(
            NumberProof.browser_hash == here,
            NumberProof.phone == phone,
            # One that was guessed at too often is not "waiting" either: that would say which it is.
            NumberProof.state != NumberState.CONFIRMED.value,
            NumberProof.expires_at > now,
        )
        .order_by(NumberProof.created_at.desc())
        .limit(1)
    )
    if state is None:
        return "none"
    return "another_number" if state == NumberState.ANOTHER else "waiting"


def confirmed_inside(db: Session, browser_token: str, phone: str) -> None:
    """Telegram gave the number to a page that is open inside it (D-202): the number of whoever has
    this Telegram in hand."""
    here, now = browser_ref(browser_token), _now()
    assert here is not None
    db.execute(
        delete(NumberProof).where(NumberProof.browser_hash == here, NumberProof.phone == phone)
    )
    db.add(
        NumberProof(
            id=uuid7(), browser_hash=here, phone=phone, state=NumberState.CONFIRMED.value,
            created_at=now, confirmed_at=now, expires_at=now + HOLDS, typed_at=now,
        )
    )  # fmt: skip
    db.flush()


# -- the bot ------------------------------------------------------------------------------------

REPLIES: dict[str, str] = named(
    {
        "share": telegram_codes.both(
            am="በ[[brand:am]] ላይ የሚያዝዙበትን ስልክ ቁጥር ለማረጋገጥ ከታች ያለውን «📱 ስልክ ቁጥሬን አጋራ» ቁልፍ ይጫኑ። ይህን የሚያደርጉት እርስዎ ራስዎ "
            "አሁን እያዘዙ ከሆነ ብቻ ነው፤ ሌላ ሰው ሊንኩን ከላከልዎ አይቀጥሉ።",
            en="To confirm the phone number of your order on [[brand]], press “📱 Share my phone number” "
            "below. Only continue if you are ordering yourself just now; if someone sent you this "
            "link, stop.",
        ),
        "confirmed": telegram_codes.both(
            am="✅ ስልክ ቁጥርዎ ተረጋግጧል። አሁን ወደ [[brand:am]] ገጹ ይመለሱና ትዕዛዝዎን ያስገቡ። ቅርጫትዎ እንዳለ ነው።",
            en="✅ Your number is confirmed. Go back to the [[brand]] page now and place your order. "
            "Your cart is still there.",
        ),
        # Before anything was typed (D-215).
        "confirmed_before": telegram_codes.both(
            am="✅ ስልክ ቁጥርዎ ({here}) ተረጋግጧል። አሁን ወደ [[brand:am]] ገጹ ይመለሱና ይቀጥሉ፤ በትዕዛዝዎ ላይ ይህንኑ ቁጥር ይጻፉ። ቅርጫትዎ "
            "እንዳለ ነው።",
            en="✅ Your number ({here}) is confirmed. Go back to the [[brand]] page now and go on; write "
            "this same number in your order. Your cart is still there.",
        ),
        "not_ethiopian": telegram_codes.both(
            am="የዚህ የቴሌግራም መለያ ቁጥር ({here}) የኢትዮጵያ ሞባይል ቁጥር ስላልሆነ በ[[brand:am]] ላይ ለማዘዝ ሊያገለግል አይችልም።",
            en="The number of this Telegram account ({here}) is no Ethiopian mobile number, so it cannot "
            "be used for an order on [[brand]].",
        ),
        "another": telegram_codes.both(
            am="በትዕዛዙ ላይ የተጻፈው ቁጥር ({typed}) የዚህ የቴሌግራም መለያ ቁጥር ({here}) አይደለም። በ[[brand:am]] ገጹ ላይ የዚህን ቴሌግራም ቁጥር ይጻፉና "
            "እንደገና ይሞክሩ።",
            en="The number in the order ({typed}) is not the one of this Telegram account ({here}). Type "
            "the number of this Telegram on the [[brand]] page, and try again.",
        ),
        "invalid": telegram_codes.both(
            am="ይህ ሊንክ አይሠራም ወይም ጊዜው አልፏል። በ[[brand:am]] ገጹ ላይ ቁልፉን እንደገና ይጫኑ።",
            en="This link does not work, or its time is over. Press the button on the [[brand]] page "
            "again.",
        ),
    }
)  # fmt: skip


def _reply(chat_id: int, key: str, markup: dict[str, Any], **values: str) -> dict[str, Any]:
    words = REPLIES[key]
    for name, value in values.items():
        words = words.replace(f"{{{name}}}", value)
    return telegram_link.WebhookReply.message(chat_id, words, reply_markup=markup)


def open_from_telegram(db: Session, token: str, telegram_id: int) -> dict[str, Any] | None:
    """`/start cn-<token>`. None: this Telegram account asked too often."""
    try:
        ratelimit.hit(
            f"number-proof:tg:{telegram_sign_in._telegram_ref(telegram_id)}",
            telegram_link.ATTEMPTS_PER_TELEGRAM_ACCOUNT_PER_HOUR,
            timedelta(hours=1),
        )
    except RateLimited:
        return None
    now = _now()
    proof = db.scalar(
        select(NumberProof)
        .where(NumberProof.token_hash == _token_hash(token), NumberProof.expires_at > now)
        .with_for_update()
    )
    if (
        proof is None
        or proof.state not in (NumberState.ASKED, NumberState.OPENED)
        or proof.telegram_id not in (None, telegram_id)
    ):
        if proof is not None and proof.state == NumberState.OPENED:
            # Two accounts on one phone: the page sees that this link has ended, and makes another one.
            proof.expires_at = now
            db.flush()
        return _reply(telegram_id, "invalid", telegram_sign_in._REMOVE_KEYBOARD)
    proof.state, proof.telegram_id, proof.opened_at = NumberState.OPENED.value, telegram_id, now
    db.flush()
    return _reply(telegram_id, "share", telegram_sign_in._ASK_FOR_PHONE)


def _waits_here(db: Session, telegram_id: int, now: datetime) -> NumberProof | None:
    """What this Telegram account opened last, unless it began to sign in after that."""
    proof = db.scalar(
        select(NumberProof)
        .where(
            NumberProof.telegram_id == telegram_id,
            NumberProof.state == NumberState.OPENED.value,
            NumberProof.expires_at > now,
        )
        .order_by(NumberProof.opened_at.desc())
        .limit(1)
        .with_for_update()
    )
    if proof is None:
        return None
    later = db.scalar(
        select(TelegramSignIn.id)
        .where(
            TelegramSignIn.telegram_id == telegram_id,
            TelegramSignIn.status == TelegramSignInStatus.OPENED,
            TelegramSignIn.expires_at > now,
            TelegramSignIn.opened_at > proof.opened_at,
        )
        .limit(1)
    )
    return proof if later is None else None


def contact_from_telegram(
    db: Session, message: dict[str, Any], telegram_id: int
) -> dict[str, Any] | None:
    """A number that somebody shared with the bot, where an order waits for it; None where none does."""
    now = _now()
    proof = _waits_here(db, telegram_id, now)
    if proof is None:
        return None
    contact = message.get("contact")
    owner = contact.get("user_id") if isinstance(contact, dict) else None
    raw = contact.get("phone_number") if isinstance(contact, dict) else None
    forwarded = any(key in message for key in ("forward_origin", "forward_from", "forward_date"))
    # Telegram fills `user_id` with the account that the number belongs to (D-101).
    own = owner == telegram_id and not isinstance(owner, bool) and not forwarded
    if not own or not isinstance(raw, str):
        return telegram_sign_in._reply(
            telegram_id, "own_number_only", telegram_sign_in._ASK_FOR_PHONE
        )
    shown = raw if raw.startswith("+") else f"+{raw}"
    try:
        phone = normalize_phone(shown)
    except InvalidPhoneNumber:
        phone = ""
    proof.telegram_id = None
    gone = telegram_sign_in._REMOVE_KEYBOARD
    if proof.phone is None and phone:
        # The page asked before anything was typed: Telegram says which number it is (D-215). Of a number
        # that this browser had confirmed before, the new proof takes the place.
        db.execute(
            delete(NumberProof).where(
                NumberProof.browser_hash == proof.browser_hash, NumberProof.phone == phone
            )
        )
        proof.phone, proof.state, proof.token_hash = phone, NumberState.CONFIRMED.value, None
        proof.confirmed_at, proof.expires_at = now, now + HOLDS
        db.flush()
        return _reply(telegram_id, "confirmed_before", gone, here=mask_phone(shown))
    if proof.phone is None:
        proof.state = NumberState.ANOTHER.value
        db.flush()
        return _reply(telegram_id, "not_ethiopian", gone, here=mask_phone(shown))
    if phone != proof.phone:
        proof.state = NumberState.ANOTHER.value
        db.flush()
        return _reply(
            telegram_id, "another", gone, typed=mask_phone(proof.phone), here=mask_phone(shown)
        )
    proof.state, proof.token_hash = NumberState.CONFIRMED.value, None
    proof.confirmed_at, proof.expires_at = now, now + HOLDS
    db.flush()
    return _reply(telegram_id, "confirmed", gone)


# -- what goes ------------------------------------------------------------------------------------


def forget(db: Session, now: datetime) -> int:
    """For `retention.prune`: whose time is over."""
    gone = db.execute(delete(NumberProof).where(NumberProof.expires_at < now))
    return int(getattr(gone, "rowcount", 0) or 0)
