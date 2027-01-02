from __future__ import annotations

import uuid
from collections.abc import Callable
from dataclasses import asdict
from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Request, Response
from fastapi.responses import JSONResponse
from sqlalchemy import select

from markx.accounts import (
    browsers,
    data_requests,
    email_links,
    google_sign_in,
    passwords,
    recovery_codes,
    service,
    telegram_link,
    telegram_removal,
)
from markx.accounts import telegram_sign_in as web_sign_in
from markx.accounts.deps import (
    CurrentPrincipal,
    OptionalPrincipal,
    presented_token,
)
from markx.accounts.models import Address, Session, SessionKind, SignInMethod, StaffMember, User
from markx.accounts.permissions import staff_capabilities
from markx.accounts.schemas import (
    AddEmailIn,
    AddressIn,
    AddressOut,
    ChangePasswordIn,
    DataRequestIn,
    DataRequestOut,
    EmailConfirmationIn,
    EmailConfirmIn,
    EmailCorrectionIn,
    EmailForgotIn,
    EmailOfferOut,
    EmailRecoverIn,
    EmailRegisterIn,
    EmailResetCheckIn,
    EmailResetCheckOut,
    EmailResetIn,
    EmailSignInIn,
    GoogleBackIn,
    GoogleConnectIn,
    GoogleCreateIn,
    GoogleOldWayIn,
    GoogleOldWayOut,
    GoogleStandingOut,
    GoogleStartIn,
    GoogleStartOut,
    MeOut,
    NewsOut,
    NotificationOut,
    OtpRequestIn,
    OtpRequestOut,
    OtpVerifyIn,
    ProfileIn,
    ProveIn,
    RecoveryPendingOut,
    SellerMembershipOut,
    SessionOut,
    SignInMethodsOut,
    StaffOut,
    StaffSignInIn,
    StaffStepUpIn,
    TelegramCodeIn,
    TelegramConnectIn,
    TelegramConnectionOut,
    TelegramCreateIn,
    TelegramEmailConnectOut,
    TelegramLinkIn,
    TelegramRecallIn,
    TelegramRemovalIn,
    TelegramRemovalStateOut,
    TelegramSignInIn,
    TelegramWebSignInIn,
    TelegramWebSignInOut,
    TelegramWebSignInStateOut,
)
from markx.accounts.signed_in import after_sign_in
from markx.audit.service import Actor
from markx.core import cookies, settings_store
from markx.core.config import get_config
from markx.core.errors import AppError
from markx.core.http import Db, client_ip
from markx.core.paging import more
from markx.core.phone import mask_phone
from markx.core.schemas import Ok
from markx.core.turns.queue import InOwnTurn, InTurn
from markx.delivery.models import DeliveryArea, DeliveryZone, Region, Town
from markx.notifications import reach
from markx.notifications import service as notifications
from markx.notifications.texts import PART_PARAM
from markx.orders import service as order_service
from markx.orders import whose_part
from markx.saying_no import service as saying_no
from markx.saying_no.hidden import Owner
from markx.sellers import selectors as seller_selectors

router = APIRouter()


async def _raw_body(request: Request) -> bytes:
    """The webhook's body, read only once its secret has been checked, and
    never more than the largest update accepted."""
    telegram_link.authenticate_webhook(
        request.headers.get(telegram_link.WEBHOOK_SECRET_HEADER), client_ip(request)
    )
    received = bytearray()
    async for chunk in request.stream():
        received.extend(chunk)
        if len(received) > telegram_link.MAX_UPDATE_BYTES:
            raise AppError("payload_too_large", "The update is too large.", status_code=413)
    return bytes(received)


def _set_session_cookies(response: Response, token: str, kind: SessionKind) -> None:
    config = get_config()
    minutes = (
        config.staff_session_max_minutes
        if kind == SessionKind.STAFF
        else config.customer_session_max_minutes
    )
    # Scripts cannot read the session cookie; they can read the CSRF token.
    lasts = minutes * 60
    cookies.put(response, "session", token, max_age=lasts)
    csrf = service.csrf_token_for(token)
    cookies.put(response, "csrf", csrf, max_age=lasts, for_scripts=True)


def _clear_session_cookies(response: Response) -> None:
    cookies.drop(response, "session")
    cookies.drop(response, "csrf")


def _browser_token(request: Request) -> str | None:
    """This browser's `markx_browser` token, if it has a valid one (D-119)."""
    return browsers.presented(cookies.read(request, "browser"))


def _browser_token_or_new(request: Request) -> str:
    return _browser_token(request) or browsers.new_token()


def _set_browser_cookie(response: Response, db: Db, token: str) -> None:
    """Set only by an answer that succeeds: a refused try never gets one.
    Only the sign-in routes look at it (`browsers`)."""
    cookies.put(response, "browser", token, max_age=browsers.kept_days(db) * 24 * 3600)


def _me(
    db: Db,
    user: User,
    kind: str,
    token: str,
    staff: StaffMember | None,
    session: Session | SignInMethod,
) -> MeOut:
    """The signed-in person. `session`: the one that asks (D-119), or how they signed in with this
    very request."""
    now = service._now()
    here = session if isinstance(session, Session) else None
    method = here.sign_in_method if here is not None else str(session)
    pending = recovery_codes.pending(db, user.id, now)
    return MeOut(
        id=user.id,
        phone=user.phone,
        email=user.email,
        email_confirmed=user.email_confirmed_at is not None,
        new_email=user.new_email,
        email_recovery=email_links.recovers(db, user),
        has_password=user.password_hash is not None,
        limited_as_new=order_service.limited_as_new(db, user, datetime.now(UTC)),
        hides=saying_no.hides(db, Owner(user_id=user.id)),
        google=user.google_email,
        only_google=user.google_sub is not None and not google_sign_in.another_way_stays(db, user),
        sign_in_method=method,
        password_change_needs_current=passwords.needs_current_password(
            db, user, method, here.created_at if here is not None else None
        ),
        proof_needed=passwords.proof_needed(
            user, here.created_at if here is not None else None, now
        ),
        step_proof_needed=passwords.step_proof_needed(user, here, now),
        name=user.name,
        language=user.language,
        session_kind=kind,
        csrf_token=service.csrf_token_for(token),
        staff=(
            StaffOut(role=staff.role, capabilities=staff_capabilities(staff.role))
            if staff is not None and kind == SessionKind.STAFF
            else None
        ),
        sellers=[
            SellerMembershipOut(**m) for m in seller_selectors.memberships_for_user(db, user.id)
        ],
        unread_notifications=notifications.unread_count(db, user.id),
        recovery_pending=(
            RecoveryPendingOut(
                requested_at=pending.requested_at,
                usable_from=pending.usable_from,
                expires_at=pending.expires_at,
            )
            if pending is not None
            else None
        ),
        telegram_connect_blocked_until=recovery_codes.telegram_blocked_until(db, user.id, now),
    )


