"""Staff change their own password and authenticator (D-151), and come back when they have
lost one of them, or both (D-158).

**From their own page**, in a staff session (`change_password`, `begin`, `finish`). Each
change needs the staff password and a code from the authenticator: the same check, with the
same limit on wrong tries, as the staff step of signing in (`service.staff_step_up`). A new
authenticator counts only once a code from it was typed; until then the old one works.

**By a link that works once**, for somebody who lost something (`make_link`): made by
another super administrator, or, for the only one there is, on the server
(`python -m markx.teams.staff_authenticator`). Whoever makes it says what was lost. The link
alone opens nothing. The person signs in as staff do, with their own Telegram account; then

* who lost the **authenticator** gives their staff password and sets up a new one;
* who forgot the **password** gives a code from the authenticator, and a new password;
* who lost **both** sets up both at once: neither counts before the other. For that whoever
  makes the link has to say that they have spoken with the person.

Afterwards they sign in as ever. The link ends when it was used, when its time is over, when a
newer one is made, and when whoever made it is no super administrator any more.

The new secret is given out once, in the answer that makes it, and stands encrypted in
`staff_key_setups` until it is used or replaced. After each change every other sign-in of
the person ends, and they are told in MarkX, in Telegram and, where the address is confirmed,
by email. The audit log says that it happened and never holds a secret.
"""

from __future__ import annotations

import secrets
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Literal

import pyotp
from sqlalchemy import and_, or_, select, update
from sqlalchemy.orm import Session as DbSession

from markx.accounts import passwords, service
from markx.accounts.models import (
    Session,
    StaffKeySetup,
    StaffMember,
    StaffRole,
    User,
    UserStatus,
)
from markx.audit.service import Actor, record_by
from markx.core import ratelimit
from markx.core import settings_store as settings
from markx.core.config import get_config
from markx.core.errors import Conflict, PermissionDenied, ValidationFailed
from markx.core.ids import uuid7
from markx.core.security import (
    MIN_STAFF_PASSWORD_LENGTH,
    decrypt_text,
    encrypt_text,
    hash_password,
    keyed_hash,
    refused_all_the_same,
    verify_password,
)
from markx.notifications import security

PAGE = "admin/new-authenticator"
Lost = Literal["authenticator", "password", "both"]
LOST: tuple[Lost, ...] = ("authenticator", "password", "both")
# PROVISIONAL (P-151-1): how long the new key waits for its first code.
SETUP_WORKS = timedelta(minutes=15)
# PROVISIONAL (P-151-2): how long a link for somebody who lost the authenticator works.
LINK_WORKS = timedelta(hours=24)
LANGUAGES = ("am", "en")


def _now() -> datetime:
    return datetime.now(UTC)


def link_ended() -> Conflict:
    """One answer for every link that opens nothing for this person, whatever the reason."""
    return Conflict(
        "authenticator_link_ended", "This link does not work any more, or it is not for you."
    )


def _setup_ended() -> Conflict:
    return Conflict("authenticator_setup_ended", "That took too long. Begin again.")


# -- what both ways share ------------------------------------------------------------------