def _wants_header_session(request: Request) -> bool:
    # The Telegram Mini App cannot rely on cookies (blueprint F.4).
    return request.headers.get("x-markx-client", "").lower() == "tma"


def _previous_token(request: Request) -> str | None:
    presented = presented_token(request)
    return presented[0] if presented else None


@router.post("/auth/otp/request", response_model=OtpRequestOut, tags=["auth"])
def request_otp(body: OtpRequestIn, request: Request, response: Response, db: Db) -> OtpRequestOut:
    """Send a login code by SMS, while SMS is on. The code works only in this
    browser (D-119), which keeps a `markx_browser` cookie for it."""
    browser = _browser_token_or_new(request)
    phone = service.request_login_code(
        db,
        raw_phone=body.phone,
        ip=client_ip(request),
        bot_token=body.bot_token,
        browser_token=browser,
        language=body.language,
    )
    _set_browser_cookie(response, db, browser)
    return OtpRequestOut(
        phone_masked=mask_phone(phone), expires_in_seconds=int(service.OTP_TTL.total_seconds())
    )


@router.post("/auth/otp/verify", response_model=SessionOut, tags=["auth"])
def verify_otp(body: OtpVerifyIn, request: Request, response: Response, db: Db) -> SessionOut:
    header_session = _wants_header_session(request)
    user, token, is_new = service.verify_login_code(
        db,
        raw_phone=body.phone,
        code=body.code,
        ip=client_ip(request),
        user_agent=request.headers.get("user-agent"),
        transport="header" if header_session else "cookie",
        language=body.language,
        previous_session_token=_previous_token(request),
        browser_token=_browser_token(request),
        rules_seen=body.rules_seen,
    )
    if not header_session:
        _set_session_cookies(response, token, SessionKind.CUSTOMER)
    return SessionOut(
        me=_me(db, user, SessionKind.CUSTOMER, token, None, SignInMethod.SMS),
        is_new_account=is_new,
        session_token=token if header_session else None,
    )


@router.post("/auth/staff/sign-in", response_model=SessionOut, tags=["auth"], dependencies=[InTurn])
def staff_sign_in(body: StaffSignInIn, request: Request, response: Response, db: Db) -> SessionOut:
    user, staff, token = service.staff_sign_in(
        db,
        raw_phone=body.phone,
        password=body.password,
        totp_code=body.totp_code,
        ip=client_ip(request),
        user_agent=request.headers.get("user-agent"),
        previous_session_token=_previous_token(request),
    )
    _set_session_cookies(response, token, SessionKind.STAFF)
    return SessionOut(me=_me(db, user, SessionKind.STAFF, token, staff, SignInMethod.STAFF))


# The browser's private half of a Telegram sign-in (D-101). HttpOnly, and
# sent only to the Telegram sign-in routes.


@router.get("/auth/methods", response_model=SignInMethodsOut, tags=["auth"])
def sign_in_methods(db: Db) -> SignInMethodsOut:
    """The ways of signing in this server offers (D-101; D-119: email and
    password on every server, real ones included)."""
    sms_on = get_config().sms_on
    return SignInMethodsOut(
        email=True,
        telegram=web_sign_in.available(),
        google=google_sign_in.available(db),
        sms=sms_on,
        staff_phone_password=sms_on,
        password_min_length=settings_store.get_int(db, "auth.password_min_length"),
    )


# -- with Google (D-205) --------------------------------------------------------------------


def _to_google(response: Response, started: google_sign_in.Started) -> GoogleStartOut:
    lasts = int((started.expires_at - service._now()).total_seconds()) + 60
    cookies.put(response, "google", started.browser_secret, max_age=lasts)
    return GoogleStartOut(address=started.address)


@router.post("/auth/google", response_model=GoogleStartOut, status_code=201, tags=["auth"])
def start_google_sign_in(
    body: GoogleStartIn, request: Request, response: Response, db: Db
) -> GoogleStartOut:
    """ "Continue with Google": the page there, and a secret that only this browser keeps."""
    return _to_google(
        response,
        google_sign_in.start(
            db, ip=client_ip(request), language=body.language, next_page=body.next,
            previous_secret=cookies.read(request, "google"),
        ),
    )  # fmt: skip


@router.post("/auth/google/back", response_model=GoogleStandingOut, tags=["auth"])
def back_from_google(
    body: GoogleBackIn, request: Request, response: Response, principal: OptionalPrincipal, db: Db
) -> GoogleStandingOut:
    """The browser is back from Google with a code, which this server changes for an answer. It is
    signed in, asked what to do (F-35), or told why not. Without `state`: where it stands."""
    secret = cookies.read(request, "google")
    if body.state is None:
        stands = google_sign_in.standing(db, secret)
    else:
        stands = google_sign_in.back(
            db, secret, word=body.state, code=body.code,
            session=principal.session if principal is not None else None,
            open_session=_open_from_google(request, response, db),
        )  # fmt: skip
    return _google_out(response, stands)


@router.post("/auth/google/create", response_model=GoogleStandingOut, tags=["auth"])
def create_account_from_google(
    body: GoogleCreateIn, request: Request, response: Response, db: Db
) -> GoogleStandingOut:
    """ "Create a new account" (F-35), chosen on the page."""
    stands = google_sign_in.create(
        db, cookies.read(request, "google"), rules_seen=body.rules_seen,
        open_session=_open_from_google(request, response, db),
    )  # fmt: skip
    if stands.is_new_account and stands.user is not None:
        email_links.send_first_confirmation(
            db, stands.user, language=stands.user.language, ip=client_ip(request)
        )
    return _google_out(response, stands)


@router.post(
    "/auth/google/old-way", response_model=GoogleOldWayOut, tags=["auth"], dependencies=[InTurn]
)
def connect_google_in_the_old_way(
    body: GoogleOldWayIn, request: Request, response: Response, db: Db
) -> GoogleOldWayOut:
    """Sign in with an email address and a password, with every limit of that (D-119), and connect
    the Google account that waits in this browser."""
    row = google_sign_in.waiting(db, cookies.read(request, "google"))
    browser, goes_on = _browser_token_or_new(request), row.next
    user, token = passwords.sign_in(
        db,
        raw_email=body.email or row.email or "",
        password=body.password,
        ip=client_ip(request),
        user_agent=request.headers.get("user-agent"),
        previous_session_token=_previous_token(request),
        browser_token=browser,
        caller_holds_a_row=True,  # `row`, until the answer
    )
    why = google_sign_in.connect_to(db, row, user)
    cookies.drop(response, "google")
    _set_session_cookies(response, token, SessionKind.CUSTOMER)
    _set_browser_cookie(response, db, browser)
    return GoogleOldWayOut(connected=why is None, why=why, next=goes_on)


def _open_from_google(request: Request, response: Response, db: Db) -> Callable[[User, bool], None]:
    previous, browser = _previous_token(request), _browser_token_or_new(request)

    def open_session(user: User, is_new_account: bool) -> None:
        now = service._now()
        if previous:
            service.end_previous_session(db, user, previous)
        # Not this browser's own session, which has just ended.
        elsewhere = passwords._had_other_sessions(db, user.id, now)
        token = service.start_session(
            db, user, kind=SessionKind.CUSTOMER, transport="cookie", ip=client_ip(request),
            user_agent=request.headers.get("user-agent"), method=SignInMethod.GOOGLE,
        )  # fmt: skip
        after_sign_in(
            db, user, browser_token=browser, now=now,
            actor=Actor(type="user", user_id=user.id, ip=client_ip(request)),
            is_new_account=is_new_account, signed_in_elsewhere=elsewhere,
        )  # fmt: skip
        _set_session_cookies(response, token, SessionKind.CUSTOMER)
        _set_browser_cookie(response, db, browser)

    return open_session


def _google_out(response: Response, stands: google_sign_in.Standing) -> GoogleStandingOut:
    waits = stands.state in (google_sign_in.State.CHOOSING, google_sign_in.State.OLD_WAY)
    if not waits:
        cookies.drop(response, "google")
    return GoogleStandingOut(
        state=stands.state.value, why=stands.why.value if stands.why else None,
        email=stands.email, next=stands.next, is_new_account=stands.is_new_account,
    )  # fmt: skip


@router.post(
    "/me/google", response_model=GoogleStartOut, status_code=201, tags=["me"],
    dependencies=[InOwnTurn],
)  # fmt: skip
def connect_google(
    body: GoogleConnectIn, request: Request, response: Response, principal: CurrentPrincipal,
    db: Db,
) -> GoogleStartOut:  # fmt: skip
    """Connect a Google account to this one. Needs the account's password unless the sign-in is
    recent (D-130)."""
    return _to_google(
        response,
        google_sign_in.start_to_connect(
            db, principal.user, principal.session, password=body.password, ip=client_ip(request),
            language=body.language, previous_secret=cookies.read(request, "google"),
        ),
    )  # fmt: skip


@router.delete("/me/google", response_model=MeOut, tags=["me"])
def take_google_off(request: Request, principal: CurrentPrincipal, db: Db) -> MeOut:
    """Google opens this account no more, as long as another way stays (D-205)."""
    user = google_sign_in.take_off(db, principal.user, principal.session, principal.actor(request))
    return _me(
        db, user, principal.session.kind, principal.token, principal.staff, principal.session
    )


@router.post(
    "/auth/telegram/sign-in", response_model=TelegramWebSignInOut, status_code=201, tags=["auth"]
)
def start_telegram_sign_in(
    body: TelegramWebSignInIn, request: Request, response: Response, db: Db
) -> TelegramWebSignInOut:
    """Start signing in with Telegram on the website (D-101): a one-time link
    to MarkX's bot, and a private secret for this browser in a cookie. An
    earlier sign-in this browser had not finished stops working."""
    started = web_sign_in.start(
        db,
        ip=client_ip(request),
        language=body.language,
        previous_secret=cookies.read(request, "tg_sign_in"),
    )
    lasts = int((started.expires_at - service._now()).total_seconds()) + 60
    cookies.put(response, "tg_sign_in", started.browser_secret, max_age=lasts)
    return TelegramWebSignInOut(link=started.link, expires_at=started.expires_at)


@router.post(
    "/auth/telegram/sign-in/check", response_model=TelegramWebSignInStateOut, tags=["auth"]
)
def check_telegram_sign_in(
    request: Request, response: Response, db: Db
) -> TelegramWebSignInStateOut:
    """Where this browser's Telegram sign-in stands. Once the code from the
    bot was typed here (D-130) and the account is settled, this answer signs
    the browser in, exactly once (D-101)."""
    return _collect_telegram_sign_in(request, response, db)