def locked(db: DbSession, user: User) -> StaffMember:
    """This person's staff account; whoever changes its keys waits here for the other, and
    then reads what that one left: the request had read the row before."""
    staff = db.scalar(
        select(StaffMember)
        .where(StaffMember.user_id == user.id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if staff is None or not staff.is_active:
        raise PermissionDenied("permission_denied", "Your role does not allow this.")
    return staff


def count_try(ip: str | None) -> None:
    """Every try counts, whatever comes of it, on the same counter as the staff sign-in; and
    before any row is locked, because the count has a connection of its own."""
    ratelimit.hit(f"staff-login:ip:{ip or 'unknown'}", 30, timedelta(minutes=15))


def _prove(
    db: DbSession, staff: StaffMember, user: User, *, password: str, totp_code: str, ip: str | None
) -> None:
    """The staff password and a fresh code from the authenticator that counts now. The caller
    has counted the try."""
    now = _now()
    service.refuse_locked_staff(staff, now)
    step = service._check_staff_credentials(
        staff, user, password=password, totp_code=totp_code, now=now
    )
    if step is None:
        raise service.staff_step_failed(db, staff, user, ip, now)
    staff.failed_logins, staff.locked_until, staff.totp_last_step = 0, None, step


def prove_password(db: DbSession, user: User, password: str, ip: str | None) -> None:
    """The staff password once more. A wrong one counts like a wrong sign-in to the staff area, and
    is remembered although the request fails."""
    count_try(ip)
    staff = locked(db, user)
    now = _now()
    service.refuse_locked_staff(staff, now)
    if not verify_password(staff.password_hash, password):
        service.staff_step_failed(db, staff, user, ip, now)
        raise PermissionDenied("staff_password_wrong", "That is not your staff password.")


def prove(db: DbSession, user: User, session: Session, password: str, ip: str | None) -> None:
    """Before an important step (D-190), for the whole staff sign-in: the next ones ask for nothing
    for a while (`passwords.proved_recently`)."""
    if passwords.signed_in_recently(session.created_at, _now()):
        return
    prove_password(db, user, password, ip)
    # The wrong tries stay counted: they limit the codes of the authenticator as well, and only a
    # whole sign-in, with a code, sets them back.
    session.proved_at = _now()
    db.flush()


def _open_setup(db: DbSession, staff: StaffMember, kind: str) -> StaffKeySetup | None:
    return db.scalar(
        select(StaffKeySetup).where(
            StaffKeySetup.staff_id == staff.id,
            StaffKeySetup.kind == kind,
            StaffKeySetup.ended.is_(None),
        )
    )


def _end(
    row: StaffKeySetup, how: Literal["used", "replaced", "expired", "withdrawn"], now: datetime
) -> None:
    row.ended, row.ended_at, row.totp_secret_encrypted = how, now, None


def _replace_open(db: DbSession, staff: StaffMember, now: datetime) -> None:
    """One at a time for each member of staff: the one before ends."""
    for row in db.scalars(
        select(StaffKeySetup).where(
            StaffKeySetup.staff_id == staff.id, StaffKeySetup.ended.is_(None)
        )
    ):
        _end(row, "replaced", now)
    db.flush()


def withdraw(db: DbSession, staff: StaffMember) -> None:
    """Somebody is switched off or gets another role (`admin.service`, which holds the staff
    table's lock): what was on its way for them ends, and so does every link they made. It
    does not come back with the role."""
    now = _now()
    for row in db.scalars(
        select(StaffKeySetup)
        .where(
            or_(
                StaffKeySetup.staff_id == staff.id,
                and_(StaffKeySetup.made_by_user_id == staff.user_id, StaffKeySetup.kind == "link"),
            ),
            StaffKeySetup.ended.is_(None),
        )
        .with_for_update()
        .execution_options(populate_existing=True)
    ):
        _end(row, "withdrawn", now)
    db.flush()


def note_expired(db: DbSession, now: datetime) -> int:
    """The daily job (`ops/retention.py`): a key that nobody finished in time is taken off."""
    rows = db.scalars(
        select(StaffKeySetup)
        .where(StaffKeySetup.ended.is_(None), StaffKeySetup.expires_at <= now)
        .with_for_update(skip_locked=True)
    ).all()
    for row in rows:
        _end(row, "expired", now)
    return len(rows)


@dataclass(frozen=True, slots=True)
class NewKey:
    """Shown to the person once, in the answer that made it, and never again."""

    secret: str
    provisioning_uri: str
    expires_at: datetime


def _new_key(row: StaffKeySetup, user: User, now: datetime) -> NewKey:
    secret = pyotp.random_base32()
    row.totp_secret_encrypted = encrypt_text(secret)
    # The day tells the new entry in the app from the old one, which then can go.
    label = f"{user.phone or user.email or 'staff'} {now.date().isoformat()}"
    uri = pyotp.TOTP(secret).provisioning_uri(name=label, issuer_name=get_config().totp_issuer)
    return NewKey(secret, uri, row.expires_at)


def _count_new_code(db: DbSession, user: User, way: Literal["own", "link"]) -> None:
    """As many tries as at the staff sign-in, counted apart: whoever mistypes the new code
    does not close the sign-in with the old one, nor one way the other."""
    ratelimit.hit(
        f"staff-new-authenticator:{way}:{user.id}",
        settings.get_int(db, "auth.staff_failures_before_lock"),
        service._staff_lock_window(db),
    )


def _take(
    db: DbSession, actor: Actor, staff: StaffMember, user: User, session: Session,
    row: StaffKeySetup, totp_code: str,
) -> None:  # fmt: skip
    """The first code from the new authenticator: from now on it is the one that counts."""
    now = _now()
    assert row.totp_secret_encrypted is not None
    step = service._matching_totp_step(
        decrypt_text(row.totp_secret_encrypted), totp_code.strip(), now
    )
    if step is None:
        raise ValidationFailed(
            "staff_code_invalid",
            "That code is not right. Check the authenticator app, or set it up again.",
        )
    staff.totp_secret_encrypted = row.totp_secret_encrypted
    staff.totp_last_step = step  # not taken a second time
    staff.failed_logins, staff.locked_until = 0, None
    _end(row, "used", now)
    db.flush()
    _changed(db, actor, staff, user, session, "authenticator", {"by": row.kind})


def _taken_before(
    db: DbSession, staff: StaffMember, row: StaffKeySetup | None, totp_code: str
) -> bool:
    """The same code sent once more, because the answer to it was lost on the way."""
    if row is None or row.ended != "used" or staff.totp_secret_encrypted is None:
        return False
    if row.ended_at is None or row.ended_at < _now() - SETUP_WORKS:
        return False
    step = service._matching_totp_step(
        decrypt_text(staff.totp_secret_encrypted), totp_code.strip(), row.ended_at
    )
    return step is not None and step == staff.totp_last_step


def _changed_before(staff: StaffMember, new_password: str, totp_code: str) -> bool:
    """The same for a new password: the very code that was used last, and the password that
    counts already. Anything else is a try, and is counted."""
    if staff.totp_secret_encrypted is None or staff.totp_last_step is None:
        return False
    step = service._matching_totp_step(
        decrypt_text(staff.totp_secret_encrypted), totp_code.strip(), _now()
    )
    return _password_counts(staff, new_password, if_also=step == staff.totp_last_step)


def _password_counts(staff: StaffMember, password: str, *, if_also: bool) -> bool:
    """Whether this is the password that counts, and the rest is right as well (`if_also`). The time
    of a no never says which of the two was wrong."""
    right = verify_password(staff.password_hash, password)
    if right and not if_also:
        refused_all_the_same(staff.password_hash, password)
    return right and if_also


def _changed(
    db: DbSession, actor: Actor, staff: StaffMember, user: User, session: Session,
    what: Literal["password", "authenticator"], after: dict[str, str] | None = None,
) -> None:  # fmt: skip
    """Every other sign-in ends, the person is told, and the audit log says that it was."""
    # The account's row before its sessions, as everywhere (D-122).
    db.execute(select(User.id).where(User.id == user.id).with_for_update(key_share=True))
    db.execute(
        update(Session)
        .where(Session.user_id == user.id, Session.id != session.id, Session.revoked_at.is_(None))
        .values(revoked_at=_now())
    )
    record_by(db, actor, f"staff.{what}_changed", "staff_member", staff.id, after=after)
    security.tell(db, user, {
        "password": security.STAFF_PASSWORD_CHANGED,
        "authenticator": security.STAFF_AUTHENTICATOR_CHANGED,
    }[what])  # fmt: skip


# -- from their own page -------------------------------------------------------------------


def change_password(
    db: DbSession, actor: Actor, user: User, session: Session, *, password: str, totp_code: str,
    new_password: str,
) -> None:  # fmt: skip
    # What is wrong with the new one is said before a code is used up.
    new_hash = _hashed(new_password)
    if new_password == password:
        raise ValidationFailed(
            "staff_password_same", "Choose another password than the one you have."
        )
    count_try(actor.ip)
    staff = locked(db, user)
    # Nothing is answered while the account is locked, the lost answer neither.
    service.refuse_locked_staff(staff, _now())
    if _changed_before(staff, new_password, totp_code):
        return
    _prove(db, staff, user, password=password, totp_code=totp_code, ip=actor.ip)
    staff.password_hash = new_hash
    # What was begun with the old password ends with it: a key on its way, and a link.
    _replace_open(db, staff, _now())
    _changed(db, actor, staff, user, session, "password")


def begin(
    db: DbSession, actor: Actor, user: User, *, password: str, totp_code: str
) -> NewKey:  # fmt: skip
    """A new authenticator, to be proven with a code from it. The old one works meanwhile.
    Asking again makes another and ends this one."""
    count_try(actor.ip)
    staff = locked(db, user)
    _prove(db, staff, user, password=password, totp_code=totp_code, ip=actor.ip)
    now = _now()
    _replace_open(db, staff, now)
    row = StaffKeySetup(
        id=uuid7(), staff_id=staff.id, kind="own", made_by_user_id=user.id, created_at=now,
        expires_at=now + SETUP_WORKS,
    )  # fmt: skip
    db.add(row)
    key = _new_key(row, user, now)
    db.flush()
    record_by(db, actor, "staff.authenticator_begun", "staff_member", staff.id)
    return key


def finish(db: DbSession, actor: Actor, user: User, session: Session, *, totp_code: str) -> None:
    _count_new_code(db, user, "own")
    staff = locked(db, user)
    row = _open_setup(db, staff, "own")
    if row is None or row.expires_at <= _now():
        if row is None and _taken_before(db, staff, _latest(db, staff, "own"), totp_code):
            return
        raise _setup_ended()
    _take(db, actor, staff, user, session, row, totp_code)


def _latest(db: DbSession, staff: StaffMember, kind: str) -> StaffKeySetup | None:
    return db.scalar(
        select(StaffKeySetup)
        .where(StaffKeySetup.staff_id == staff.id, StaffKeySetup.kind == kind)
        .order_by(StaffKeySetup.created_at.desc(), StaffKeySetup.id.desc())
        .limit(1)
    )


# -- by a link, for somebody who lost something ---------------------------------------------


@dataclass(frozen=True, slots=True)
class Link:
    url: str
    expires_at: datetime


def _hash(token: str) -> bytes:
    return keyed_hash("staff-authenticator-link", token)


def make_link(
    db: DbSession, actor: Actor, staff: StaffMember, *, language: str,
    lost: Lost = "authenticator", spoken: bool = False,
    given: Literal["screen", "telegram"] = "screen",
) -> Link:  # fmt: skip
    """The caller has checked who may make it and for whom (`admin.service`, or the command on
    the server) and holds the staff row's lock. A newer link ends the one before."""
    if not staff.is_active:
        raise Conflict("staff_switched_off", "This staff account is switched off.")
    if lost == "both" and not spoken:
        # PROVISIONAL (P-158-1): neither the password nor a code will show who it is.
        raise ValidationFailed(
            "staff_speak_first", "Speak with this person first, on the number you know."
        )
    now = _now()
    _replace_open(db, staff, now)
    token = secrets.token_hex(32)
    row = StaffKeySetup(
        id=uuid7(), staff_id=staff.id, kind="link", made_by_user_id=actor.user_id,
        token_hash=_hash(token), created_at=now, expires_at=now + LINK_WORKS, lost=lost,
    )  # fmt: skip
    db.add(row)
    db.flush()
    record_by(
        db, actor, "staff.authenticator_link_made", "staff_member", staff.id,
        after={"expires_at": row.expires_at.isoformat(),
               "made": "in the staff area" if actor.user_id else "on the server",
               "lost": lost, "given": given, **({"spoken": True} if lost == "both" else {})},
    )  # fmt: skip
    security.tell(db, db.get_one(User, staff.user_id), security.STAFF_AUTHENTICATOR_LINK)
    language = language if language in LANGUAGES else "am"
    return Link(f"{get_config().public_origin}/{language}/{PAGE}#{token}", row.expires_at)


def _still_stands(db: DbSession, row: StaffKeySetup, now: datetime) -> bool:
    if row.ended is not None or row.expires_at <= now:
        return False
    if row.made_by_user_id is None:
        return True
    maker = db.scalar(
        select(StaffMember.id)
        .join(User, User.id == StaffMember.user_id)
        .where(
            StaffMember.user_id == row.made_by_user_id,
            StaffMember.role == StaffRole.SUPER_ADMIN.value,
            StaffMember.is_active,
            User.status == UserStatus.ACTIVE.value,
        )
    )
    return maker is not None


def _of_the_link(
    db: DbSession, user: User, session: Session, token: str
) -> tuple[StaffMember, StaffKeySetup]:
    """The link and the staff account it is for, both locked, when this person is the one."""
    ratelimit.hit(f"staff-authenticator-link:{user.id}", 60, timedelta(hours=1))
    row = db.scalar(select(StaffKeySetup).where(StaffKeySetup.token_hash == _hash(token)))
    staff = (
        db.scalar(
            select(StaffMember)
            .where(StaffMember.id == row.staff_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        if row is not None
        else None
    )
    if row is None or staff is None or staff.user_id != user.id or not staff.is_active:
        raise link_ended()
    if session.sign_in_method in service._NOT_FOR_STAFF:
        # As at the staff sign-in (D-119): an email address never stands in for Telegram.
        raise PermissionDenied(
            "staff_telegram_required",
            "Staff sign in with Telegram first, then with their password and code.",
        )
    # Locked as well: whoever takes a role away ends the links it made (`withdraw`) and holds
    # no lock on the person they are for.
    db.refresh(row, with_for_update=True)
    return staff, row


def withdraw_link(db: DbSession, link: Link) -> None:
    """It did not reach the person: it opens nothing any more."""
    row = db.scalar(
        select(StaffKeySetup)
        .where(StaffKeySetup.token_hash == _hash(link.url.rpartition("#")[2]))
        .with_for_update()
    )
    if row is not None and row.ended is None:
        _end(row, "withdrawn", _now())


def look(db: DbSession, user: User, session: Session, token: str) -> tuple[datetime, str]:
    """Whether the link opens something for this person, until when, and what for. Uses
    nothing up."""
    _, row = _of_the_link(db, user, session, token)
    if not _still_stands(db, row, _now()):
        raise link_ended()
    return row.expires_at, row.lost


def begin_with_link(
    db: DbSession, actor: Actor, user: User, session: Session, token: str, *,
    password: str | None,
) -> NewKey:  # fmt: skip
    """The staff password first, with the limits of the staff sign-in; then the new key.
    Asking again makes another. Who lost both has none to give: it is set with the first code
    from the new key (`finish_with_link`)."""
    count_try(actor.ip)
    staff, row = _of_the_link(db, user, session, token)
    now = _now()
    if not _still_stands(db, row, now) or row.lost == "password":
        raise link_ended()
    service.refuse_locked_staff(staff, now)
    if row.lost == "authenticator" and not verify_password(staff.password_hash, password or ""):
        raise service.staff_step_failed(db, staff, user, actor.ip, now)
    staff.failed_logins = 0
    key = _new_key(row, user, now)
    db.flush()
    record_by(
        db, actor, "staff.authenticator_begun", "staff_member", staff.id, after={"by": "link"}
    )
    return key


def check_password_length(new_password: str) -> None:
    if len(new_password) < MIN_STAFF_PASSWORD_LENGTH:
        raise ValidationFailed(
            "password_too_short",
            f"password must have at least {MIN_STAFF_PASSWORD_LENGTH} characters",
        )


def _hashed(new_password: str) -> str:
    try:
        return hash_password(new_password)
    except ValueError as exc:
        raise ValidationFailed("password_too_short", str(exc)) from exc


def finish_with_link(
    db: DbSession, actor: Actor, user: User, session: Session, token: str, *, totp_code: str,
    new_password: str | None = None,
) -> None:  # fmt: skip
    """The first code from the new authenticator; from somebody who lost both, the new
    password with it."""
    # What is wrong with the new password is said before a code is used up. It is made into
    # what MarkX keeps only once the code is right: that is work, and nobody gets it for asking.
    if new_password is not None:
        check_password_length(new_password)
    _count_new_code(db, user, "link")
    staff, row = _of_the_link(db, user, session, token)
    if not _still_stands(db, row, _now()):
        before = _taken_before(db, staff, row, totp_code)
        if row.lost == "both":
            before = _password_counts(staff, new_password or "", if_also=before)
        if before:
            return
        raise link_ended()
    if row.lost == "both" and new_password is None:
        raise ValidationFailed("password_too_short", "Choose a new password as well.")
    if row.totp_secret_encrypted is None:
        raise Conflict("staff_setup_missing", "Set up your authenticator app first, then accept.")
    if row.lost == "both" and new_password is not None:
        # Both in one transaction: a wrong code leaves the old password as it was.
        _take(db, actor, staff, user, session, row, totp_code)
        staff.password_hash = _hashed(new_password)
        _changed(db, actor, staff, user, session, "password", {"by": "link"})
        return
    _take(db, actor, staff, user, session, row, totp_code)


def change_password_with_link(
    db: DbSession, actor: Actor, user: User, session: Session, token: str, *, totp_code: str,
    new_password: str,
) -> None:  # fmt: skip
    """A new password for somebody who forgot the old one: a fresh code from the authenticator
    stands for it, with the limits of the staff sign-in."""
    check_password_length(new_password)
    count_try(actor.ip)
    staff, row = _of_the_link(db, user, session, token)
    now = _now()
    # Nothing is answered while the account is locked, the lost answer neither.
    service.refuse_locked_staff(staff, now)
    if row.lost != "password" or not _still_stands(db, row, now):
        if (
            row.lost == "password"
            and row.ended == "used"
            and row.ended_at is not None
            and row.ended_at > now - SETUP_WORKS
            and _changed_before(staff, new_password, totp_code)
        ):
            return
        raise link_ended()
    step = (
        service._matching_totp_step(
            decrypt_text(staff.totp_secret_encrypted), totp_code.strip(), now
        )
        if staff.totp_secret_encrypted is not None
        else None
    )
    if step is None or (staff.totp_last_step is not None and step <= staff.totp_last_step):
        raise service.staff_step_failed(db, staff, user, actor.ip, now)
    staff.failed_logins, staff.locked_until, staff.totp_last_step = 0, None, step
    staff.password_hash = _hashed(new_password)
    _end(row, "used", now)
    db.flush()
    _changed(db, actor, staff, user, session, "password", {"by": "link"})


def only_super_administrator(db: DbSession) -> StaffMember | None:
    """The one super administrator there is, locked; None when there are more, or none."""
    rows = db.scalars(
        select(StaffMember)
        .join(User, User.id == StaffMember.user_id)
        .where(
            StaffMember.role == StaffRole.SUPER_ADMIN.value,
            StaffMember.is_active,
            User.status == UserStatus.ACTIVE.value,
        )
        .with_for_update(of=StaffMember)
    ).all()
    return rows[0] if len(rows) == 1 else None


@dataclass(frozen=True, slots=True)
class Known:
    """Whom a link is for, for whoever makes it on the server."""

    name: str
    by: str
    ask: str
    answer: str


def known_by(db: DbSession, staff: StaffMember) -> Known:
    """The name, and what the second question asks for: the end of the number, or the email
    address of an account that has no number (every account has one of the two)."""
    user = db.get_one(User, staff.user_id)
    name = user.name or "—"
    if user.phone:
        last4 = user.phone[-4:]
        return Known(name, f"the number that ends in {last4}",
                     "the last four digits of that number", last4)  # fmt: skip
    assert user.email
    return Known(name, f"the email address {user.email}", "that email address", user.email)