@router.post("/auth/telegram/sign-in/code", response_model=TelegramWebSignInStateOut, tags=["auth"])
def enter_telegram_sign_in_code(
    body: TelegramCodeIn, request: Request, response: Response, db: Db
) -> TelegramWebSignInStateOut:
    """The code MarkX's bot shows, typed in the browser that began (F-25,
    D-130). Only a right one leads to an account; this answer then signs the
    browser in, or asks the question of F-35. A wrong one is counted; the
    fifth ends this sign-in."""
    typed = web_sign_in.enter_code(db, cookies.read(request, "tg_sign_in"), body.code)
    answer = _collect_telegram_sign_in(request, response, db)
    answer.wrong_code = typed is not None and not typed.right
    return answer


@router.post(
    "/auth/telegram/sign-in/create", response_model=TelegramWebSignInStateOut, tags=["auth"]
)
def create_account_from_telegram_sign_in(
    request: Request, response: Response, db: Db, body: TelegramCreateIn | None = None
) -> TelegramWebSignInStateOut:
    """F-35 (D-120): "Create a new account", chosen on the page while this
    browser's Telegram sign-in waits for the person's choice. The account is
    made under the usual rules, checked again now, and this answer signs the
    browser in, as the check does."""
    web_sign_in.create_chosen(
        db, cookies.read(request, "tg_sign_in"), body.rules_seen if body else None
    )
    return _collect_telegram_sign_in(request, response, db)


@router.post(
    "/auth/telegram/sign-in/connect-email",
    response_model=TelegramEmailConnectOut,
    tags=["auth"],
    dependencies=[InTurn],
)
def connect_telegram_sign_in_to_email(
    body: EmailSignInIn, request: Request, response: Response, db: Db
) -> TelegramEmailConnectOut:
    """F-35 (D-120): "Sign in with email and connect Telegram", while this
    browser's Telegram sign-in waits for the person's choice. The email sign-in
    is the usual one, with every limit (D-119); the Telegram account is then
    connected to that account under the rules of connecting Telegram, or
    refused with a reason. No account is made."""
    row = web_sign_in.waiting_choice(db, cookies.read(request, "tg_sign_in"))
    browser = _browser_token_or_new(request)
    user, token = passwords.sign_in(
        db,
        raw_email=body.email,
        password=body.password,
        ip=client_ip(request),
        user_agent=request.headers.get("user-agent"),
        previous_session_token=_previous_token(request),
        browser_token=browser,
        caller_holds_a_row=True,  # `row`, until the answer
    )
    connected = web_sign_in.connect_chosen(db, row, user)
    cookies.drop(response, "tg_sign_in")
    _set_session_cookies(response, token, SessionKind.CUSTOMER)
    _set_browser_cookie(response, db, browser)
    return TelegramEmailConnectOut(
        me=_me(db, user, SessionKind.CUSTOMER, token, None, SignInMethod.PASSWORD),
        telegram_connected=connected.connected,
        reason=connected.reason,
    )


def _collect_telegram_sign_in(
    request: Request, response: Response, db: Db
) -> TelegramWebSignInStateOut:
    previous = _previous_token(request)
    browser = _browser_token_or_new(request)

    def open_session(user: User, is_new_account: bool) -> str:
        now = service._now()
        if previous:
            service.end_previous_session(db, user, previous)
        # Not this browser's own session, which has just ended.
        signed_in_elsewhere = passwords._had_other_sessions(db, user.id, now)
        token = service.start_session(
            db,
            user,
            kind=SessionKind.CUSTOMER,
            transport="cookie",
            ip=client_ip(request),
            user_agent=request.headers.get("user-agent"),
            method=SignInMethod.TELEGRAM,
        )
        after_sign_in(
            db, user, browser_token=browser, now=now,
            actor=Actor(type="user", user_id=user.id, ip=client_ip(request)),
            is_new_account=is_new_account, signed_in_elsewhere=signed_in_elsewhere,
        )  # fmt: skip
        return token

    checked = web_sign_in.check(
        db,
        browser_secret=cookies.read(request, "tg_sign_in"),
        start_session=open_session,
    )
    if checked.state != web_sign_in.State.SIGNED_IN:
        return TelegramWebSignInStateOut(
            state=checked.state.value,
            expires_at=checked.expires_at,
            reason=checked.reason,
            tries_left=checked.tries_left,
            choice=checked.choice,
        )
    assert checked.user is not None
    assert checked.session_token is not None
    cookies.drop(response, "tg_sign_in")
    _set_session_cookies(response, checked.session_token, SessionKind.CUSTOMER)
    _set_browser_cookie(response, db, browser)
    return TelegramWebSignInStateOut(
        state=checked.state.value,
        me=_me(
            db, checked.user, SessionKind.CUSTOMER, checked.session_token, None,
            SignInMethod.TELEGRAM,
        ),
        is_new_account=checked.is_new_account,
    )  # fmt: skip


@router.post(
    "/auth/staff/step-up", response_model=SessionOut, tags=["auth"], dependencies=[InOwnTurn]
)
def staff_step_up(
    body: StaffStepUpIn,
    request: Request,
    response: Response,
    principal: CurrentPrincipal,
    db: Db,
) -> SessionOut:
    """The staff step on top of a Telegram sign-in (D-101): the password and
    the authenticator code. The signed-in session becomes a staff session."""
    user, staff, token = service.staff_step_up(
        db,
        session=principal.session,
        user=principal.user,
        password=body.password,
        totp_code=body.totp_code,
        ip=client_ip(request),
        user_agent=request.headers.get("user-agent"),
        session_token=principal.token,
    )
    _set_session_cookies(response, token, SessionKind.STAFF)
    return SessionOut(me=_me(db, user, SessionKind.STAFF, token, staff, SignInMethod.STAFF))


@router.post("/auth/telegram", response_model=SessionOut, tags=["auth"])
def telegram_sign_in(body: TelegramSignInIn, request: Request, db: Db) -> SessionOut:
    user, token = service.telegram_sign_in(
        db,
        init_data=body.init_data,
        ip=client_ip(request),
        user_agent=request.headers.get("user-agent"),
    )
    return SessionOut(
        me=_me(db, user, SessionKind.CUSTOMER, token, None, SignInMethod.MINI_APP),
        session_token=token,
    )


@router.post("/auth/sign-out", response_model=Ok, tags=["auth"])
def sign_out(principal: CurrentPrincipal, response: Response, db: Db) -> Ok:
    service.end_session(db, principal.session)
    _clear_session_cookies(response)
    return Ok()


@router.post("/auth/sign-out-everywhere", response_model=Ok, tags=["auth"])
def sign_out_everywhere(principal: CurrentPrincipal, response: Response, db: Db) -> Ok:
    passwords.sign_out_everywhere(db, principal.user.id)
    _clear_session_cookies(response)
    return Ok()


# -- email and password (D-119) ------------------------------------------------------------


@router.post(
    "/auth/email/register",
    response_model=SessionOut,
    status_code=201,
    tags=["auth"],
    dependencies=[InTurn],
)
def register_with_email(
    body: EmailRegisterIn,
    request: Request,
    response: Response,
    principal: OptionalPrincipal,
    db: Db,
) -> SessionOut:
    """Make an account with a name, an email address and a password, signed
    in at once (D-119). The address is not yet confirmed; where this server
    sends email, a link that confirms it goes out (D-122). Refused while
    signed in: an account gets an email address on its account page instead,
    so one person never has two accounts by accident."""
    browser = _browser_token_or_new(request)
    user, token = passwords.register(
        db,
        name=body.name,
        raw_email=body.email,
        password=body.password,
        language=body.language,
        ip=client_ip(request),
        user_agent=request.headers.get("user-agent"),
        bot_token=body.bot_token,
        signed_in=principal is not None,
        browser_token=browser,
        rules_seen=body.rules_seen,
    )
    email_links.send_first_confirmation(db, user, language=body.language, ip=client_ip(request))
    _set_session_cookies(response, token, SessionKind.CUSTOMER)
    _set_browser_cookie(response, db, browser)
    return SessionOut(
        me=_me(db, user, SessionKind.CUSTOMER, token, None, SignInMethod.PASSWORD),
        is_new_account=True,
    )


@router.post("/auth/email/sign-in", response_model=SessionOut, tags=["auth"], dependencies=[InTurn])
def sign_in_with_email(
    body: EmailSignInIn, request: Request, response: Response, db: Db
) -> SessionOut:
    """Sign in with an email address and a password (D-119). An unknown
    address and a wrong password get the same answer. Wrong tries stop only
    the place they come from; a browser that has signed in to the account
    before is never stopped by other people's (D-119)."""
    browser = _browser_token_or_new(request)
    user, token = passwords.sign_in(
        db,
        raw_email=body.email,
        password=body.password,
        ip=client_ip(request),
        user_agent=request.headers.get("user-agent"),
        previous_session_token=_previous_token(request),
        browser_token=browser,
    )
    _set_session_cookies(response, token, SessionKind.CUSTOMER)
    _set_browser_cookie(response, db, browser)
    return SessionOut(me=_me(db, user, SessionKind.CUSTOMER, token, None, SignInMethod.PASSWORD))


@router.post("/auth/email/recover", response_model=SessionOut, tags=["auth"], dependencies=[InTurn])
def recover_with_code(
    body: EmailRecoverIn, request: Request, response: Response, db: Db
) -> SessionOut:
    """Forgot password, through MarkX staff (D-119): the one-time code staff
    gave the person, their email address and a new password. Every session
    of the account ends; this browser is signed in. A valid code always
    works, whatever the limits; it works only after its waiting period and,
    when needed, a second member of staff's approval (D-119)."""
    browser = _browser_token_or_new(request)
    user, token = passwords.recover_with_code(
        db,
        raw_email=body.email,
        code=body.code,
        new_password=body.new_password,
        ip=client_ip(request),
        user_agent=request.headers.get("user-agent"),
        previous_session_token=_previous_token(request),
        browser_token=browser,
    )
    _set_session_cookies(response, token, SessionKind.CUSTOMER)
    _set_browser_cookie(response, db, browser)
    return SessionOut(
        me=_me(db, user, SessionKind.CUSTOMER, token, None, SignInMethod.RECOVERY_CODE)
    )


@router.get("/auth/email", response_model=EmailOfferOut, tags=["auth"])
def email_offer(db: Db) -> EmailOfferOut:
    """Whether this server sends email (D-122): the website offers links by
    email only then."""
    offer = email_links.offered(db)
    return EmailOfferOut(
        on=offer.on, reset_minutes=offer.reset_minutes, confirm_hours=offer.confirm_hours
    )


@router.post("/auth/email/forgot", response_model=Ok, status_code=202, tags=["auth"])
def forgot_password(body: EmailForgotIn, request: Request, db: Db) -> Ok:
    """Forgot password, by email (D-122): MarkX emails a link that chooses a
    new password, if an account has this address and the address is
    confirmed. The answer is the same whether or not one has. Limited per
    address, per network and in all; 403 `email_sending_off` while this
    server sends no email."""
    email_links.ask_reset(
        db,
        raw_email=body.email,
        language=body.language,
        ip=client_ip(request),
        bot_token=body.bot_token,
        browser_token=_browser_token(request),
    )
    return Ok()


@router.post("/auth/email/reset/check", response_model=EmailResetCheckOut, tags=["auth"])
def check_reset_link(body: EmailResetCheckIn, request: Request, db: Db) -> EmailResetCheckOut:
    """Which account a link MarkX emailed chooses a new password for (D-122),
    as `a…@example.com`: the page shows it before the person types one. Uses
    nothing up. A link that does not work gets the same answer as when it is
    used."""
    return EmailResetCheckOut(
        email=email_links.check_reset(db, token=body.token, ip=client_ip(request))
    )


@router.post("/auth/email/reset", response_model=SessionOut, tags=["auth"], dependencies=[InTurn])
def reset_password_with_link(
    body: EmailResetIn, request: Request, response: Response, db: Db
) -> SessionOut:
    """Choose a new password with the link MarkX emailed (D-122). It works
    once, for a limited time. Every session of the account ends; this browser
    is signed in. A link that does not work gets one answer, whatever the
    reason; one that does always works, whatever the limits."""
    browser = _browser_token_or_new(request)
    user, token = email_links.reset(
        db,
        token=body.token,
        new_password=body.new_password,
        ip=client_ip(request),
        user_agent=request.headers.get("user-agent"),
        previous_session_token=_previous_token(request),
        browser_token=browser,
    )
    _set_session_cookies(response, token, SessionKind.CUSTOMER)
    _set_browser_cookie(response, db, browser)
    return SessionOut(me=_me(db, user, SessionKind.CUSTOMER, token, None, SignInMethod.EMAIL_LINK))


@router.get("/me", response_model=MeOut, tags=["me"])
def read_me(principal: CurrentPrincipal, db: Db) -> MeOut:
    return _me(
        db, principal.user, principal.session.kind, principal.token, principal.staff,
        principal.session,
    )  # fmt: skip


@router.patch("/me", response_model=MeOut, tags=["me"])
def update_me(body: ProfileIn, principal: CurrentPrincipal, db: Db) -> MeOut:
    service.update_profile(db, principal.user, name=body.name, language=body.language)
    return _me(
        db, principal.user, principal.session.kind, principal.token, principal.staff,
        principal.session,
    )  # fmt: skip


@router.post("/me/email", response_model=MeOut, tags=["me"], dependencies=[InOwnTurn])
def add_email(body: AddEmailIn, request: Request, principal: CurrentPrincipal, db: Db) -> MeOut:
    """Add an email address and a password to the signed-in account (D-119),
    for someone who signs in with Telegram. An address another account has
    is refused: one person, one account. Where this server sends email, a
    link that confirms the address goes out (D-122)."""
    passwords.add_email(
        db, principal.user, principal.session, raw_email=body.email, password=body.password,
        actor=principal.actor(request),
    )  # fmt: skip
    email_links.send_first_confirmation(
        db, principal.user, language=body.language or principal.user.language,
        ip=client_ip(request), signed_in=True,
    )  # fmt: skip
    return _me(
        db, principal.user, principal.session.kind, principal.token, principal.staff,
        principal.session,
    )  # fmt: skip


@router.post("/me/orders/any-phone/close", response_model=Ok, tags=["me"])
def put_the_words_about_an_address_away(principal: CurrentPrincipal, db: Db) -> Ok:
    """Somebody with Telegram alone does not want to read on their open orders that an email address
    with a password opens them on any phone: never again (D-183)."""
    service.close_email_hint(db, principal.user)
    return Ok()


@router.post("/me/email/confirmation", response_model=Ok, status_code=202, tags=["me"])
def ask_for_confirmation(
    body: EmailConfirmationIn, request: Request, principal: CurrentPrincipal, db: Db
) -> Ok:
    """Email me a link that confirms my address (D-122)."""
    email_links.ask_confirmation(
        db, principal.user, principal.session, language=body.language, ip=client_ip(request)
    )
    return Ok()


@router.post(
    "/me/email/correct", response_model=Ok, status_code=202, tags=["me"], dependencies=[InOwnTurn]
)
def correct_email(
    body: EmailCorrectionIn, request: Request, principal: CurrentPrincipal, db: Db
) -> Ok:
    """Correct an address that is not confirmed yet (F-38, D-128). It needs
    the password. The new address waits in `GET /me` (`new_email`) until the
    link that goes to it is opened; the old links end. The answer is the same
    whether or not another account has the new address."""
    email_links.ask_correction(
        db, principal.user, principal.session, raw_email=body.email, password=body.password,
        language=body.language, ip=client_ip(request), actor=principal.actor(request),
    )  # fmt: skip
    return Ok()


@router.post("/me/email/confirm", response_model=MeOut, tags=["me"])
def confirm_email(
    body: EmailConfirmIn, request: Request, principal: CurrentPrincipal, db: Db
) -> MeOut:
    """Confirm the address with the link MarkX emailed to it (D-122), signed in
    to the account that has the address, or waits for it after a correction
    (D-128). It works once, for a limited time."""
    email_links.confirm(
        db, principal.user, principal.session, token=body.token, actor=principal.actor(request)
    )
    return _me(
        db, principal.user, principal.session.kind, principal.token, principal.staff,
        principal.session,
    )  # fmt: skip


@router.post("/me/password", response_model=MeOut, tags=["me"], dependencies=[InOwnTurn])
def change_password(
    body: ChangePasswordIn, request: Request, principal: CurrentPrincipal, db: Db
) -> MeOut:
    """A new password (D-119). The current one is needed, unless this session
    was signed in with Telegram: that is "Forgot password" through Telegram.
    Every other session of the account ends."""
    passwords.change_password(
        db, principal.user, principal.session, current_password=body.current_password,
        new_password=body.new_password, actor=principal.actor(request),
    )  # fmt: skip
    return _me(
        db, principal.user, principal.session.kind, principal.token, principal.staff,
        principal.session,
    )  # fmt: skip


@router.post("/me/prove", response_model=Ok, tags=["me"], dependencies=[InOwnTurn])
def prove_it_is_me(body: ProveIn, principal: CurrentPrincipal, db: Db) -> Ok:
    """The account's password once more, before an important step (D-190): who joins a shop's team,
    closing a shop, where a shop's money goes. It holds for ten minutes in this session. The step
    itself says when it needs this (`account_password_required`), or a new sign-in where the
    account has no password (`recent_sign_in_required`)."""
    passwords.prove(db, principal.user.id, principal.session, password=body.password)
    return Ok()


@router.post("/me/recovery/cancel", response_model=MeOut, tags=["me"])
def cancel_recovery(request: Request, principal: CurrentPrincipal, db: Db) -> MeOut:
    """The owner stops a staff recovery request for their account (D-119):
    its code never works. Nothing happens when there is none."""
    recovery_codes.cancel_by_owner(db, principal.user.id, service._now(), principal.actor(request))
    return _me(
        db, principal.user, principal.session.kind, principal.token, principal.staff,
        principal.session,
    )  # fmt: skip


@router.post("/me/telegram", response_model=Ok, tags=["me"], dependencies=[InOwnTurn])
def link_telegram(
    body: TelegramConnectIn, request: Request, principal: CurrentPrincipal, db: Db
) -> Ok:
    service.link_telegram(
        db, principal.user, principal.session, init_data=body.init_data, password=body.password,
        actor=principal.actor(request),
    )  # fmt: skip
    return Ok()


@router.get("/me/news", response_model=NewsOut, tags=["me"])
def how_news_reaches_me(principal: CurrentPrincipal, db: Db) -> NewsOut:
    """Whether MarkX can tell the signed-in person about their orders outside MarkX (D-166)."""
    return NewsOut(
        **asdict(reach.of(db, principal.user)),
        only_telegram=principal.user.email is None
        and principal.user.telegram_id is not None
        and principal.user.email_hint_closed_at is None,
    )


def _connection_out(connection: telegram_link.Connection) -> TelegramConnectionOut:
    return TelegramConnectionOut(
        available=connection.available,
        telegram_messages_on=connection.messages_on,
        state=connection.state.value,
        connected_at=connection.connected_at,
        expires_at=connection.expires_at,
        link=connection.link,
        tries_left=connection.tries_left,
        wrong_codes=connection.wrong_codes,
    )


@router.get("/me/telegram", response_model=TelegramConnectionOut, tags=["me"])
def read_telegram_connection(principal: CurrentPrincipal, db: Db) -> TelegramConnectionOut:
    """The signed-in person's own Telegram connection (D-093)."""
    return _connection_out(telegram_link.connection_status(db, principal.user, principal.session))


@router.post(
    "/me/telegram/link",
    response_model=TelegramConnectionOut,
    status_code=201,
    tags=["me"],
    dependencies=[InOwnTurn],
)
def start_telegram_link(
    request: Request,
    principal: CurrentPrincipal,
    db: Db,
    body: TelegramLinkIn | None = None,
) -> TelegramConnectionOut:
    """A one-time link to MarkX's bot that begins connecting the person's
    Telegram (D-093). Opening it connects nothing: the bot shows a code, for
    `POST /me/telegram/code` (D-130). Needs the account's password unless the
    sign-in is recent. Replaces any earlier link not used yet."""
    connection = telegram_link.start_link(
        db, principal.user, principal.session, principal.actor(request),
        password=body.password if body is not None else None,
    )  # fmt: skip
    return _connection_out(connection)


@router.post("/me/telegram/code", response_model=TelegramConnectionOut, tags=["me"])
def enter_telegram_link_code(
    body: TelegramCodeIn, request: Request, principal: CurrentPrincipal, db: Db
) -> TelegramConnectionOut:
    """The code MarkX's bot shows, typed on the account page in the session
    that asked for the link (F-25, D-130). A right one connects the Telegram
    account that opened the link; a wrong one is counted, and the fifth ends
    the link."""
    typed = telegram_link.enter_code(
        db, principal.user, principal.session, body.code, principal.actor(request)
    )
    out = _connection_out(typed.connection)
    out.wrong_code = not typed.right
    return out


@router.delete("/me/telegram", response_model=TelegramConnectionOut, tags=["me"])
def disconnect_telegram(
    request: Request, principal: CurrentPrincipal, db: Db
) -> TelegramConnectionOut:
    """Disconnect Telegram and cancel any link not used yet (D-093). Always
    allowed; the next sign-in with Telegram connects it again (D-101)."""
    return _connection_out(telegram_link.disconnect(db, principal.user, principal.actor(request)))


def _removal_out(db: Db, user: User) -> TelegramRemovalStateOut:
    now = telegram_removal.standing(db, user)
    row = now.row
    return TelegramRemovalStateOut.model_validate(
        {
            "has_telegram": now.has_telegram,
            "refusal": now.refusal,
            "not_before": now.not_before,
            "by_email": now.by_email,
            "open": None
            if row is None
            else {
                "status": row.status,
                "asked_at": row.asked_at,
                "cuts_at": row.cuts_at,
                "by_email": row.route == "email",
                "waits_for_email": row.status == "waiting"
                and row.route == "email"
                and row.link_sent_at is None,
            },
        }
    )


@router.get("/me/telegram/removal", response_model=TelegramRemovalStateOut, tags=["me"])
def read_telegram_removal(principal: CurrentPrincipal, db: Db) -> TelegramRemovalStateOut:
    """Taking the account's Telegram account off for good: whether the person can
    ask, and how far it is (F-24, D-135)."""
    return _removal_out(db, principal.user)


@router.post(
    "/me/telegram/removal",
    response_model=TelegramRemovalStateOut,
    status_code=201,
    tags=["me"],
    dependencies=[InOwnTurn],
)
def ask_for_telegram_removal(
    body: TelegramRemovalIn, request: Request, principal: CurrentPrincipal, db: Db
) -> TelegramRemovalStateOut:
    """Take the Telegram account off for good, with the account's password (F-24,
    D-135). With a confirmed email address signing in with it stops at once, and a
    link in the email calls it back for seven days; without one two members of
    staff agree first."""
    telegram_removal.ask(
        db, principal.user, principal.session, password=body.password,
        actor=principal.actor(request),
    )  # fmt: skip
    return _removal_out(db, principal.user)


@router.post(
    "/me/telegram/removal/withdraw",
    response_model=TelegramRemovalStateOut,
    tags=["me"],
    dependencies=[InOwnTurn],
)
def withdraw_telegram_removal(
    body: TelegramRemovalIn, request: Request, principal: CurrentPrincipal, db: Db
) -> TelegramRemovalStateOut:
    """Take the request back while it waits for MarkX's staff, with the account's
    password (D-135)."""
    telegram_removal.withdraw(
        db, principal.user, principal.session, password=body.password,
        actor=principal.actor(request),
    )  # fmt: skip
    return _removal_out(db, principal.user)


@router.post("/auth/telegram/removal/call-back", response_model=Ok, tags=["auth"])
def call_telegram_removal_back(body: TelegramRecallIn, request: Request, db: Db) -> Ok:
    """The link in the email about it (D-135): everything is as before, and every
    phone and computer is signed out. Nobody has to be signed in."""
    telegram_removal.call_back(db, token=body.token, ip=client_ip(request))
    return Ok()


@router.post(
    "/telegram/webhook",
    tags=["telegram"],
    responses={
        200: {"description": "Handled or ignored; may carry one reply for Telegram to send."},
        401: {"description": "The webhook secret is missing or wrong."},
        404: {"description": "Telegram linking is switched off."},
    },
)
def telegram_webhook(request: Request, body: bytes = Depends(_raw_body), *, db: Db) -> JSONResponse:
    """Updates from MarkX's Telegram bot (D-093). In a private chat:
    `/start <token>` begins connecting or signing in, or opens an invitation
    link (D-093, D-101, D-121); a shared phone number and the two buttons of
    the first sign-in answer it (D-120). Connecting and signing in end with a
    code that is typed on MarkX's page (D-130). The seller bot's commands and buttons answer
    orders and change listings, with the same checks as the website (D-102).
    Everything else is ignored. Authenticated by the secret Telegram sends in
    X-Telegram-Bot-Api-Secret-Token; switched off unless Telegram linking is
    configured and enabled."""
    return JSONResponse(content=telegram_link.handle_update(db, body))


def _address_out(db: Db, address: Address) -> AddressOut:
    from markx.delivery import places  # both need the accounts models
    from markx.images import gate_photos

    area = db.get_one(DeliveryArea, address.delivery_area_id)
    zone = db.get_one(DeliveryZone, area.zone_id)
    town = db.get_one(Town, zone.town_id)
    where = places.where(town, db.get_one(Region, town.region_id), address.place_name)
    where.pop("town_code")
    return AddressOut(
        id=address.id,
        recipient_name=address.recipient_name,
        phone=address.phone,
        phone2=address.phone2,
        delivery_area_id=address.delivery_area_id,
        area_name_am=address.place_name or area.name_am,
        area_name_en=address.place_name or area.name_en,
        zone_id=area.zone_id,
        zone_code=zone.code,
        **where,
        town_has_areas=town.markx_prices,
        place_name=address.place_name,
        is_served=area.is_active and zone.is_active,
        landmark=address.landmark,
        latitude=address.latitude,
        longitude=address.longitude,
        driver_notes=address.driver_notes,
        gate_photo_url=(
            gate_photos.link(address.gate_photo_id, address.user_id)["url"]
            if address.gate_photo_id
            else None
        ),
    )


@router.get("/me/addresses", response_model=list[AddressOut], tags=["me"])
def list_addresses(principal: CurrentPrincipal, db: Db) -> list[AddressOut]:
    return [_address_out(db, a) for a in service.list_addresses(db, principal.user.id)]


@router.post("/me/addresses", response_model=AddressOut, status_code=201, tags=["me"])
def create_address(body: AddressIn, principal: CurrentPrincipal, db: Db) -> AddressOut:
    address = service.create_address(
        db,
        principal.user,
        recipient_name=body.recipient_name,
        raw_phone=body.phone,
        raw_phone2=body.phone2,
        delivery_area_id=body.delivery_area_id,
        landmark=body.landmark,
        latitude=body.latitude,
        longitude=body.longitude,
        driver_notes=body.driver_notes,
        place_name=body.place_name,
    )
    return _address_out(db, address)


@router.delete("/me/addresses/{address_id}", response_model=Ok, tags=["me"])
def delete_address(address_id: uuid.UUID, principal: CurrentPrincipal, db: Db) -> Ok:
    service.archive_address(db, principal.user.id, address_id)
    return Ok()


@router.delete("/me/addresses/{address_id}/map-point", response_model=AddressOut, tags=["me"])
def take_map_point_away(address_id: uuid.UUID, principal: CurrentPrincipal, db: Db) -> AddressOut:
    """The address stays, without its point on the map. Orders that were placed keep theirs."""
    return _address_out(db, service.take_map_point_away(db, principal.user.id, address_id))


@router.get("/me/data-requests", response_model=list[DataRequestOut], tags=["me"])
def list_data_requests(principal: CurrentPrincipal, db: Db) -> list[DataRequestOut]:
    """The person's requests about their data, with what MarkX answered (D-134)."""
    return [
        DataRequestOut.model_validate(row) for row in data_requests.of_person(db, principal.user.id)
    ]


@router.post("/me/data-requests", response_model=DataRequestOut, status_code=201, tags=["me"])
def create_data_request(body: DataRequestIn, principal: CurrentPrincipal, db: Db) -> DataRequestOut:
    return DataRequestOut.model_validate(
        data_requests.ask(db, principal.user, kind=body.kind, note=body.note)
    )


@router.get("/me/notifications", response_model=list[NotificationOut], tags=["me"])
def list_notifications(
    principal: CurrentPrincipal, db: Db, limit: Annotated[int, more()] = 50
) -> list[NotificationOut]:
    """The newest first."""
    rows = notifications.list_for_user(db, principal.user.id, limit)
    parts = {n.id: whose_part.part_in(n.template, n.params or {}) for n in rows}
    shops = whose_part.shops(db, {part for part in parts.values() if part is not None})
    out = [NotificationOut.model_validate(n) for n in rows]
    for one in out:
        # Of an order from several shops: whose part it is about (D-181).
        shop = shops.get(part) if (part := parts[one.id]) is not None else None
        if shop:
            one.params = {**one.params, PART_PARAM: shop}
    return out


@router.post("/me/notifications/read", response_model=Ok, tags=["me"])
def read_notifications(principal: CurrentPrincipal, db: Db) -> Ok:
    notifications.mark_all_read(db, principal.user.id)
    return Ok()


__all__ = ["router", "select"]
